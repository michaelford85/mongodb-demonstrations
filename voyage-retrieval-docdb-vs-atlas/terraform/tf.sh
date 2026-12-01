#!/usr/bin/env bash
# tf.sh — load ../.env, export TF_VAR_*, and drive terraform.
# Usage: ./tf.sh init|validate|fmt|plan|apply|destroy
# Nothing is committed: state, plans, and .terraform/ are gitignored.
set -euo pipefail
cd "$(dirname "$0")"

ENV_FILE=../.env
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

export TF_VAR_aws_region="${AWS_REGION:-us-east-1}"
export TF_VAR_docdb_engine_version="${DOCDB_ENGINE_VERSION:-8.0}"
export TF_VAR_docdb_instance_class="${DOCDB_INSTANCE_CLASS:-db.r6g.large}"
export TF_VAR_docdb_instance_count="${DOCDB_INSTANCE_COUNT:-1}"
export TF_VAR_runner_instance_type="${RUNNER_INSTANCE_TYPE:-t3.xlarge}"
export TF_VAR_runner_root_volume_gb="${RUNNER_ROOT_VOLUME_GB:-20}"
export TF_VAR_name_prefix="${NAME_PREFIX:-voyage-retrieval-demo}"
export TF_VAR_owner_tag="${OWNER_TAG:-your-team}"

CMD="${1:-help}"
shift || true

case "$CMD" in
  init)    terraform init "$@" ;;
  fmt)     terraform fmt -check -recursive ;;
  validate) terraform validate ;;
  plan)    terraform plan "$@" ;;
  apply)   terraform apply "$@" ;;
  destroy) terraform destroy "$@" ;;
  *) echo "usage: ./tf.sh init|fmt|validate|plan|apply|destroy" ; exit 1 ;;
esac
