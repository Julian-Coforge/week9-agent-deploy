data "aws_region" "current" {}

# The AWS-managed list of S3 address ranges in this region. Read here rather than taken from the
# S3 gateway endpoint, so this module does not depend on modules/endpoints.
data "aws_ec2_managed_prefix_list" "s3" {
  name = "com.amazonaws.${data.aws_region.current.region}.s3"
}

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.prefix}-vpc" }
}

resource "aws_subnet" "private_bedrock" {
  vpc_id            = aws_vpc.this.id
  cidr_block        = var.bedrock_subnet_cidr
  availability_zone = var.availability_zone

  tags = { Name = "${var.prefix}-private-bedrock" }
}

# No aws_route on this table, ever. The local route is implicit and the S3 gateway endpoint
# attaches from modules/endpoints, so a Bedrock task has no path out of the VPC.
resource "aws_route_table" "private_bedrock" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.prefix}-private-bedrock" }
}

resource "aws_route_table_association" "private_bedrock" {
  subnet_id      = aws_subnet.private_bedrock.id
  route_table_id = aws_route_table.private_bedrock.id
}

# Rules are standalone resources, never inline blocks, so a test can list every rule on a group.
# Terraform removes the allow-all egress rule AWS adds to a new group, so a group with no egress
# resource sends nothing.
resource "aws_security_group" "bedrock_task" {
  name        = "${var.prefix}-bedrock-task"
  description = "Bedrock variant task. No inbound. Outbound 443 to the endpoints and S3 only."
  vpc_id      = aws_vpc.this.id
}

resource "aws_security_group" "endpoint" {
  name        = "${var.prefix}-endpoint"
  description = "Interface endpoints. Inbound 443 from the task security groups only."
  vpc_id      = aws_vpc.this.id
}

resource "aws_vpc_security_group_egress_rule" "bedrock_task_to_endpoints" {
  security_group_id            = aws_security_group.bedrock_task.id
  description                  = "HTTPS to the interface endpoints"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.endpoint.id

  tags = { Name = "${var.prefix}-bedrock-task-to-endpoints" }
}

# ECR serves image layers from S3, whose addresses are outside the VPC CIDR. The S3 gateway
# endpoint carries the traffic; this rule lets it leave the task.
resource "aws_vpc_security_group_egress_rule" "bedrock_task_to_s3" {
  security_group_id = aws_security_group.bedrock_task.id
  description       = "HTTPS to S3 through the gateway endpoint, for ECR image layers"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  prefix_list_id    = data.aws_ec2_managed_prefix_list.s3.id

  tags = { Name = "${var.prefix}-bedrock-task-to-s3" }
}

resource "aws_vpc_security_group_ingress_rule" "endpoint_from_bedrock_task" {
  security_group_id            = aws_security_group.endpoint.id
  description                  = "HTTPS from the Bedrock task"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.bedrock_task.id

  tags = { Name = "${var.prefix}-endpoint-from-bedrock-task" }
}
