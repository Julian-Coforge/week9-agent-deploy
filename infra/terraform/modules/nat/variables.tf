variable "prefix" {
  description = "Shared-account prefix that starts every resource name."
  type        = string
}

variable "vpc_id" {
  description = "ID of the VPC."
  type        = string
}

variable "availability_zone" {
  description = "The one availability zone every subnet uses, the same as private-bedrock's."
  type        = string
}

variable "public_subnet_cidr" {
  description = "Address range of the public subnet that holds the NAT gateway."
  type        = string
}

variable "private_openai_subnet_cidr" {
  description = "Address range of the private-openai subnet, where the OpenAI task runs."
  type        = string
}

variable "endpoint_security_group_id" {
  description = "ID of the security group on every interface endpoint."
  type        = string
}
