# Outputs consumed by scripts/verify.sh and printed for the operator.
#
# db_password is marked sensitive: scripts read outputs via
# `terraform output -json` and build connection strings on the VM without
# ever printing the password.

output "atlas_project_id" {
  description = "Atlas project ID."
  value       = mongodbatlas_project.this.id
}

output "atlas_cluster_name" {
  description = "Atlas cluster name."
  value       = mongodbatlas_advanced_cluster.this.name
}

output "atlas_standard_srv" {
  description = "Standard public SRV connection string (Option 1 path)."
  value       = try(mongodbatlas_advanced_cluster.this.connection_strings.standard_srv, null)
}

output "atlas_private_endpoint_srv" {
  description = "Private-endpoint-aware SRV connection string (Option 2 path). Null unless Option 2 is enabled."
  value       = local.private_srv
}

output "db_username" {
  description = "Demo database user name."
  value       = var.db_username
}

output "db_password" {
  description = "Generated database user password. Sensitive: never printed, only injected into run-command scripts."
  value       = random_password.db_user.result
  sensitive   = true
}

output "azure_resource_group" {
  description = "Azure resource group holding the demo."
  value       = azurerm_resource_group.this.name
}

output "azure_vm_name" {
  description = "Test VM name used by `az vm run-command invoke`."
  value       = azurerm_linux_virtual_machine.this.name
}

output "nat_public_ip" {
  description = "Static egress IP of the NAT gateway (the Option 1 access list entry)."
  value       = azurerm_public_ip.nat.ip_address
}

output "aws_vpc_endpoint_id" {
  description = "Interface endpoint ID towards Atlas. Null unless Option 2 is enabled."
  value       = var.enable_option2_private_vpn ? aws_vpc_endpoint.atlas[0].id : null
}

output "aws_vpn_connection_id" {
  description = "VPN connection ID towards Azure. Null unless Option 2 is enabled."
  value       = var.enable_option2_private_vpn ? aws_vpn_connection.azure[0].id : null
}

output "azure_vpn_gateway_public_ip" {
  description = "Public IP of the Azure VPN gateway. Null unless Option 2 is enabled."
  value       = var.enable_option2_private_vpn ? azurerm_public_ip.vpn_gateway[0].ip_address : null
}

output "enabled_options" {
  description = "Which connectivity options are enabled in this deployment."
  value       = local.enabled_options
}

output "aws_region" {
  description = "Derived AWS region (from atlas_region) used for all AWS resources."
  value       = local.aws_region
}

output "aws_vpc_cidr" {
  description = "Transit VPC CIDR, used by verify.sh for expected private ranges."
  value       = var.enable_option2_private_vpn ? var.aws_vpc_cidr : null
}
