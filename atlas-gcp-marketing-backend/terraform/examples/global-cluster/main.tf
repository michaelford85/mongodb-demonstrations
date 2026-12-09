# Reference only — Global Cluster scale-out path.
#
# Not part of `make foundation` / `make app`. Requires M30+ tiers and
# dedicated config servers (no auto-scaling, no free/shared tiers).
# See ../../docs/scale-out.md for the narrative and the future shard key
# {region: 1, country: 1, _id: 1} with per-region zones.

terraform {
  required_version = ">= 1.6.0"
  required_providers {
    mongodbatlas = {
      source  = "mongodb/mongodbatlas"
      version = "~> 1.26"
    }
  }
}

variable "atlas_project_id" { type = string }
variable "project_id" { type = string }
variable "cluster_tier" {
  type    = string
  default = "M30"
}

provider "mongodbatlas" {}

resource "mongodbatlas_advanced_cluster" "global" {
  project_id     = var.project_id
  name           = "acme-ag-marketing-global"
  cluster_type   = "SHARDED"
  backup_enabled = true
  # reference example; keep it tear-downable
  termination_protection_enabled = false

  # Zones follow the future shard key {region: 1, country: 1, _id: 1}:
  # one zone per demo region so a country's shards live in its region.
  replication_specs {
    zone_name = "AMER"
    region_configs {
      provider_name = "GCP"
      region_name   = "CENTRAL_US"
      priority      = 7
      electable_specs {
        instance_size = var.cluster_tier
        node_count    = 3
      }
    }
  }
  replication_specs {
    zone_name = "EU"
    region_configs {
      provider_name = "GCP"
      region_name   = "EUROPE_WEST_3"
      priority      = 7
      electable_specs {
        instance_size = var.cluster_tier
        node_count    = 3
      }
    }
  }
  replication_specs {
    zone_name = "APAC"
    region_configs {
      provider_name = "GCP"
      region_name   = "ASIA_SOUTH_1"
      priority      = 7
      electable_specs {
        instance_size = var.cluster_tier
        node_count    = 3
      }
    }
  }
  replication_specs {
    zone_name = "AFRICA"
    region_configs {
      provider_name = "GCP"
      region_name   = "AFRICA_SOUTH_1"
      priority      = 7
      electable_specs {
        instance_size = var.cluster_tier
        node_count    = 3
      }
    }
  }
}
