variable "prefix" {
  description = "Shared-account prefix that starts every resource name."
  type        = string
}

variable "repository_url" {
  description = "Registry address of the intake repository, without a tag or digest."
  type        = string
}

variable "image_digest" {
  description = "Digest of the pushed intake image, or null for no task definitions."
  type        = string
}

variable "role_arns" {
  description = "ARN of each execution and task role, keyed as in modules/iam's local.role_policies."
  type        = map(string)
}

variable "openai_secret_arn" {
  description = "ARN of the secret ECS reads OPENAI_API_KEY from when an OpenAI task starts."
  type        = string
}

variable "openai_base_url" {
  description = "Address the OpenAI task sends its requests to, set as OPENAI_BASE_URL in the container."
  type        = string
}

variable "bedrock_inference_profile_id" {
  description = "Inference profile the Bedrock task calls, set as UW_BEDROCK_MODEL_ID in the container. The same one the task role may invoke."
  type        = string
}
