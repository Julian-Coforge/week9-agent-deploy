locals {
  # The shared account's prefix (PLAN.md D13). The only place it is written: every named
  # resource derives from it, and a fast test fails on a second copy or an unprefixed name.
  prefix = "cohort2-teamjulian-underwriting"
  region = "us-east-1"

  account_id = data.aws_caller_identity.current.account_id
  # Built from names, not from other modules' outputs, so -target=module.iam creates the roles
  # and the secret and nothing else.
  repository_arn = "arn:aws:ecr:${local.region}:${local.account_id}:repository/${local.prefix}"
  log_group_arn  = "arn:aws:logs:${local.region}:${local.account_id}:log-group:/${local.prefix}/intake"
}

# No profile here: the owner passes AWS_PROFILE, so the admin role is chosen per command.
provider "aws" {
  region = local.region

  default_tags {
    tags = {
      Cohort  = "cohort2"
      Team    = "teamjulian"
      Project = "underwriting"
      owner   = var.owner
      env     = "lab"
    }
  }
}

data "aws_caller_identity" "current" {}

module "iam" {
  source = "./modules/iam"

  prefix         = local.prefix
  account_id     = local.account_id
  repository_arn = local.repository_arn
  log_group_arn  = local.log_group_arn
}
