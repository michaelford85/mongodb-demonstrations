# --- GCP: APIs -------------------------------------------------------------

locals {
  apis = [
    "run.googleapis.com",
    "compute.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "cloudkms.googleapis.com",
    "bigquery.googleapis.com",
    "cloudscheduler.googleapis.com",
    "cloudbuild.googleapis.com",
    "iam.googleapis.com",
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  project            = var.gcp_project_id
  service            = each.key
  disable_on_destroy = false
}

# --- GCP: VPC, Cloud Router, Cloud NAT (static egress IP) -------------------

resource "google_compute_network" "vpc" {
  name                    = "marketing-demo-vpc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "subnet" {
  name = "marketing-demo-subnet"
  # /16 so repeated Cloud Run revisions never exhaust Direct VPC egress IPs
  ip_cidr_range = "10.10.0.0/16"
  region        = var.gcp_region
  network       = google_compute_network.vpc.id
}

resource "google_compute_router" "router" {
  name    = "marketing-demo-router"
  region  = var.gcp_region
  network = google_compute_network.vpc.id
}

resource "google_compute_address" "nat_ip" {
  name   = "marketing-demo-nat-ip"
  region = var.gcp_region
}

resource "google_compute_router_nat" "nat" {
  name                               = "marketing-demo-nat"
  router                             = google_compute_router.router.name
  region                             = var.gcp_region
  nat_ip_allocate_option             = "MANUAL_ONLY"
  nat_ips                            = [google_compute_address.nat_ip.id]
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"
  subnetwork {
    name                    = google_compute_subnetwork.subnet.name
    source_ip_ranges_to_nat = ["ALL_IP_RANGES"]
  }
  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# --- GCP: Artifact Registry -------------------------------------------------

resource "google_artifact_registry_repository" "images" {
  project       = var.gcp_project_id
  location      = var.gcp_region
  repository_id = "marketing-demo"
  format        = "DOCKER"
  description   = "Demo container images"
}

# --- GCP: Secret Manager (connection strings; no secrets in files) ----------

resource "google_secret_manager_secret" "mongodb_connection_string" {
  secret_id = "mongodb-connection-string"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret" "in_country_connection_string" {
  count     = var.enable_in_country_cluster ? 1 : 0
  secret_id = "in-country-connection-string"
  replication {
    auto {}
  }
}

# One CSFLE master key secret per demo country, each sealed by its own
# Cloud KMS key. The app reads plaintext master key material only at runtime.
resource "google_secret_manager_secret" "csfle_master_key" {
  for_each  = toset(var.demo_countries)
  secret_id = "csfle-master-key-${lower(each.key)}"
  replication {
    auto {}
  }
}

# --- GCP: Cloud KMS, one key per demo country (CSFLE master keys) -----------

resource "google_kms_key_ring" "ring" {
  # enabling the API and using it in the same apply needs an explicit edge
  depends_on = [google_project_service.apis]
  name       = "acme-marketing-demo"
  location   = var.gcp_region
}

resource "google_kms_crypto_key" "country_key" {
  for_each                      = toset(var.demo_countries)
  name                          = "csfle-master-key-${lower(each.key)}"
  key_ring                      = google_kms_key_ring.ring.id
  rotation_period               = "7776000s"
  purpose                       = "ENCRYPT_DECRYPT"
  skip_initial_version_creation = false
}

# --- GCP: BigQuery (the lake; Atlas never replaces it) ----------------------

resource "google_bigquery_dataset" "lake" {
  dataset_id    = "marketing_lake"
  friendly_name = "ACME Ag marketing lake (fictional data)"
  location      = "US"
}

resource "google_bigquery_table" "leads_export" {
  dataset_id = google_bigquery_dataset.lake.dataset_id
  table_id   = "leads_export"
  # demo: allow `make destroy` to remove the table without a two-step apply
  deletion_protection = false
  schema = jsonencode([
    { name = "lead_ref", type = "STRING", mode = "REQUIRED" },
    { name = "country", type = "STRING", mode = "REQUIRED" },
    { name = "region", type = "STRING", mode = "REQUIRED" },
    { name = "farm_size_ha", type = "FLOAT", mode = "NULLABLE" },
    { name = "crops", type = "STRING", mode = "REPEATED" },
    { name = "customer_type", type = "STRING", mode = "NULLABLE" },
    { name = "consent", type = "BOOL", mode = "NULLABLE" },
    { name = "source_updated_at", type = "TIMESTAMP", mode = "REQUIRED" },
  ])
}

resource "google_bigquery_table" "engagement_export" {
  dataset_id          = google_bigquery_dataset.lake.dataset_id
  table_id            = "engagement_export"
  deletion_protection = false
  schema = jsonencode([
    { name = "event_id", type = "STRING", mode = "REQUIRED" },
    { name = "lead_ref", type = "STRING", mode = "REQUIRED" },
    { name = "country", type = "STRING", mode = "REQUIRED" },
    { name = "region", type = "STRING", mode = "REQUIRED" },
    { name = "topic", type = "STRING", mode = "NULLABLE" },
    { name = "event_type", type = "STRING", mode = "NULLABLE" },
    { name = "source_updated_at", type = "TIMESTAMP", mode = "REQUIRED" },
  ])
}

# --- GCP: runtime service accounts (least privilege) ------------------------

resource "google_service_account" "api" {
  account_id   = "marketing-demo-api"
  display_name = "ACME marketing demo API (fictional)"
}

resource "google_service_account" "jobs" {
  account_id   = "marketing-demo-jobs"
  display_name = "ACME marketing demo sync/seed/loadtest jobs (fictional)"
}

resource "google_service_account" "scheduler" {
  account_id   = "marketing-demo-scheduler"
  display_name = "ACME marketing demo scheduler (fictional)"
}

resource "google_project_iam_member" "api_secret_accessor" {
  project = var.gcp_project_id
  role    = "roles/secretmanager.secretAccessor"
  member  = "serviceAccount:${google_service_account.api.email}"
}

# chapter 3 runs the BigQuery->Atlas sync inline, so the API reads the lake
resource "google_project_iam_member" "api_bq_viewer" {
  project = var.gcp_project_id
  role    = "roles/bigquery.dataViewer"
  member  = "serviceAccount:${google_service_account.api.email}"
}

# chapter 1 triggers the loadtest Cloud Run job from the API
resource "google_project_iam_member" "api_run_developer" {
  project = var.gcp_project_id
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.api.email}"
}

# the API unwraps per-country CSFLE master keys at runtime
resource "google_project_iam_member" "api_kms_decrypter" {
  project = var.gcp_project_id
  role    = "roles/cloudkms.cryptoKeyDecrypter"
  member  = "serviceAccount:${google_service_account.api.email}"
}

# running the sync (queries + inserts) needs jobs.create for API and jobs SAs
resource "google_project_iam_member" "api_bq_job_user" {
  project = var.gcp_project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.api.email}"
}

