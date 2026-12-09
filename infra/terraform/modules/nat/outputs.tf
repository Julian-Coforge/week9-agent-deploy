output "private_openai_subnet_id" {
  description = "ID of the private-openai subnet, where the OpenAI task runs."
  value       = aws_subnet.private_openai.id
}

output "openai_task_security_group_id" {
  description = "ID of the OpenAI task's security group."
  value       = aws_security_group.openai_task.id
}
