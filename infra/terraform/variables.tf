variable "owner" {
  description = "Person who owns this infrastructure, written into the owner tag on every resource."
  type        = string
}

variable "enable_openai_variant" {
  description = "Create the OpenAI variant's internet path: internet gateway, NAT gateway, public and private-openai subnets, and the secretsmanager endpoint. The NAT costs about 1.20 USD a day, so turn it off after the demo."
  type        = bool
  default     = false
}