resource "google_project_iam_member" "jobs_bq_job_user" {
  project = var.gcp_project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.jobs.email}"
}

resource "google_project_iam_member" "jobs_secret_accessor" {
  project = var.gcp_project_id
  role    = "roles/secretmanager.secretAccessor"
  member  = "serviceAccount:${google_service_account.jobs.email}"
}

resource "google_project_iam_member" "jobs_kms" {
  project = var.gcp_project_id
  role    = "roles/cloudkms.cryptoKeyDecrypter"
  member  = "serviceAccount:${google_service_account.jobs.email}"
}

resource "google_project_iam_member" "jobs_bq" {
  project = var.gcp_project_id
  role    = "roles/bigquery.dataEditor"
  member  = "serviceAccount:${google_service_account.jobs.email}"
}

resource "google_project_iam_member" "jobs_run" {
  project = var.gcp_project_id
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_project_iam_member" "scheduler_invoke" {
  project = var.gcp_project_id
  role    = "roles/run.invoker"
  member  = "serviceAccount:${google_service_account.scheduler.email}"
}

# Upload the CSFLE master key material for each country (generated once,
# encrypted by Cloud KMS, then stored in Secret Manager).
resource "random_password" "csfle_master" {
  for_each = toset(var.demo_countries)
  length   = 96
  special  = false
}

resource "google_kms_secret_ciphertext" "csfle_master" {
  for_each   = toset(var.demo_countries)
  crypto_key = google_kms_crypto_key.country_key[each.key].id
  plaintext  = random_password.csfle_master[each.key].result
}

resource "google_secret_manager_secret_version" "csfle_master" {
  for_each    = toset(var.demo_countries)
  secret      = google_secret_manager_secret.csfle_master_key[each.key].id
  secret_data = google_kms_secret_ciphertext.csfle_master[each.key].ciphertext
}
