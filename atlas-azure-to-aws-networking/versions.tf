# Terraform version and provider pins for this demo.
#
# Providers are pinned with `~>` to the current stable major versions:
#   - mongodb/mongodbatlas  v2.x  (advanced clusters, privatelink, database users)
#   - hashicorp/aws         v6.x  (transit VPC, VPN, PrivateLink endpoint, Route 53 Resolver)
#   - hashicorp/azurerm     v5.x  (VNet, NAT gateway, VM, VPN gateway, DNS Private Resolver)
#   - hashicorp/random      v3.x  (generated database password)

terraform {
  required_version = ">= 1.6"

  required_providers {
    mongodbatlas = {
      source  = "mongodb/mongodbatlas"
      version = "~> 2.0"
    }
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }

  # Local state by design: this is an educational demo, not a shared
  # environment. State files are git-ignored and may contain secrets.
  backend "local" {}
}
