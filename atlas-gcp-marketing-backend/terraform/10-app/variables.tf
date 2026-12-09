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

variable "enable_in_country_cluster" {
  description = "Must match the foundation variable; injects the in-country connection string into the API."
  type        = bool
  default     = false
}
