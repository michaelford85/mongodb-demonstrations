terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      purpose = "demo"
      Name    = var.name_prefix
      owner   = var.owner_tag
      managed = "terraform"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

# --- Networking ---------------------------------------------------------------
# Dedicated VPC with private subnets in >= 2 AZs and one NAT gateway so the
# runner can reach the Voyage AI API without any public exposure.
resource "aws_vpc" "demo" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.demo.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index)
  availability_zone = data.aws_availability_zones.available.names[count.index]

  tags = { Name = "${var.name_prefix}-private-${count.index}" }
}

resource "aws_subnet" "public" {
  count                   = 1
  vpc_id                  = aws_vpc.demo.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, 10)
  availability_zone       = data.aws_availability_zones.available.names[0]
  map_public_ip_on_launch = true

  tags = { Name = "${var.name_prefix}-public" }
}

resource "aws_internet_gateway" "demo" {
  vpc_id = aws_vpc.demo.id
}

resource "aws_eip" "nat" {
  domain = "vpc"
}

resource "aws_nat_gateway" "demo" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.public[0].id
  depends_on    = [aws_internet_gateway.demo]
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.demo.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.demo.id
  }
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.demo.id

  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.demo.id
  }
}

resource "aws_route_table_association" "private" {
  count          = 2
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private.id
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public[0].id
  route_table_id = aws_route_table.public.id
}

# --- Security groups ------------------------------------------------------------
# NOTE: the AWS provider's aws_docdb_cluster resource has no security-group
# argument, so DocumentDB instances always inherit the VPC DEFAULT security
# group. Instead of creating an unattached SG, we manage the default SG's
# rules here — this is what actually controls access to the cluster.
# (Managing it also revokes its rules cleanly on destroy, avoiding the
# DependencyViolation seen when rules are added manually.)
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.demo.id

  # DocumentDB access: only from the runner SG, on 27017.
  ingress {
    protocol        = "tcp"
    from_port       = 27017
    to_port         = 27017
    security_groups = [aws_security_group.runner.id]
  }

  # Outbound everything (Voyage API, package installs, SSM).
  egress {
    protocol    = "-1"
    from_port   = 0
    to_port     = 0
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "runner" {
  name_prefix = "${var.name_prefix}-runner-"
  vpc_id      = aws_vpc.demo.id

  # No inbound rules: access is via SSM Session Manager only.
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# --- DocumentDB -------------------------------------------------------------------
resource "aws_docdb_subnet_group" "demo" {
  name       = "${var.name_prefix}-subnet-group"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_docdb_cluster_parameter_group" "demo" {
  family      = "docdb${var.docdb_engine_version}"
  name        = "${var.name_prefix}-params"
  description = "TLS on, demo tuning"

  parameter {
    name         = "tls"
    value        = "enabled"
    apply_method = "pending-reboot"
  }
}

resource "random_password" "docdb" {
  length  = 24
  special = false
}

resource "aws_secretsmanager_secret" "docdb_master" {
  name                    = "${var.name_prefix}-docdb-master"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "docdb_master" {
  secret_id = aws_secretsmanager_secret.docdb_master.id
  secret_string = jsonencode({
    username = var.docdb_master_username
    password = random_password.docdb.result
  })
}

# Instance-based DocumentDB cluster. Deletion protection is OFF for a demo;
# TLS and encryption at rest are ON.
resource "aws_docdb_cluster" "demo" {
  cluster_identifier              = "${var.name_prefix}-cluster"
  engine                          = "docdb"
  engine_version                  = var.docdb_engine_version
  master_username                 = var.docdb_master_username
  master_password                 = random_password.docdb.result
  db_subnet_group_name            = aws_docdb_subnet_group.demo.name
  db_cluster_parameter_group_name = aws_docdb_cluster_parameter_group.demo.name
  storage_encrypted               = true
  deletion_protection             = false
  backup_retention_period         = 1
  skip_final_snapshot             = true

  tags = { Name = "${var.name_prefix}-cluster" }
}

resource "aws_docdb_cluster_instance" "demo" {
  count              = var.docdb_instance_count
  identifier         = "${var.name_prefix}-instance-${count.index}"
  cluster_identifier = aws_docdb_cluster.demo.id
  instance_class     = var.docdb_instance_class
}

# --- Benchmark runner (SSM Session Manager, no public SSH) -----------------------
resource "aws_iam_role" "runner" {
  name = "${var.name_prefix}-runner-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.runner.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# Results bucket: the runner pushes benchmark results here so the laptop-side
# Streamlit dashboard can read them (no SSH, no SSM file transfer).
resource "aws_s3_bucket" "results" {
  bucket        = "${var.name_prefix}-results-${data.aws_caller_identity.current.account_id}"
  force_destroy = true # demo bucket; results are re-runnable
}

data "aws_caller_identity" "current" {}

resource "aws_iam_role_policy" "results_sync" {
  name = "${var.name_prefix}-results-sync"
  role = aws_iam_role.runner.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:GetObject", "s3:ListBucket"]
      Resource = [aws_s3_bucket.results.arn, "${aws_s3_bucket.results.arn}/*"]
    }]
  })
}

