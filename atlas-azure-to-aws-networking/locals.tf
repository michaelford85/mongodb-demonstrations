# Computed values shared across all files.

locals {
  # AWS region derived from the Atlas region: the cluster and all AWS-side
  # resources must live in the same region for PrivateLink to work.
  # Atlas region names are uppercase with underscores; AWS names lowercase
  # with hyphens.
  aws_region = lower(replace(var.atlas_region, "_", "-"))

  name_prefix = var.name_prefix

  common_tags = merge(
    {
      purpose    = "education"
      owner      = "unset"
      expire_on  = "unset"
      demo       = "atlas-azure-to-aws-networking"
      managed_by = "terraform"
    },
    var.tags,
  )

  # Azure network plan. GatewaySubnet is created with Option 2 only, but its
  # CIDR is fixed here because Azure reserves the name.
  azure_app_subnet_cidr     = cidrsubnet(var.azure_vnet_cidr, 8, 1)     # 10.10.1.0/24 with defaults
  azure_gateway_subnet_cidr = cidrsubnet(var.azure_vnet_cidr, 11, 2040) # 10.10.255.0/27 with defaults

  # The two halves of the VPN (Option 2).
  aws_public_subnet_cidrs = [cidrsubnet(var.aws_vpc_cidr, 3, 0), cidrsubnet(var.aws_vpc_cidr, 3, 1)]

  # Static tunnel keys for for_each (values are read from the AWS VPN
  # connection after apply, keys must be known at plan time).
  vpn_tunnels = {
    "tunnel1" = 0
    "tunnel2" = 1
  }

  enabled_options = concat(
    var.enable_option1_public_tls ? ["option1-public-tls"] : [],
    var.enable_option2_private_vpn ? ["option2-private-vpn"] : [],
  )
}
