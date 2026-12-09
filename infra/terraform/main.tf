locals {
  # The shared account's prefix (PLAN.md D13). The only place it is written: every named
  # resource derives from it, and a fast test fails on a second copy or an unprefixed name.
  prefix = "cohort2-teamjulian-underwriting"
  region = "us-east-1"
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
