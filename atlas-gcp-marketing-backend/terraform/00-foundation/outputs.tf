output "project_id" {
  value = mongodbatlas_project.main.id
}

output "main_cluster_connection_string" {
  value     = mongodbatlas_advanced_cluster.main.connection_strings[0].standard_srv
  sensitive = true
}

output "in_country_cluster_connection_string" {
  value     = var.enable_in_country_cluster ? mongodbatlas_advanced_cluster.in_country[0].connection_strings[0].standard_srv : ""
  sensitive = true
}

output "nat_egress_ip" {
  value = google_compute_address.nat_ip.address
}

output "artifact_registry" {
  value = "${var.gcp_region}-docker.pkg.dev/${var.gcp_project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "bq_dataset" {
  value = google_bigquery_dataset.lake.dataset_id
}

output "api_service_account" {
  value = google_service_account.api.email
}

output "jobs_service_account" {
  value = google_service_account.jobs.email
}
