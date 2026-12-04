# Shared Atlas resources: project, replica set cluster on AWS, and a database
# user with a generated throwaway password.
#
# The cluster and database user are ALWAYS created. The project IP access list
# entry below belongs to Option 1 only: with Option 2 alone, no public access
# list entry exists, which is exactly what the negative test in verify.sh
# demonstrates.

# ── Project ───────────────────────────────────────────────────────────────────
#
# By default a new project is created. Set atlas_project_id to deploy into an
# existing project instead (useful when the API key lacks the Organization
# Project Creator role).

locals {
  create_project = var.atlas_project_id == null || var.atlas_project_id == ""
  project_id     = local.create_project ? mongodbatlas_project.this[0].id : var.atlas_project_id
}

resource "mongodbatlas_project" "this" {
  count = local.create_project ? 1 : 0

  name   = "${local.name_prefix}-project"
  org_id = var.atlas_org_id

  tags = {
    purpose = "education"
    demo    = "atlas-azure-to-aws-networking"
  }

  # Region usage restriction is left at its default (commercial regions
  # allowed). FedRAMP Class D would require a gov-regions-only project
  # instead - see README.
}

# ── Cluster ───────────────────────────────────────────────────────────────────

resource "mongodbatlas_advanced_cluster" "this" {
  project_id   = local.project_id
  name         = "${local.name_prefix}-cluster"
  cluster_type = "REPLICASET"

  mongo_db_major_version = var.mongodb_major_version

  tags = {
    purpose = "education"
  }

  replication_specs = [
    {
      region_configs = [
        {
          region_name   = var.atlas_region
          priority      = 7
          provider_name = "AWS"
          electable_specs = {
            instance_size = upper(var.atlas_instance_size)
            node_count    = 3
          }
        }
      ]
    }
  ]
}

# ── Database user ─────────────────────────────────────────────────────────────
#
# Throwaway password generated per apply, scoped to readWrite on the `demo`
# database only. SCRAM-SHA-256 is the Atlas default for new password-based
# users (also the default in Atlas for Government); no override is needed.

resource "random_password" "db_user" {
  length      = 24
  special     = true
  min_upper   = 1
  min_lower   = 1
  min_numeric = 1
  min_special = 1
  # Avoid characters that complicate connection-string escaping; the string is
  # URL-encoded anyway, but simpler is safer for demo evals.
  override_special = "!@#$%*()-_=+"
}

resource "mongodbatlas_database_user" "this" {
  project_id         = local.project_id
  username           = var.db_username
  password           = random_password.db_user.result
  auth_database_name = "admin"

  roles {
    role_name     = "readWrite"
    database_name = "demo"
  }
}

# ── Option 1: IP access list entry for the NAT gateway egress IP ─────────────
#
# The NAT gateway gives the VM a single, stable egress IP. Adding it as a /32
# is the entire security model of Option 1: everything else (TLS, auth) is
# enforced by Atlas regardless, but only this IP may even reach the cluster
# over the public path.

resource "mongodbatlas_project_ip_access_list" "nat_egress" {
  count = var.enable_option1_public_tls ? 1 : 0

  project_id = local.project_id
  cidr_block = "${azurerm_public_ip.nat.ip_address}/32"
  comment    = "${local.name_prefix}: Azure NAT gateway egress IP (Option 1 public TLS path)"
}
