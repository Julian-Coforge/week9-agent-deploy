variable "prefix" {
  description = "Shared-account prefix that starts every resource name."
  type        = string
}

variable "vpc_id" {
  description = "ID of the VPC the endpoints serve."
  type        = string
}

variable "bedrock_subnet_id" {
  description = "ID of the private-bedrock subnet, where the interface endpoints live."
  type        = string
}

variable "bedrock_route_table_id" {
  description = "ID of the private-bedrock route table, the only one the S3 gateway attaches to."
  type        = string
}

variable "endpoint_security_group_id" {
  description = "ID of the security group on every interface endpoint."
  type        = string
}

variable "bedrock_inference_profile_arn" {
  description = "ARN of the GPT-6.2 Sol inference profile, the first resource the bedrock-runtime endpoint policy admits."
  type        = string
}

variable "bedrock_foundation_model_arn" {
  description = "ARN of the GPT-6.2 Sol foundation model in us-east-1, the second resource the bedrock-runtime endpoint policy admits."
  type        = string
}
