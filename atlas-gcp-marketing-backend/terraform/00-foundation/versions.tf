terraform {
  required_version = ">= 1.6.0"
  backend "local" {}
  required_providers {
    mongodbatlas = {
      source  = "mongodb/mongodbatlas"
      version = "~> 1.26"
    }
    google = {
      source  = "hashicorp/google"
      version = "~> 6.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "mongodbatlas" {
  # Credentials come from the environment, never from files:
  #   MONGODB_ATLAS_PUBLIC_KEY / MONGODB_ATLAS_PRIVATE_KEY, or
  #   MONGODB_ATLAS_CLIENT_ID  / MONGODB_ATLAS_CLIENT_SECRET (service account)
}

provider "google" {
  project = var.gcp_project_id
  region  = var.gcp_region
  # Prefer: gcloud auth application-default login
  # Or: GOOGLE_APPLICATION_CREDENTIALS=/path/outside/repo/key.json
}
