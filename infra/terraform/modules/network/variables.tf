variable "prefix" {
  description = "Shared-account prefix that starts every resource name."
  type        = string
}

variable "vpc_cidr" {
  description = "Address range of the VPC."
  type        = string
}

variable "bedrock_subnet_cidr" {
  description = "Address range of the private-bedrock subnet, inside vpc_cidr."
  type        = string
}

variable "availability_zone" {
  description = "The one availability zone every subnet uses."
  type        = string
}
