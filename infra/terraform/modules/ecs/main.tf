resource "aws_ecs_cluster" "this" {
  name = var.prefix
}

# Created here, not by the awslogs driver, so the execution roles need no logs:CreateLogGroup.
# The root builds the roles' log ARN from this name, so IAM can be applied first.
resource "aws_cloudwatch_log_group" "intake" {
  name              = "/${var.prefix}/intake"
  retention_in_days = 7
}