# Read-only visibility so the runner can diagnose its own connectivity
# (DocumentDB cluster status and security-group rules). No write permissions.
resource "aws_iam_role_policy" "diagnostics" {
  name = "${var.name_prefix}-runner-diagnostics"
  role = aws_iam_role.runner.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "rds:DescribeDBClusters",
        "rds:DescribeDBInstances",
        "ec2:DescribeSecurityGroups",
        "ec2:DescribeSubnets"
      ]
      Resource = "*"
    }]
  })
}

resource "aws_iam_instance_profile" "runner" {
  name = "${var.name_prefix}-runner-profile"
  role = aws_iam_role.runner.name
}

# Read the master secret and the DocumentDB TLS bundle at boot; everything
# stays inside the VPC (no public DocumentDB endpoint).
resource "aws_instance" "runner" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = var.runner_instance_type
  subnet_id              = aws_subnet.private[0].id
  vpc_security_group_ids = [aws_security_group.runner.id]
  iam_instance_profile   = aws_iam_instance_profile.runner.id

  # The default 8 GB root volume is too small for torch + model weights when
  # the hf: baseline provider is installed; size it via RUNNER_ROOT_VOLUME_GB.
  root_block_device {
    volume_size = var.runner_root_volume_gb
    volume_type = "gp3"
  }

  user_data = <<-EOF
    #!/bin/bash
    # Wait for outbound network: at first boot the NAT gateway may still be
    # provisioning, and dnf/pip fail instantly without it. Retry until ready.
    for i in $(seq 1 60); do
      curl -sS --max-time 5 https://registry.npmjs.org/ >/dev/null 2>&1 && break
      sleep 10
    done
    for i in 1 2 3 4 5; do
      dnf install -y python3.11 python3.11-pip git nmap-ncat && break
      sleep 20
    done
    # mongosh (useful for troubleshooting; DocumentDB-compatible). Ships as
    # mongodb-mongosh in the mongodb-org repo for Amazon Linux 2023.
    cat >/etc/yum.repos.d/mongodb-org.repo <<'REPO'
[mongodb-org]
name=MongoDB Repository
baseurl=https://repo.mongodb.org/yum/amazon/2023/mongodb-org/7.0/$basearch/
gpgcheck=1
enabled=1
gpgkey=https://pgp.mongodb.com/server-7.0.asc
REPO
    for i in 1 2 3 4 5; do
      dnf install -y mongodb-mongosh && break
      sleep 20
    done
    for i in 1 2 3; do
      su ec2-user -c 'python3.11 -m venv ~/venv && ~/venv/bin/pip install -U pip' && break
      sleep 20
    done
    mkdir -p /home/ec2-user/bundle
    for i in 1 2 3 4 5; do
      curl -sS --max-time 30 https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
        -o /home/ec2-user/bundle/global-bundle.pem && break
      sleep 15
    done
    chown -R ec2-user:ec2-user /home/ec2-user/bundle
  EOF

  tags = { Name = "${var.name_prefix}-runner" }
}

data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}
