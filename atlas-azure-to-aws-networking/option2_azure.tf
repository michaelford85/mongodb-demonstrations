# Option 2, Azure side: GatewaySubnet, route-based VPN gateway, and two
# IPsec/IKEv2 tunnel connections - one per AWS tunnel outside IP - with the
# preshared keys read from the AWS VPN connection.
#
# Everything here is gated by `enable_option2_private_vpn`.

# ── GatewaySubnet ─────────────────────────────────────────────────────────────
#
# Azure requires the gateway to live in a subnet named exactly
# "GatewaySubnet", at least /27. It is added to the shared VNet and removed
# with it when Option 2 is destroyed; the shared VNet and app subnet are
# untouched.

resource "azurerm_subnet" "gateway" {
  count = var.enable_option2_private_vpn ? 1 : 0

  name                 = "GatewaySubnet"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [local.azure_gateway_subnet_cidr]
}

# ── VPN gateway ───────────────────────────────────────────────────────────────
#
# Route-based (required for the AWS VGW + static-routes design; Azure side
# routes via the connections, AWS side via route propagation).
#
# WARNING: plan for 30-45 minutes of provisioning time, and check that the
# chosen AZ SKU is currently allowed for new deployments in the target region
# (availability-zone SKUs are not offered everywhere).

resource "azurerm_public_ip" "vpn_gateway" {
  count = var.enable_option2_private_vpn ? 1 : 0

  name                = "${local.name_prefix}-vpn-pip"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.common_tags
}

resource "azurerm_virtual_network_gateway" "this" {
  count = var.enable_option2_private_vpn ? 1 : 0

  name                = "${local.name_prefix}-vgw"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name

  type     = "Vpn"
  vpn_type = "RouteBased"
  sku      = var.azure_vpn_gateway_sku

  active_active = false

  ip_configuration {
    name                 = "default"
    public_ip_address_id = azurerm_public_ip.vpn_gateway[0].id
    subnet_id            = azurerm_subnet.gateway[0].id
  }

  tags = local.common_tags
}

# ── Local network gateways: one per AWS tunnel outside IP ─────────────────────
#
# AWS provisions two tunnels per connection, each with its own outside IP.
# On the Azure side each tunnel becomes its own local network gateway +
# connection pair, sharing the preshared key of the corresponding AWS tunnel.
# The tunnel index keys are static; the outside IPs are read from the AWS VPN
# connection after apply.

locals {
  # Guarded by the toggle: these index count-gated resources, and locals are
  # evaluated even when the resources have count = 0.
  aws_tunnel_addresses = var.enable_option2_private_vpn ? [
    aws_vpn_connection.azure[0].tunnel1_address,
    aws_vpn_connection.azure[0].tunnel2_address,
  ] : []
  aws_tunnel_keys = var.enable_option2_private_vpn ? [
    aws_vpn_connection.azure[0].tunnel1_preshared_key,
    aws_vpn_connection.azure[0].tunnel2_preshared_key,
  ] : []
}

resource "azurerm_local_network_gateway" "aws_tunnel" {
  for_each = var.enable_option2_private_vpn ? local.vpn_tunnels : {}

  name                = "${local.name_prefix}-aws-${each.key}"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name

  gateway_address = local.aws_tunnel_addresses[each.value]
  address_space   = [var.aws_vpc_cidr]

  tags = local.common_tags
}

resource "azurerm_virtual_network_gateway_connection" "aws_tunnel" {
  for_each = var.enable_option2_private_vpn ? local.vpn_tunnels : {}

  name                               = "${local.name_prefix}-to-aws-${each.key}"
  location                           = azurerm_resource_group.this.location
  resource_group_name                = azurerm_resource_group.this.name
  type                               = "IPsec"
  virtual_network_gateway_id         = azurerm_virtual_network_gateway.this[0].id
  local_network_gateway_id           = azurerm_local_network_gateway.aws_tunnel[each.key].id
  shared_key                         = local.aws_tunnel_keys[each.value]
  connection_protocol                = "IKEv2"
  use_policy_based_traffic_selectors = false

  routing_weight = 10

  tags = local.common_tags
}
