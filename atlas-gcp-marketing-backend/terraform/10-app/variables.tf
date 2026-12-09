variable "gcp_project_id" {
  type = string
}

variable "gcp_region" {
  type    = string
  default = "us-central1"
}

variable "loadtest_regions" {
  description = "Regions to deploy the loadtest Cloud Run job in (each gets its own NAT egress IP, added to the Atlas access list)."
  type        = list(string)
  default     = ["us-central1", "europe-west3", "asia-south1"]
}

variable "app_image" {
  description = "API image reference in Artifact Registry (from `make build`)."
  type        = string
}

variable "loadtest_image" {
  description = "Loadtest image reference in Artifact Registry."
  type        = string
}

variable "sync_image" {
  description = "Sync job image reference in Artifact Registry."
  type        = string
}

variable "cloud_run_min_instances" {
  description = "Keep 0-1 min instances in the demo to control cold starts; see README on connection storms."
  type        = number
  default     = 0
}

variable "cloud_run_max_instances" {
  type    = number
  default = 3
}

variable "sync_schedule" {
  description = "Cloud Scheduler cron for the sync job."
  type        = string
  default     = "*/15 * * * *"
}

variable "sync_paused" {
  description = "Pause the scheduler by default so the demo controls sync timing."
  type        = bool
  default     = true
}
