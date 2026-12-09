SHELL := /bin/bash

# ACME Ag marketing platform demo — Atlas on Google Cloud (fictional data only).

.PHONY: init foundation build app seed demo local destroy fmt validate test

init:
	cd terraform/00-foundation && terraform init
	cd terraform/10-app && terraform init

foundation:
	cd terraform/00-foundation && terraform apply

# Build the API/sync/loadtest images with Cloud Build and push to Artifact Registry.
build:
	bash scripts/build_images.sh

app:
	cd terraform/10-app && terraform apply

# Load sample data: writes to Atlas and to the BigQuery export tables.
seed:
	bash scripts/seed.sh

demo:
	@echo "Cloud Run URL:"
	@cd terraform/10-app && terraform output -raw app_url

# Run everything locally: single-node MongoDB replica set + API/UI, no GCP needed.
local:
	docker compose up --build

# Teardown: app first, then foundation. This deletes clusters and data permanently.
destroy:
	@echo "This will permanently delete all Atlas clusters, Cloud Run resources and data."
	@read -p "Type DESTROY to continue: " ok && [ "$$ok" = "DESTROY" ] || (echo "aborted"; exit 1)
	cd terraform/10-app && terraform destroy
	cd terraform/00-foundation && terraform destroy

fmt:
	cd terraform/00-foundation && terraform fmt -recursive
	cd terraform/10-app && terraform fmt -recursive
	cd terraform/examples/global-cluster && terraform fmt -recursive

validate:
	cd terraform/00-foundation && terraform validate
	cd terraform/10-app && terraform validate
	cd terraform/examples/global-cluster && terraform validate

test:
	python -m pytest tests/ -q
