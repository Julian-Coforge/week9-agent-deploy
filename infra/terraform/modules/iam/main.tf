locals {
  # The only place roles are declared: role => the policy templates it gets as inline policies.
  # Only task_bedrock calls an AWS API; the OpenAI task role stays empty.
  role_policies = {
    exec_openai  = ["execution_base", "execution_secret"]
    exec_bedrock = ["execution_base"]
    task_openai  = []
    task_bedrock = ["task_bedrock"]
  }

  role_policy_pairs = merge([
    for role, policies in local.role_policies : {
      for policy in policies : "${role}.${policy}" => { role = role, policy = policy }
    }
  ]...)

  template_values = {
    account_id                    = var.account_id
    repository_arn                = var.repository_arn
    log_group_arn                 = var.log_group_arn
    secret_arn                    = aws_secretsmanager_secret.openai.arn
    bedrock_inference_profile_arn = var.bedrock_inference_profile_arn
    bedrock_foundation_model_arn  = var.bedrock_foundation_model_arn
  }
}

resource "aws_iam_role" "this" {
  for_each = local.role_policies

  name               = "${var.prefix}-${replace(each.key, "_", "-")}"
  assume_role_policy = templatefile("${path.module}/policies/trust.json.tftpl", local.template_values)
}

resource "aws_iam_role_policy" "this" {
  for_each = local.role_policy_pairs

  name   = "${var.prefix}-${replace(each.value.policy, "_", "-")}"
  role   = aws_iam_role.this[each.value.role].id
  policy = templatefile("${path.module}/policies/${each.value.policy}.json.tftpl", local.template_values)
}

# An empty container for OPENAI_API_KEY. The owner puts the value from their own shell, so it
# never enters Terraform state. It lives here because exec_openai's policy needs its ARN, and the
# ARN ends in a random suffix that only creating the secret reveals.
resource "aws_secretsmanager_secret" "openai" {
  name = "${var.prefix}-openai-api-key"
  # Delete at once on destroy. The default 30-day recovery window keeps the name taken, so the
  # next apply after a destroy would fail to create the secret again.
  recovery_window_in_days = 0
}
