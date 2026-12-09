output "role_arns" {
  description = "ARN of each execution and task role: exec_openai, exec_bedrock, task_openai, task_bedrock."
  value       = module.iam.role_arns
}

output "openai_secret_arn" {
  description = "ARN of the empty secret that holds OPENAI_API_KEY once the owner puts the value."
  value       = module.iam.openai_secret_arn
}
