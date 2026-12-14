terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
  # Remote state: configure per environment (e.g. -backend-config=envs/staging.backend.hcl). Never commit state.
  backend "s3" {}
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project     = "aakshara"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
