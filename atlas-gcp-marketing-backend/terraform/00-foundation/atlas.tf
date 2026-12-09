# --- Atlas: projects -------------------------------------------------------

resource "mongodbatlas_project" "main" {
  name   = var.project_name
  org_id = var.atlas_org_id
}

resource "mongodbatlas_project" "in_country" {
  count  = var.enable_in_country_cluster ? 1 : 0
  name   = "${var.project_name}-${lower(var.in_country_code)}-incountry"
  org_id = var.atlas_org_id
}

# --- Atlas: clusters -------------------------------------------------------

# Single-region cluster, same GCP region as Cloud Run. Holds most countries.
resource "mongodbatlas_advanced_cluster" "main" {
  project_id     = mongodbatlas_project.main.id
  name           = "${var.project_name}-main"
  cluster_type   = "REPLICASET"
  backup_enabled = true # cloud backup enabled for the demo

  replication_specs {
    region_configs {
      provider_name = "GCP"
      region_name   = var.atlas_gcp_region_main
      priority      = 7
      electable_specs {
        instance_size = var.cluster_tier
        node_count    = 3
      }
    }
  }
}

# Optional in-country cluster for the regulated jurisdiction, in its own
# Atlas project so its data is administratively isolated as well.
resource "mongodbatlas_advanced_cluster" "in_country" {
  count          = var.enable_in_country_cluster ? 1 : 0
  project_id     = mongodbatlas_project.in_country[0].id
  name           = "${var.project_name}-in-country"
  cluster_type   = "REPLICASET"
  backup_enabled = true

  replication_specs {
    region_configs {
      provider_name = "GCP"
      region_name   = var.atlas_gcp_region_in_country
      priority      = 7
      electable_specs {
        instance_size = "M10"
        node_count    = 3
      }
    }
  }
}

# Cloud backup schedule for both clusters (continuous backup demo config).
resource "mongodbatlas_cloud_backup_schedule" "main" {
  project_id               = mongodbatlas_project.main.id
  cluster_name             = mongodbatlas_advanced_cluster.main.name
  reference_hour_of_day    = 12
  reference_minute_of_hour = 0
  policy_item_hourly {
    frequency_interval = 6 # every 6 hours
    retention_unit     = "days"
    retention_value    = 1
  }
  policy_item_daily {
    frequency_interval = 1 # daily
    retention_unit     = "days"
    retention_value    = 7
  }
}

resource "mongodbatlas_cloud_backup_schedule" "in_country" {
  count                    = var.enable_in_country_cluster ? 1 : 0
  project_id               = mongodbatlas_project.in_country[0].id
  cluster_name             = mongodbatlas_advanced_cluster.in_country[0].name
  reference_hour_of_day    = 12
  reference_minute_of_hour = 0
  policy_item_hourly {
    frequency_interval = 6 # every 6 hours
    retention_unit     = "days"
    retention_value    = 1
  }
  policy_item_daily {
    frequency_interval = 1 # daily
    retention_unit     = "days"
    retention_value    = 7
  }
}

# --- Atlas: access list ----------------------------------------------------
# The static egress IP of Cloud NAT, plus an explicit developer CIDR.
# Never 0.0.0.0/0.

resource "mongodbatlas_project_ip_access_list" "nat" {
  project_id = mongodbatlas_project.main.id
  cidr_block = google_compute_address.nat_ip.address
  comment    = "Cloud Run egress via Cloud NAT (${var.gcp_region})"
}

resource "mongodbatlas_project_ip_access_list" "developer" {
  project_id = mongodbatlas_project.main.id
  cidr_block = var.developer_cidr
  comment    = "developer_cidr variable"
}

# --- Atlas: custom roles and users ----------------------------------------

resource "mongodbatlas_custom_db_role" "analyst" {
  for_each   = toset(var.analyst_example_countries)
  project_id = mongodbatlas_project.main.id
  role_name  = "analyst_${lower(each.key)}"

  # find ONLY on this country's view. Placement decides where data is stored;
  # access control and encryption decide who can read it.
  actions {
    action = "FIND"
    resources {
      collection_name = "leads_view_${lower(each.key)}"
      database_name   = "marketing"
    }
  }
}

resource "mongodbatlas_database_user" "app" {
  project_id         = mongodbatlas_project.main.id
  username           = "app_user"
  password           = random_password.app_password.result
  auth_database_name = "admin"
  scopes {
    name = mongodbatlas_advanced_cluster.main.name
    type = "CLUSTER"
  }
  roles {
    role_name     = "readWriteAnyDatabase"
    database_name = "admin"
  }
}

resource "random_password" "app_password" {
  length  = 24
  special = false
}

resource "mongodbatlas_database_user" "analyst" {
  for_each           = toset(var.analyst_example_countries)
  project_id         = mongodbatlas_project.main.id
  username           = "analyst_${lower(each.key)}"
  password           = random_password.analyst_passwords[each.key].result
  auth_database_name = "admin"
  roles {
    role_name     = "analyst_${lower(each.key)}"
    database_name = "marketing"
  }
}

resource "random_password" "analyst_passwords" {
  for_each = toset(var.analyst_example_countries)
  length   = 24
  special  = false
}
