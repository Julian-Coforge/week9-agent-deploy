output "role_arns" {
  description = "ARN of each role, keyed as in local.role_policies."
  value       = { for key, role in aws_iam_role.this : key => role.arn }
}

output "openai_secret_arn" {
  description = "ARN of the empty OPENAI_API_KEY secret."
  value       = aws_secretsmanager_secret.openai.arn
}
