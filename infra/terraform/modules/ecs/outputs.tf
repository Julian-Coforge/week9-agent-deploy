output "cluster_name" {
  description = "Name of the cluster the intake tasks run in."
  value       = aws_ecs_cluster.this.name
}

output "container_name" {
  description = "Name of the one container in every task definition, for run-task overrides."
  value       = local.container_name
}

output "task_definition_arns" {
  description = "ARN, with revision, of each variant's task definition. Empty while image_digest is null."
  value       = { for variant, definition in aws_ecs_task_definition.this : variant => definition.arn }
}
