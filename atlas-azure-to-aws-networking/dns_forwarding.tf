# Optional DNS forwarding (Option 2 add-on).
#
# Whether this is needed depends on your cluster's hostnames - do not assume.
# verify.sh digs the private-endpoint hostnames from the Azure VM and reports
# which IPs they resolve to. Run it BEFORE enabling this toggle.
#
# Background: Atlas publishes the private-endpoint-aware hostnames as DNS
# records that ultimately CNAME to the AWS interface endpoint's generated DNS
# names. Those resolve to the endpoint's PRIVATE IPs inside the transit VPC
# when resolution works end-to-end (by default, the Atlas records are public
# DNS entries pointing at the endpoints' private addresses, so no forwarding
# is usually needed). On some setups (custom DNS resolvers on the VNet,
# conditional forwarders that capture the Atlas domain, or region/partition
# quirks) an Azure VM resolves the Atlas hostnames to PUBLIC Atlas IPs
# instead - that is when you enable this toggle.
#
# When enabled, the flow is:
#   Azure VM -> Azure DNS Private Resolver (ruleset, linked to the VNet)
#            -> Route 53 Resolver inbound endpoint in the transit VPC
#            -> VPC resolver, which returns the endpoint's private IPs.

# ── Azure DNS Private Resolver ────────────────────────────────────────────────

resource "azurerm_private_dns_resolver" "this" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name                = "${local.name_prefix}-dns-resolver"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  virtual_network_id  = azurerm_virtual_network.this.id

  tags = local.common_tags
}

# Dedicated delegated subnet for the outbound endpoint - the resolver service
# requires a subnet delegated to Microsoft.Network/dnsResolvers, which must
# not be the app subnet the VM lives in.
resource "azurerm_subnet" "dns_resolver" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name                 = "dns-resolver"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.azure_vnet_cidr, 12, 4095)] # a /28 at the top of the VNet

  delegation {
    name = "dns-resolver-delegation"

    service_delegation {
      name    = "Microsoft.Network/dnsResolvers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_private_dns_resolver_outbound_endpoint" "this" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name                    = "${local.name_prefix}-dns-out"
  private_dns_resolver_id = azurerm_private_dns_resolver.this[0].id
  location                = azurerm_private_dns_resolver.this[0].location
  subnet_id               = azurerm_subnet.dns_resolver[0].id

  tags = local.common_tags
}

resource "azurerm_private_dns_resolver_dns_forwarding_ruleset" "this" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name                                       = "${local.name_prefix}-dns-ruleset"
  resource_group_name                        = azurerm_resource_group.this.name
  location                                   = azurerm_resource_group.this.location
  private_dns_resolver_outbound_endpoint_ids = [azurerm_private_dns_resolver_outbound_endpoint.this[0].id]

  tags = local.common_tags
}

resource "azurerm_private_dns_resolver_virtual_network_link" "this" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name                      = "${local.name_prefix}-dns-link"
  dns_forwarding_ruleset_id = azurerm_private_dns_resolver_dns_forwarding_ruleset.this[0].id
  virtual_network_id        = azurerm_virtual_network.this.id
}

# Forward the Atlas hostname domains to the Route 53 Resolver inbound
# endpoint. The exact set of domains depends on how Atlas named your private
# SRV/seed hosts - check the `dig` output from verify.sh and extend the list
# below if the defaults miss yours.
resource "azurerm_private_dns_resolver_forwarding_rule" "atlas" {
  for_each = var.enable_option2_private_vpn && var.enable_dns_forwarding ? toset(["mongodb.net.", "mongodb.amazonaws.com."]) : toset([])

  name                      = "atlas-${replace(each.key, ".", "-")}"
  dns_forwarding_ruleset_id = azurerm_private_dns_resolver_dns_forwarding_ruleset.this[0].id
  domain_name               = each.key
  enabled                   = true

  dynamic "target_dns_servers" {
    for_each = local.r53_inbound_ips
    content {
      ip_address = target_dns_servers.value
      port       = 53
    }
  }
}

locals {
  # Route 53 Resolver inbound endpoint IPs as a flat list.
  r53_inbound_ips = var.enable_option2_private_vpn && var.enable_dns_forwarding ? [
    for ip in aws_route53_resolver_endpoint.this[0].ip_address : ip.ip
  ] : []
}
