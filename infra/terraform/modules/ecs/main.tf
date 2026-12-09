locals {
  # The one container in every task definition. run-task overrides address it by this name.
  container_name = "intake"

  # The only place task variants are declared: variant => the module.iam roles it runs under.
  # Its container definition is container_definitions/<variant>.json.tftpl. The Bedrock variant
  # (M6) adds a row, which changes this map and its expected-value test together.
  task_variants = {
    openai = { execution_role = "exec_openai", task_role = "task_openai" }
  }

  template_values = {
    container_name    = local.container_name
    repository_url    = var.repository_url
    image_digest      = var.image_digest
    openai_secret_arn = var.openai_secret_arn
    openai_base_url   = var.openai_base_url
    log_group_name    = aws_cloudwatch_log_group.intake.name
    region            = data.aws_region.current.region
  }
}

data "aws_region" "current" {}

resource "aws_ecs_cluster" "this" {
  name = var.prefix
}

# Created here, not by the awslogs driver, so the execution roles need no logs:CreateLogGroup.
# The root builds the roles' log ARN from this name, so IAM can be applied first.
resource "aws_cloudwatch_log_group" "intake" {
  name              = "/${var.prefix}/intake"
  retention_in_days = 7
}

# None until an image is pushed: the image is referenced by digest, which exists only after the
# push. Subnet and security group are given at run-task (scripts/aws_run_task.sh).
resource "aws_ecs_task_definition" "this" {
  for_each = { for variant, roles in local.task_variants : variant => roles if var.image_digest != null }

  family                   = "${var.prefix}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = var.role_arns[each.value.execution_role]
  task_role_arn            = var.role_arns[each.value.task_role]
  container_definitions    = templatefile("${path.module}/container_definitions/${each.key}.json.tftpl", local.template_values)

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
}
