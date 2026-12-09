output "app_url" {
  value = google_cloud_run_v2_service.api.uri
}

output "loadtest_jobs" {
  value = { for region, job in google_cloud_run_v2_job.loadtest : region => job.name }
}

output "sync_job" {
  value = google_cloud_run_v2_job.sync_bq_to_atlas.name
}

output "scheduler_paused" {
  value = google_cloud_scheduler_job.sync.paused
}
