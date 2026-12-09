SHELL := /bin/bash

# Auto-load .env into every make target's environment (never committed).
ifneq (,$(wildcard .env))
include .env
export
endif

# ACME Ag marketing platform demo — Atlas on Google Cloud (fictional data only).

define require_atlas
	@if [ -z "$$TF_VAR_atlas_project_id" ]; then \
	  echo "ERROR: .env not loaded or missing ATLAS_PROJECT_ID. Run: cp .env.example .env, fill it in, then set -a; source .env; set +a"; exit 1; fi
	@if [ -z "$$MONGODB_ATLAS_PUBLIC_KEY$$MONGODB_ATLAS_CLIENT_ID" ]; then \
	  echo "ERROR: no Atlas API keys in the environment (MONGODB_ATLAS_PUBLIC_KEY/PRIVATE_KEY or CLIENT_ID/SECRET). Load .env first."; exit 1; fi
	@if ! grep -q '^gcp_project_id *= *"[^R]' terraform/00-foundation/terraform.tfvars 2>/dev/null; then \
	  echo "ERROR: set gcp_project_id in terraform/00-foundation/terraform.tfvars (still the placeholder)"; exit 1; fi
endef

.PHONY: init foundation build app seed demo local destroy fmt validate test

init:
	$(require_atlas)
	cd terraform/00-foundation && terraform init
	cd terraform/10-app && terraform init

foundation:
	$(require_atlas)
	cd terraform/00-foundation && terraform apply

# Build the API/sync/loadtest images with Cloud Build and push to Artifact Registry.
build:
	bash scripts/build_images.sh

app:
	$(require_atlas)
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
	$(require_atlas)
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
