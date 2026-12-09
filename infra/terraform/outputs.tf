output "role_arns" {
  description = "ARN of each execution and task role: exec_openai, exec_bedrock, task_openai, task_bedrock."
  value       = module.iam.role_arns
}

output "openai_secret_arn" {
  description = "ARN of the empty secret that holds OPENAI_API_KEY once the owner puts the value."
  value       = module.iam.openai_secret_arn
}

output "repository_url" {
  description = "Registry address of the intake repository: tag the image with it and push."
  value       = module.ecr.repository_url
}

# The only output scripts/aws_run_task.sh reads. Each task variant has one entry, null until both
# its task definition (image_digest set) and its network path exist. The Bedrock path is
# module.network, which always exists.
output "run_task" {
  description = "Region, cluster, container and, per task variant, what aws ecs run-task needs."
  value = {
    region         = local.region
    cluster        = module.ecs.cluster_name
    container_name = module.ecs.container_name
    variants = {
      openai = contains(keys(module.ecs.task_definition_arns), "openai") && var.enable_openai_variant ? {
        task_definition_arn = module.ecs.task_definition_arns["openai"]
        subnet_id           = module.nat[0].private_openai_subnet_id
        security_group_id   = module.nat[0].openai_task_security_group_id
      } : null
      bedrock = contains(keys(module.ecs.task_definition_arns), "bedrock") ? {
        task_definition_arn = module.ecs.task_definition_arns["bedrock"]
        subnet_id           = module.network.bedrock_subnet_id
        security_group_id   = module.network.bedrock_task_security_group_id
      } : null
    }
  }
}
