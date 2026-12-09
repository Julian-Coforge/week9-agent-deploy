variable "owner" {
  description = "Person who owns this infrastructure, written into the owner tag on every resource."
  type        = string
}

variable "enable_openai_variant" {
  description = "Create the OpenAI variant's internet path: internet gateway, NAT gateway, public and private-openai subnets, and the secretsmanager endpoint. The NAT costs about 1.20 USD a day, so turn it off after the demo."
  type        = bool
  default     = false
}

variable "image_digest" {
  description = "Digest of the pushed intake image, sha256 followed by 64 hex characters. Null until the first push; the task definitions exist only once it is set."
  type        = string
  default     = null

  validation {
    condition     = var.image_digest == null || can(regex("^sha256:[0-9a-f]{64}$", var.image_digest))
    error_message = "image_digest must be a digest such as sha256:<64 lowercase hex characters>, as docker push prints it, never a tag."
  }
}

variable "openai_base_url" {
  description = "Address the OpenAI task sends its requests to. The key is provisioned through Azure Foundry, so this is the resource's OpenAI-compatible endpoint, https://<resource>.openai.azure.com/openai/v1/. It names the owner's resource, so it is set in terraform.tfvars and has no default."
  type        = string

  validation {
    condition     = can(regex("^https://", var.openai_base_url))
    error_message = "openai_base_url must start with https://, so the key is never sent in clear."
  }
}
