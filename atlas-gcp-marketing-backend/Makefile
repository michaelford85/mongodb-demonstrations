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

# Teardown: app first, then foundation, with retries for the two things
# Google does asynchronously (Direct VPC egress IP reservations and the
# KMS key ring, which GCP never deletes).
destroy:
	$(require_atlas)
	@echo "This will permanently delete all Atlas clusters, Cloud Run resources and data."
	@read -p "Type DESTROY to continue: " ok && [ "$$ok" = "DESTROY" ] || (echo "aborted"; exit 1)
	@$(MAKE) _destroy_app
	@$(MAKE) _destroy_foundation
	@$(MAKE) status

_destroy_app:
	$(call with_env,cd terraform/10-app && terraform destroy -auto-approve) || \
	  echo "(10-app destroy hit a transient error; retrying after reservation cleanup)"
	@$(MAKE) _clear_serverless_reservations
	$(call with_env,cd terraform/10-app && terraform destroy -auto-approve) || true
	$(call with_env,cd terraform/10-app && terraform destroy -auto-approve) || true

_destroy_foundation:
	$(call with_env,cd terraform/00-foundation && terraform destroy -auto-approve) || \
	  echo "(foundation destroy hit a transient error; retrying after reservation cleanup)"
	@$(MAKE) _clear_serverless_reservations
	@sleep 30
	$(call with_env,cd terraform/00-foundation && terraform destroy -auto-approve) || true
	@$(MAKE) _clear_serverless_reservations
	@sleep 20
	$(call with_env,cd terraform/00-foundation && terraform destroy -auto-approve) || true

# Direct VPC egress leaves Google-managed 'serverless-ipv4-cloudrun-*'
# address reservations after Cloud Run resources are deleted. They release
# asynchronously; poll up to 10 minutes, then continue (they cost little).
_clear_serverless_reservations:
	@set -a; . ./.env; set +a; \
	for i in $$(seq 1 10); do \
	  left=$$(gcloud compute addresses list --project "$$GCP_PROJECT_ID" --filter="name:serverless-ipv4-cloudrun" --format='value(name,region)' 2>/dev/null); \
	  [ -z "$$left" ] && echo "no serverless egress reservations left" && break; \
	  echo "$$left" | while read -r name region; do \
	    [ -z "$$name" ] && continue; \
	    region=$${region#https://www.googleapis.com/compute/v1/projects/*/regions/}; \
	    gcloud compute addresses delete "$$name" --region "$$region" --project "$$GCP_PROJECT_ID" -q >/dev/null 2>&1 || true; \
	  done; \
	  echo "waiting for egress reservations to release ($$i/10)..."; sleep 60; \
	done

# Post-destroy audit: anything still billable or that will conflict on the
# next `make foundation`.
status:
	@set -a; . ./.env 2>/dev/null; set +a; \
	echo "=== Cloud Run ==="; gcloud run services list --project "$$GCP_PROJECT_ID" 2>/dev/null | tail -n+2; gcloud run jobs list --project "$$GCP_PROJECT_ID" 2>/dev/null | tail -n+2; \
	echo "=== Compute (routers/NATs/addresses/subnets) ==="; gcloud compute routers list --project "$$GCP_PROJECT_ID" 2>/dev/null | tail -n+2; gcloud compute addresses list --project "$$GCP_PROJECT_ID" 2>/dev/null | tail -n+2; gcloud compute networks subnets list --project "$$GCP_PROJECT_ID" --format="table(name,region)" 2>/dev/null | tail -n+2; \
	echo "=== Networks ==="; gcloud compute networks list --project "$$GCP_PROJECT_ID" 2>/dev/null | tail -n+2; \
	echo "=== KMS (key rings cannot be deleted in GCP; free, and imported on next foundation) ==="; gcloud kms keyrings list --location=us-central1 --project "$$GCP_PROJECT_ID" 2>/dev/null | tail -n+2; \
	echo "=== Scheduler ==="; gcloud scheduler jobs list --project "$$GCP_PROJECT_ID" --location=us-central1 2>/dev/null | tail -n+2; \
	echo "=== done ==="

fmt: