# Option 2, Atlas side: the private endpoint service plus the re-read of the
# cluster that produces the private-endpoint-aware SRV connection string.

# ── Atlas endpoint service ────────────────────────────────────────────────────
#
# This creates the endpoint SERVICE in Atlas (Network Load Balancer + VPC
# endpoint service in the Atlas AWS account). The consumer endpoint is the
# aws_vpc_endpoint in option2_aws.tf; they are linked by the
# privatelink_endpoint_service resource below.

resource "mongodbatlas_privatelink_endpoint" "this" {
  count = var.enable_option2_private_vpn ? 1 : 0

  project_id    = mongodbatlas_project.this.id
  provider_name = "AWS"
  region        = var.atlas_region # must match the cluster region
}

resource "mongodbatlas_privatelink_endpoint_service" "this" {
  count = var.enable_option2_private_vpn ? 1 : 0

  project_id          = mongodbatlas_privatelink_endpoint.this[0].project_id
  private_link_id     = mongodbatlas_privatelink_endpoint.this[0].private_link_id
  provider_name       = "AWS"
  endpoint_service_id = aws_vpc_endpoint.atlas[0].id
}

# ── Cluster re-read ───────────────────────────────────────────────────────────
#
# The private-endpoint connection strings are only published once the endpoint
# service link is AVAILABLE, so the cluster is re-read here with a depends_on.
# (Terraform may still need a `terraform refresh` afterwards if Atlas finished
# publishing the strings just after this read - see README troubleshooting.)

data "mongodbatlas_advanced_cluster" "post_privatelink" {
  count = var.enable_option2_private_vpn ? 1 : 0

  project_id = mongodbatlas_project.this.id
  name       = mongodbatlas_advanced_cluster.this.name

  depends_on = [mongodbatlas_privatelink_endpoint_service.this]
}

locals {
  private_srv = var.enable_option2_private_vpn ? (
    length(try(data.mongodbatlas_advanced_cluster.post_privatelink[0].connection_strings.private_endpoint, [])) > 0
    ? data.mongodbatlas_advanced_cluster.post_privatelink[0].connection_strings.private_endpoint[0].srv_connection_string
    : ""
  ) : null
}
