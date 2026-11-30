output "docdb_connection_string" {
  description = "DocumentDB connection string (password included; treat as a secret). Reachable only from inside the VPC."
  value       = "mongodb://${var.docdb_master_username}:${random_password.docdb.result}@${aws_docdb_cluster.demo.endpoint}:27017/?tls=true&replicaSet=rs0"
  sensitive   = true
}

output "docdb_endpoint" {
  description = "DocumentDB cluster endpoint (private)"
  value       = aws_docdb_cluster.demo.endpoint
}

output "docdb_engine_version" {
  value = aws_docdb_cluster.demo.engine_version
}

output "runner_instance_id" {
  description = "EC2 runner instance id; connect with `aws ssm start-session --target <id>`"
  value       = aws_instance.runner.id
}

output "runner_private_ip" {
  value = aws_instance.runner.private_ip
}

output "aws_region" {
  value = var.aws_region
}
