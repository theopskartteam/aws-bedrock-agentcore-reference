# Run this ONCE by hand (CloudShell or your laptop). It builds the three things the pipeline needs before it can run:
#   1. a bucket that keeps the Terraform state (versioned, private, encrypted)
#   2. GitHub as a trusted sign-in for AWS (OpenID Connect), so no AWS keys are ever stored in GitHub
#   3. one role the pipeline assumes, which may manage only novabank* things
# Its own state stays in this folder on purpose: it is tiny, and the pipeline must not manage its own keys.
terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.25, < 8.0"
    }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_owner" {
  description = "Your GitHub user or organization name, for example theopskart."
  type        = string
}

variable "github_repo" {
  description = "The repository name, for example novabank."
  type        = string
}

variable "create_oidc_provider" {
  description = "AWS allows only one GitHub provider per account. Set false if you already created it in guide 10."
  type        = bool
  default     = true
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "novabank", managed_by = "terraform-bootstrap" }
  }
}

data "aws_caller_identity" "me" {}

locals {
  account_id = data.aws_caller_identity.me.account_id
  repo       = "${var.github_owner}/${var.github_repo}"
}

resource "aws_s3_bucket" "state" {
  bucket = "novabank-tfstate-${local.account_id}-${var.region}"
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 0 : 1
  url   = "https://token.actions.githubusercontent.com"
}

locals {
  oidc_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
}

# Who may become this role: only your repository, and only in three situations:
# a pull request (plan), a run on main (plan), and the approved production environment (apply).
resource "aws_iam_role" "terraform" {
  name = "novabank-github-terraform"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = local.oidc_arn }
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        StringLike = {
          "token.actions.githubusercontent.com:sub" = [
            "repo:${local.repo}:pull_request",
            "repo:${local.repo}:ref:refs/heads/main",
            "repo:${local.repo}:environment:production",
          ]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "terraform" {
  name   = "terraform-novabank"
  role   = aws_iam_role.terraform.id
  policy = replace(file("${path.module}/../../ops/iam/github-terraform-policy.json"), "<ACCOUNT_ID>", local.account_id)
}

output "AWS_ROLE_ARN" {
  description = "GitHub variable AWS_ROLE_ARN"
  value       = aws_iam_role.terraform.arn
}

output "TF_STATE_BUCKET" {
  description = "GitHub variable TF_STATE_BUCKET"
  value       = aws_s3_bucket.state.id
}
