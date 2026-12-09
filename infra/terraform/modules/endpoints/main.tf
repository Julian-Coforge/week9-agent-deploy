locals {
  # Image pull (ECR API and registry) and container logs. Every interface endpoint is billed per
  # hour, so this list is exact and a fast test holds it.
  interface_services = ["ecr.api", "ecr.dkr", "logs"]
}

data "aws_region" "current" {}

resource "aws_vpc_endpoint" "interface" {
  for_each = toset(local.interface_services)

  vpc_id            = var.vpc_id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.${each.key}"
  vpc_endpoint_type = "Interface"
  subnet_ids        = [var.bedrock_subnet_id]
  # Without an explicit group AWS would attach the VPC's default security group.
  security_group_ids = [var.endpoint_security_group_id]
  # The task calls the usual service names, which then resolve to these endpoints inside the VPC.
  private_dns_enabled = true

  tags = { Name = "${var.prefix}-${each.key}" }
}

# ECR stores image layers in S3. The gateway adds a route to S3's prefix list on the
# private-bedrock route table, and gateway endpoints cost nothing.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = var.vpc_id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [var.bedrock_route_table_id]

  tags = { Name = "${var.prefix}-s3" }
}
