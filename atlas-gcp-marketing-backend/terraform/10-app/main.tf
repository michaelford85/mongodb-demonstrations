locals {
  foundation = data.terraform_remote_state.foundation.outputs
  db         = "marketing"
  # images are derived from the project id, so no image URLs to edit in tfvars
  image_base = "${var.gcp_region}-docker.pkg.dev/${var.gcp_project_id}/marketing-demo"
}

# --- Per-region NAT for the loadtest jobs -----------------------------------
# Each loadtest region egresses through its own static NAT IP, which is also
# added to the Atlas access list.

# The VPC itself is created in 00-foundation; loadtest regions attach to it.
data "google_compute_network" "vpc" {
  name = "marketing-demo-vpc"
}

resource "google_compute_subnetwork" "loadtest_subnet" {
  for_each = toset(var.loadtest_regions)
  name     = "loadtest-subnet-${each.key}"
  # unique /28 per region: 10.20.0.0/28, 10.20.0.16/28, ...
  ip_cidr_range = cidrsubnet("10.20.0.0/16", 4, index(var.loadtest_regions, each.key))
  region        = each.key
  network       = data.google_compute_network.vpc.id
}

resource "google_compute_router" "loadtest_router" {
  for_each = toset(var.loadtest_regions)
  name     = "loadtest-router-${each.key}"
  region   = each.key
  network  = data.google_compute_network.vpc.id
}

resource "google_compute_address" "loadtest_nat_ip" {
  for_each = toset(var.loadtest_regions)
  name     = "loadtest-nat-ip-${each.key}"
  region   = each.key
}

resource "google_compute_router_nat" "loadtest_nat" {
  for_each                           = toset(var.loadtest_regions)
  name                               = "loadtest-nat-${each.key}"
  router                             = google_compute_router.loadtest_router[each.key].name
  region                             = each.key
  nat_ip_allocate_option             = "MANUAL_ONLY"
  nat_ips                            = [google_compute_address.loadtest_nat_ip[each.key].id]
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"
  subnetwork {
    name                    = google_compute_subnetwork.loadtest_subnet[each.key].name
    source_ip_ranges_to_nat = ["ALL_IP_RANGES"]
  }
}

# Every loadtest egress IP goes on the Atlas access list.
resource "mongodbatlas_project_ip_access_list" "loadtest_nat" {
  for_each   = toset(var.loadtest_regions)
  project_id = local.foundation.project_id
  cidr_block = "${google_compute_address.loadtest_nat_ip[each.key].address}/32"
  comment    = "loadtest egress ${each.key}"
}

# --- Cloud Run service: API + UI --------------------------------------------

resource "google_cloud_run_v2_service" "api" {
  name     = "marketing-api"
  location = var.gcp_region
  # demo is disposable: never block `make app` replacements or `make destroy`
  deletion_protection = false
  template {
    service_account = local.foundation.api_service_account
    scaling {
      min_instance_count = var.cloud_run_min_instances
      max_instance_count = var.cloud_run_max_instances
    }
    containers {
      image = "${local.image_base}/api:latest"
      env {
        name  = "DEMO_MODE"
        value = "gcp"
      }
      env {
        name = "MONGODB_URI"
        value_source {
          secret_key_ref {
            secret  = "mongodb-connection-string"
            version = "latest"
          }
        }
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.gcp_project_id
      }
      env {
        name  = "MAX_POOL_SIZE"
        value = "10" # keep pools small to avoid connection storms at scale-out
      }
      # only injected when the in-country cluster is enabled
      dynamic "env" {
        for_each = var.enable_in_country_cluster ? [1] : []
        content {
          name = "IN_COUNTRY_MONGODB_URI"
          value_source {
            secret_key_ref {
              secret  = "in-country-connection-string"
              version = "latest"
            }
          }
        }
      }
    }
    # Direct VPC egress through the region's Cloud NAT, so Atlas only sees
    # the single static egress IP.
    vpc_access {
      network_interfaces {
        network    = data.google_compute_network.vpc.name
        subnetwork = "marketing-demo-subnet"
      }
      egress = "ALL_TRAFFIC"
    }
  }
  depends_on = [google_project_service.run]
}

resource "google_project_service" "run" {
  project = var.gcp_project_id
  service = "run.googleapis.com"
}

# --- Cloud Run jobs ----------------------------------------------------------

resource "google_cloud_run_v2_job" "seed" {
  name                = "seed"
  location            = var.gcp_region
  deletion_protection = false
  template {
    template {
      service_account = local.foundation.jobs_service_account
      containers {
        image   = "${local.image_base}/api:latest"
        command = ["python"]
        args    = ["/app/seed/seed.py", "--scale", "medium"]
        env {
          name = "MONGODB_URI"
          value_source {
            secret_key_ref {
              secret  = "mongodb-connection-string"
              version = "latest"
            }
          }
        }
        env {
          name  = "GCP_PROJECT_ID"
          value = var.gcp_project_id
        }
      }
    }
  }
}

resource "google_cloud_run_v2_job" "sync_bq_to_atlas" {
  name                = "sync-bq-to-atlas"
  location            = var.gcp_region
  deletion_protection = false
  template {
    template {
      service_account = local.foundation.jobs_service_account
      containers {
        image = "${local.image_base}/sync:latest"
        env {
          name = "MONGODB_URI"
          value_source {
            secret_key_ref {
              secret  = "mongodb-connection-string"
              version = "latest"
            }
          }
        }
        env {
          name  = "GCP_PROJECT_ID"
          value = var.gcp_project_id
        }
      }
    }
  }
}

resource "google_cloud_run_v2_job" "loadtest" {
  for_each            = toset(var.loadtest_regions)
  name                = "loadtest-${each.key}"
  location            = each.key
  deletion_protection = false
  template {
    template {
      service_account = local.foundation.jobs_service_account
      containers {
        image = "${local.image_base}/loadtest:latest"
        env {
          name  = "LOADTEST_REGION"
          value = each.key
        }
        env {
          name = "MONGODB_URI"
          value_source {
            secret_key_ref {
              secret  = "mongodb-connection-string"
              version = "latest"
            }
          }
        }
        env {
          name  = "API_BASE"
          value = "https://${google_cloud_run_v2_service.api.uri}"
        }
      }
      # egress through this region's NAT IP
      vpc_access {
        network_interfaces {
          network    = data.google_compute_network.vpc.name
          subnetwork = google_compute_subnetwork.loadtest_subnet[each.key].name
        }
        egress = "ALL_TRAFFIC"
      }
    }
  }
}

# --- Cloud Scheduler: sync every 15 min, paused by default -------------------

resource "google_cloud_scheduler_job" "sync" {
  name     = "sync-bq-to-atlas-schedule"
  region   = var.gcp_region
  paused   = var.sync_paused
  schedule = var.sync_schedule
  retry_config {
    retry_count = 1
  }
  http_target {
    http_method = "POST"
    uri         = "${google_cloud_run_v2_service.api.uri}/chapters/3/run"
    oidc_token {
      service_account_email = local.foundation.jobs_service_account
    }
  }
}

# Public, unauthenticated access to the demo UI/API.
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.gcp_region
  role     = "roles/run.invoker"
  member   = "allUsers"
}
