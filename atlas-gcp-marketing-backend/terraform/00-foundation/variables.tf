variable "atlas_project_id" {
  description = "ID of the EXISTING Atlas project to create clusters in (required; project-level API keys)."
  type        = string
}

variable "project_name" {
  description = "Atlas project name for the main cluster."
  type        = string
  default     = "acme-ag-marketing"
}

variable "gcp_project_id" {
  description = "GCP project ID."
  type        = string
}

variable "gcp_region" {
  description = "GCP region for the app and the main cluster (must match a valid Atlas GCP region)."
  type        = string
  default     = "us-central1"
}

variable "cluster_tier" {
  description = "Atlas cluster tier. Default M10 is fine for the demo."
  type        = string
  default     = "M10"
}

variable "atlas_gcp_region_main" {
  description = "Atlas region name for the main cluster. Atlas uses legacy GCP names: us-central1 = CENTRAL_US, europe-west3 = EUROPE_WEST_3, asia-south1 = ASIA_SOUTH_1."
  type        = string
  default     = "CENTRAL_US"
}

variable "enable_in_country_cluster" {
  description = "Optional second, small cluster for a regulated jurisdiction. Same Atlas project (project-level keys); production would use a dedicated project. Off by default."
  type        = bool
  default     = false
}

variable "in_country_code" {
  description = "Country routed to the in-country cluster when enabled."
  type        = string
  default     = "DE"
}

variable "atlas_gcp_region_in_country" {
  description = "Atlas region name for the in-country cluster."
  type        = string
  default     = "EUROPE_WEST_3"
}

variable "developer_cidr" {
  description = "CIDR allowed to reach Atlas for local development (in addition to the Cloud NAT egress IP). Never 0.0.0.0/0."
  type        = string
  default     = "203.0.113.10/32"
}

variable "demo_countries" {
  description = "Countries seeded in the demo (used for KMS keys and analyst roles)."
  type        = list(string)
  default     = ["US", "CA", "BR", "AR", "DE", "FR", "PL", "ES", "IN", "ID", "ZA", "KE"]
}

variable "analyst_example_countries" {
  description = "Countries that get an example per-country analyst user."
  type        = list(string)
  default     = ["BR", "DE"]
}
