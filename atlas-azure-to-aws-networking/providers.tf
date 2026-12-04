# Provider configuration.
#
# Credential rules for this demo (nothing is hard-coded):
#
# - AWS:      your existing AWS CLI configuration is used. Optionally set
#             `aws_profile` in terraform.tfvars to select a named profile.
# - Azure:    Azure CLI authentication (`az login`). azurerm requires a
#             subscription ID, taken from the `azure_subscription_id` variable
#             or the `ARM_SUBSCRIPTION_ID` environment variable.
# - Atlas:    credentials come only from environment variables. The provider
#             natively reads MONGODB_ATLAS_CLIENT_ID / MONGODB_ATLAS_CLIENT_SECRET
#             (service account, preferred) or MONGODB_ATLAS_PUBLIC_API_KEY /
#             MONGODB_ATLAS_PRIVATE_API_KEY (API key fallback). The variables
#             below (all default null, set via TF_VAR_*) are an equivalent
#             alternative; passing null leaves the provider env-var fallback in
#             place. No secrets ever land in code or state-tracked files.

provider "mongodbatlas" {
  client_id     = var.atlas_client_id
  client_secret = var.atlas_client_secret
  public_key    = var.atlas_public_key
  private_key   = var.atlas_private_key

  # Atlas for Government uses dedicated API endpoints. When enabled, all Atlas
  # resources in this demo are created in the government environment, so the
  # credentials must also exist there (see README).
  is_mongodbgov_cloud = var.atlas_gov
}

provider "aws" {
  region  = local.aws_region
  profile = var.aws_profile

  default_tags {
    tags = local.common_tags
  }
}

provider "azurerm" {
  features {}

  # May be null: the provider then falls back to ARM_SUBSCRIPTION_ID.
  subscription_id = var.azure_subscription_id
}
