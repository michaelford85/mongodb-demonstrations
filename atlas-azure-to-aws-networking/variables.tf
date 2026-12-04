# Input variables.
#
# Secrets are never set here. Atlas credentials come from environment
# variables (see providers.tf); AWS/Azure credentials come from your CLI
# configuration (`aws`, `az login`). terraform.tfvars is git-ignored - copy
# terraform.tfvars.example and adjust locally.

variable "name_prefix" {
  description = "Prefix for all resource names. Neutral by default."
  type        = string
  default     = "xcloud-demo"
}

# ── Feature toggles ───────────────────────────────────────────────────────────
#
# Each option is fully independent. Shared infrastructure (Atlas project and
# cluster, Azure resource group / VNet / NAT gateway / test VM) is always
# created and does not change when these toggles flip.

variable "enable_option1_public_tls" {
  description = "Option 1: public connectivity from Azure to Atlas over TLS, gated by an Atlas project IP access list entry for the NAT gateway egress IP."
  type        = bool
  default     = true
}

variable "enable_option2_private_vpn" {
  description = "Option 2: private connectivity via a site-to-site VPN between Azure and an AWS transit VPC, plus an AWS PrivateLink endpoint to Atlas."
  type        = bool
  default     = false
}

variable "enable_dns_forwarding" {
  description = "Option 2 add-on: forward DNS for the Atlas private-endpoint domains from Azure to a Route 53 Resolver inbound endpoint, so private hostnames resolve to the interface endpoint's private IPs. Enable only if verify.sh shows the private SRV/host records resolving to public IPs."
  type        = bool
  default     = false
}

# ── Atlas ─────────────────────────────────────────────────────────────────────

variable "atlas_org_id" {
  description = "MongoDB Atlas organization ID (24-hex string) that owns the project."
  type        = string

  validation {
    condition     = can(regex("^[0-9a-f]{24}$", var.atlas_org_id))
    error_message = "atlas_org_id must be a 24-character hexadecimal Atlas organization ID."
  }
}

variable "atlas_project_id" {
  description = "Existing Atlas project ID to deploy into. Leave unset to create a new project in the organization (requires an API key with the Organization Project Creator role)."
  type        = string
  default     = null
}

variable "atlas_gov" {
  description = "Deploy on Atlas for Government instead of commercial Atlas (requires an Atlas for Government organization and credentials created there). Default false: the demo runs on commercial Atlas."
  type        = bool
  default     = false
}

variable "atlas_region" {
  description = "AWS region for the Atlas cluster (Atlas naming, e.g. US_EAST_1). Restricted to the four AWS regions Atlas for Government supports at FedRAMP Class C (Moderate)."
  type        = string
  default     = "US_EAST_1"

  validation {
    condition     = contains(["US_EAST_1", "US_EAST_2", "US_WEST_1", "US_WEST_2"], var.atlas_region)
    error_message = "atlas_region must be one of: US_EAST_1, US_EAST_2, US_WEST_1, US_WEST_2 (the AWS regions Atlas for Government supports at FedRAMP Class C (Moderate))."
  }
}

variable "atlas_instance_size" {
  description = "Cluster instance size. M20 is the smallest tier Atlas for Government allows; M0/M10/Flex are rejected when atlas_gov is true."
  type        = string
  default     = "M20"

  validation {
    condition     = !(var.atlas_gov && contains(["M0", "M10", "FLEX"], upper(var.atlas_instance_size)))
    error_message = "Atlas for Government requires a dedicated cluster of at least M20. M0, M10 and Flex are not allowed when atlas_gov = true."
  }
}

variable "mongodb_major_version" {
  description = "MongoDB major version for the cluster."
  type        = string
  default     = "8.0"
}

# ── Atlas credentials (optional, prefer environment variables) ────────────────

variable "atlas_client_id" {
  description = "Atlas service account client ID. Leave null to let the provider read MONGODB_ATLAS_CLIENT_ID from the environment."
  type        = string
  default     = null
  sensitive   = true
}

variable "atlas_client_secret" {
  description = "Atlas service account client secret. Leave null to let the provider read MONGODB_ATLAS_CLIENT_SECRET from the environment."
  type        = string
  default     = null
  sensitive   = true
}

variable "atlas_public_key" {
  description = "Atlas API public key (fallback when not using a service account). Leave null to let the provider read MONGODB_ATLAS_PUBLIC_API_KEY from the environment."
  type        = string
  default     = null
  sensitive   = true
}

variable "atlas_private_key" {
  description = "Atlas API private key (fallback when not using a service account). Leave null to let the provider read MONGODB_ATLAS_PRIVATE_API_KEY from the environment."
  type        = string
  default     = null
  sensitive   = true
}

# ── AWS ───────────────────────────────────────────────────────────────────────

variable "aws_profile" {
  description = "Named AWS CLI profile to use. Leave null to use the default AWS credential chain / AWS_PROFILE."
  type        = string
  default     = null
}

variable "aws_vpc_cidr" {
  description = "CIDR block for the AWS transit VPC (Option 2). Must not overlap with azure_vnet_cidr."
  type        = string
  default     = "10.20.0.0/16"
}

# ── Azure ─────────────────────────────────────────────────────────────────────

variable "azure_subscription_id" {
  description = "Azure subscription ID for the azurerm provider. Leave null to use ARM_SUBSCRIPTION_ID."
  type        = string
  default     = null
}

variable "azure_location" {
  description = "Azure region for all resources. Check that azure_vpn_gateway_sku is offered there."
  type        = string
  default     = "eastus"
}

variable "azure_vm_size" {
  description = "Size of the test VM."
  type        = string
  default     = "Standard_B2s"
}

variable "azure_vpn_gateway_sku" {
  description = "Route-based VPN gateway SKU. Defaults to an availability-zone SKU (VpnGw1AZ); verify the SKU is allowed for new deployments in azure_location. Basic VPN SKUs are not supported with AZ SKUs."
  type        = string
  default     = "VpnGw1AZ"
}

variable "azure_vnet_cidr" {
  description = "CIDR block for the Azure VNet. Must not overlap with aws_vpc_cidr."
  type        = string
  default     = "10.10.0.0/16"
}

variable "ssh_public_key_path" {
  description = "Path to an SSH public key for the test VM. The VM has no public IP and no inbound SSH; the key is required by the azurerm provider and handy only if you later add jump-box access."
  type        = string
  default     = "~/.ssh/id_rsa.pub"
}

# ── Database user ─────────────────────────────────────────────────────────────

variable "db_username" {
  description = "Name of the demo database user. The password is generated at apply time and never printed (see outputs)."
  type        = string
  default     = "demoApp"
}

# ── Tags ──────────────────────────────────────────────────────────────────────

variable "tags" {
  description = "Tags applied to every taggable resource, merged over the built-in defaults (purpose, owner, expire_on). Set owner and expire_on in terraform.tfvars."
  type        = map(string)
  default     = {}
}
