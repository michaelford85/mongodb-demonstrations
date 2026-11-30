variable "aws_region" {
  description = "AWS region for the VPC, DocumentDB cluster, and runner. Use the same region as the Atlas cluster (Scenario 3) for fair latency numbers."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block for the dedicated demo VPC"
  type        = string
  default     = "10.42.0.0/16"
}

variable "docdb_engine_version" {
  description = "DocumentDB engine version. 8.0 enables $vectorSearch (HNSW)."
  type        = string
  default     = "8.0"
}

variable "docdb_instance_class" {
  description = "DocumentDB instance class"
  type        = string
  default     = "db.r6g.large"
}

variable "docdb_instance_count" {
  description = "Number of DocumentDB instances (1 = single writer, no reader)"
  type        = number
  default     = 1
}

variable "docdb_master_username" {
  description = "DocumentDB master username (password is generated and stored in Secrets Manager)"
  type        = string
  default     = "demoadmin"
}

variable "runner_instance_type" {
  description = "EC2 benchmark runner instance type"
  type        = string
  default     = "t3.small"
}

variable "name_prefix" {
  description = "Prefix applied to all resource names/tags"
  type        = string
  default     = "voyage-retrieval-demo"
}

variable "owner_tag" {
  description = "Owner tag value applied to every resource"
  type        = string
  default     = "your-team"
}
