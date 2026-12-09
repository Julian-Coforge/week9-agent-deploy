# Named exactly the prefix: the root builds the execution roles' pull ARN from that name, so IAM
# can be applied before this repository exists.
resource "aws_ecr_repository" "this" {
  name = var.prefix
  # A pushed tag never moves, so the digest read after a push is the release (PLAN.md §10).
  image_tag_mutability = "IMMUTABLE"
  # terraform destroy removes the repository with the pushed images still in it.
  force_delete = true

  image_scanning_configuration {
    scan_on_push = true
  }
}
