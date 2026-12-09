variable "prefix" {
  description = "Shared-account prefix that starts every resource name."
  type        = string
}

variable "account_id" {
  description = "This account, for the trust policy's aws:SourceAccount condition."
  type        = string
}

variable "repository_arn" {
  description = "ARN of the one ECR repository the execution roles may pull from."
  type        = string
}

variable "log_group_arn" {
  description = "ARN of the one log group the execution roles may write streams to, without the :* suffix."
  type        = string
}
