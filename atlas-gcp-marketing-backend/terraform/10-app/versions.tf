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
  }
}

# Read the foundation outputs through remote state (local backend).
data "terraform_remote_state" "foundation" {
  backend = "local"
  config = {
    path = "${path.module}/../00-foundation/terraform.tfstate"
  }
}

provider "google" {
  project = var.gcp_project_id
  region  = var.gcp_region
}

provider "mongodbatlas" {}
