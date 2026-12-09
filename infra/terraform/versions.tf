terraform {
  # Exact, and equal to terraform_version in .github/workflows/ci.yml (a fast test checks both).
  required_version = "= 1.17.3"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.75.0"
    }
  }
}
