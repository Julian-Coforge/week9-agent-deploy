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

variable "bedrock_inference_profile_arn" {
  description = "ARN of the GPT-6.2 Sol inference profile the Bedrock task role may invoke."
  type        = string
}

variable "bedrock_foundation_model_arn" {
  description = "ARN of the GPT-6.2 Sol foundation model in us-east-1, the one Region the profile routes to from us-east-1."
  type        = string
}
