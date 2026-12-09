SHELL := /bin/bash

# ACME Ag marketing platform demo — Atlas on Google Cloud (fictional data only).
# Credentials live in .env (git-ignored); every target that needs them sources
# .env itself, so you never have to export anything manually.

define require_atlas
	@if [ ! -f .env ]; then echo "ERROR: no .env file. Run: cp .env.example .env and fill it in"; exit 1; fi
	@set -a; . ./.env; set +a; \
	if [ -z "$$TF_VAR_atlas_project_id" ] && [ -n "$$ATLAS_PROJECT_ID" ]; then export TF_VAR_atlas_project_id=$$ATLAS_PROJECT_ID; fi; \
	if [ -z "$$TF_VAR_atlas_project_id" ]; then echo "ERROR: .env is missing ATLAS_PROJECT_ID (or TF_VAR_atlas_project_id)"; exit 1; fi; \
	if [ -n "$$ATLAS_PUBLIC_KEY" ] && [ -z "$$MONGODB_ATLAS_PUBLIC_KEY" ]; then export MONGODB_ATLAS_PUBLIC_KEY=$$ATLAS_PUBLIC_KEY; fi; \
	if [ -n "$$ATLAS_PRIVATE_KEY" ] && [ -z "$$MONGODB_ATLAS_PRIVATE_KEY" ]; then export MONGODB_ATLAS_PRIVATE_KEY=$$ATLAS_PRIVATE_KEY; fi; \
	if [ -z "$$MONGODB_ATLAS_PUBLIC_KEY$$MONGODB_ATLAS_CLIENT_ID" ]; then echo "ERROR: no Atlas API keys in .env (MONGODB_ATLAS_PUBLIC_KEY/PRIVATE_KEY or ATLAS_PUBLIC_KEY/ATLAS_PRIVATE_KEY, or CLIENT_ID/SECRET)"; exit 1; fi; \
	if ! grep -q '^gcp_project_id *= *"[^R]' terraform/00-foundation/terraform.tfvars 2>/dev/null; then echo "ERROR: set gcp_project_id in terraform/00-foundation/terraform.tfvars (still the placeholder)"; exit 1; fi; \
	echo "credentials loaded from .env"
endef

# Run a command with .env exported (Terraform reads TF_VAR_* / provider env
# vars; nothing is written to disk).
define with_env
	set -a; . ./.env; set +a; \
	[ -n "$$ATLAS_PROJECT_ID" ] && export TF_VAR_atlas_project_id=$$ATLAS_PROJECT_ID; \
	[ -n "$$ATLAS_PUBLIC_KEY" ] && [ -z "$$MONGODB_ATLAS_PUBLIC_KEY" ] && export MONGODB_ATLAS_PUBLIC_KEY=$$ATLAS_PUBLIC_KEY; \
	[ -n "$$ATLAS_PRIVATE_KEY" ] && [ -z "$$MONGODB_ATLAS_PRIVATE_KEY" ] && export MONGODB_ATLAS_PRIVATE_KEY=$$ATLAS_PRIVATE_KEY; \
	$(1)
endef

.PHONY: init foundation build app seed demo local destroy fmt validate test

init:
	$(require_atlas)
	$(call with_env,cd terraform/00-foundation && terraform init)
	$(call with_env,cd terraform/10-app && terraform init)

foundation:
	$(require_atlas)
	$(call with_env,cd terraform/00-foundation && terraform apply)

# Build the API/sync/loadtest images with Cloud Build and push to Artifact Registry.
build:
	$(call with_env,bash scripts/build_images.sh)

app:
	$(require_atlas)
	$(call with_env,cd terraform/10-app && terraform apply)

# Load sample data: writes to Atlas and to the BigQuery export tables.
seed:
	$(call with_env,bash scripts/seed.sh)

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
	$(call with_env,cd terraform/10-app && terraform destroy) || true
	@# Direct VPC egress leaves Google-managed 'serverless-ipv4-cloudrun-*'
	@# address reservations that block subnet deletion; clear and retry once.
	@set -a; . ./.env; set +a; \
	for r in us-central1 europe-west3 asia-south1; do \
	  for a in $$(gcloud compute addresses list --project "$$GCP_PROJECT_ID" --filter="name:serverless-ipv4-cloudrun AND region:$$r" --format='value(name)' 2>/dev/null); do \
	    gcloud compute addresses delete "$$a" --region $$r --project "$$GCP_PROJECT_ID" -q 2>/dev/null || true; \
	  done; \
	done; sleep 20
	$(call with_env,cd terraform/10-app && terraform destroy) || true
	$(call with_env,cd terraform/00-foundation && terraform destroy)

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
