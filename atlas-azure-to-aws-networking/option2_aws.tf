# Option 2, AWS side: a dedicated transit VPC that terminates the Azure
# site-to-site VPN and hosts the AWS PrivateLink interface endpoint to Atlas.
#
# All resources here are gated by `enable_option2_private_vpn` with `count`.
# The Shared resources in azure_base.tf and atlas.tf never change when this
# toggle flips.

# ── Transit VPC ───────────────────────────────────────────────────────────────

resource "aws_vpc" "transit" {
  count = var.enable_option2_private_vpn ? 1 : 0

  cidr_block           = var.aws_vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-transit-vpc" })
}

data "aws_availability_zones" "available" {
  count = var.enable_option2_private_vpn ? 1 : 0

  state = "available"
}

resource "aws_subnet" "transit" {
  # Two private subnets across two AZs: AWS PrivateLink interface endpoints
  # need at least two AZs for an SLA, and the VGW gets redundancy per tunnel.
  count = var.enable_option2_private_vpn ? 2 : 0

  vpc_id            = aws_vpc.transit[0].id
  cidr_block        = local.aws_public_subnet_cidrs[count.index]
  availability_zone = data.aws_availability_zones.available[0].names[count.index]

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-transit-${count.index}" })
}

# Route table with Virtual Private Gateway route propagation: the VPN-learned
# routes to the Azure VNet are installed here automatically once tunnels are
# up. That propagation is what makes the private path route correctly; a
# missing propagation is a classic failure mode (see README troubleshooting).
resource "aws_route_table" "transit" {
  count = var.enable_option2_private_vpn ? 1 : 0

  vpc_id           = aws_vpc.transit[0].id
  propagating_vgws = [aws_vpn_gateway.this[0].id]

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-transit-rt" })
}

resource "aws_route_table_association" "transit" {
  # Same count as aws_subnet.transit.
  count = var.enable_option2_private_vpn ? 2 : 0

  subnet_id      = aws_subnet.transit[count.index].id
  route_table_id = aws_route_table.transit[0].id
}

resource "aws_vpn_gateway" "this" {
  count = var.enable_option2_private_vpn ? 1 : 0

  vpc_id = aws_vpc.transit[0].id

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-vgw" })
}

# ── Site-to-site VPN towards Azure ────────────────────────────────────────────
#
# Two tunnels, static routes only (Azure side is configured with matching
# static local network gateways, one per tunnel).

resource "aws_customer_gateway" "azure" {
  count = var.enable_option2_private_vpn ? 1 : 0

  bgp_asn    = 65000
  ip_address = azurerm_public_ip.vpn_gateway[0].ip_address
  type       = "ipsec.1"

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-azure-cgw" })
}

resource "aws_vpn_connection" "azure" {
  count = var.enable_option2_private_vpn ? 1 : 0

  vpn_gateway_id      = aws_vpn_gateway.this[0].id
  customer_gateway_id = aws_customer_gateway.azure[0].id
  type                = "ipsec.1"

  # Static routes: we push the Azure VNet CIDR explicitly instead of relying
  # on BGP. Matches the Azure side, which uses static local network gateways.
  static_routes_only = true

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-azure-vpn" })
}

# Route in the transit route table towards the Azure VNet. Tunnel-learned
# routes from propagation coexist with this static route.
resource "aws_vpn_connection_route" "to_azure" {
  count = var.enable_option2_private_vpn ? 1 : 0

  destination_cidr_block = var.azure_vnet_cidr
  vpn_connection_id      = aws_vpn_connection.azure[0].id
}

# ── PrivateLink endpoint towards Atlas ────────────────────────────────────────
#
# Interface endpoint in the transit VPC, pointing at the endpoint service
# Atlas creates. Created only after Atlas's private endpoint service is
# AVAILABLE (depends_on the privatelink endpoint resource).

resource "aws_security_group" "private_endpoint" {
  count = var.enable_option2_private_vpn ? 1 : 0

  name        = "${local.name_prefix}-atlas-endpoint-sg"
  description = "Inbound to Atlas PrivateLink endpoint from the Azure VNet over the VPN"
  vpc_id      = aws_vpc.transit[0].id

  # AWS PrivateLink to Atlas uses the FULL ephemeral port range 1024-65535,
  # not just 27017. Restricting to 27017 here breaks the tunnel for some
  # connections - this is a documented troubleshooting item in the README.
  ingress {
    description = "MongoDB over PrivateLink from the Azure VNet"
    protocol    = "tcp"
    from_port   = 1024
    to_port     = 65535
    cidr_blocks = [var.azure_vnet_cidr]
  }

  egress {
    protocol    = "tcp"
    from_port   = 0
    to_port     = 65535
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-atlas-endpoint-sg" })
}

resource "aws_vpc_endpoint" "atlas" {
  count = var.enable_option2_private_vpn ? 1 : 0

  vpc_id              = aws_vpc.transit[0].id
  service_name        = mongodbatlas_privatelink_endpoint.this[0].endpoint_service_name
  vpc_endpoint_type   = "Interface"
  subnet_ids          = aws_subnet.transit[*].id
  security_group_ids  = [aws_security_group.private_endpoint[0].id]
  private_dns_enabled = false

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-atlas-endpoint" })
}

# ── Optional: Route 53 Resolver inbound endpoint (DNS forwarding) ────────────
#
# Only used when enable_dns_forwarding is true. It receives DNS queries from
# Azure (forwarded by the Azure DNS Private Resolver) and answers them from
# the VPC's resolver, which knows the interface endpoint's private IPs.

resource "aws_security_group" "dns_inbound" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name        = "${local.name_prefix}-dns-inbound-sg"
  description = "DNS queries from the Azure VNet to the Route 53 Resolver inbound endpoint"
  vpc_id      = aws_vpc.transit[0].id

  ingress {
    description = "DNS TCP from the Azure VNet"
    protocol    = "tcp"
    from_port   = 53
    to_port     = 53
    cidr_blocks = [var.azure_vnet_cidr]
  }

  ingress {
    description = "DNS UDP from the Azure VNet"
    protocol    = "udp"
    from_port   = 53
    to_port     = 53
    cidr_blocks = [var.azure_vnet_cidr]
  }

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-dns-inbound-sg" })
}

resource "aws_route53_resolver_endpoint" "this" {
  count = var.enable_option2_private_vpn && var.enable_dns_forwarding ? 1 : 0

  name      = "${local.name_prefix}-dns-inbound"
  direction = "INBOUND"

  dynamic "ip_address" {
    for_each = aws_subnet.transit[*].id
    content {
      subnet_id = ip_address.value
    }
  }

  security_group_ids = [aws_security_group.dns_inbound[0].id]

  tags = merge(local.common_tags, { Name = "${local.name_prefix}-dns-inbound" })
}
