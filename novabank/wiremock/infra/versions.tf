terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.25, < 8.0"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "novabank", managed_by = "terraform" }
  }
}
