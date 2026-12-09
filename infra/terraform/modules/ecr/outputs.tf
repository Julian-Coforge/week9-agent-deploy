output "repository_url" {
  description = "Registry address of the intake repository, without a tag or digest."
  value       = aws_ecr_repository.this.repository_url
}
