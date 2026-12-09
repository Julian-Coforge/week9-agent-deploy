# Everything internet-facing for the OpenAI variant. The root creates this module only while
# enable_openai_variant is true, so turning it off removes every path out of the VPC. It is not
# given any private-bedrock resource, so nothing here can route or open the Bedrock path.

data "aws_region" "current" {}

resource "aws_internet_gateway" "this" {
  vpc_id = var.vpc_id

  tags = { Name = "${var.prefix}-igw" }
}

resource "aws_subnet" "public" {
  vpc_id            = var.vpc_id
  cidr_block        = var.public_subnet_cidr
  availability_zone = var.availability_zone

  tags = { Name = "${var.prefix}-public" }
}

resource "aws_route_table" "public" {
  vpc_id = var.vpc_id

  tags = { Name = "${var.prefix}-public" }
}

resource "aws_route" "public_to_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

resource "aws_eip" "nat" {
  domain = "vpc"

  tags = { Name = "${var.prefix}-nat" }
}

resource "aws_nat_gateway" "this" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.public.id

  tags = { Name = "${var.prefix}-nat" }

  # Nothing above references the internet gateway, so Terraform could otherwise create the NAT
  # gateway first. The provider documentation asks for this order.
  depends_on = [aws_internet_gateway.this]
}

resource "aws_subnet" "private_openai" {
  vpc_id            = var.vpc_id
  cidr_block        = var.private_openai_subnet_cidr
  availability_zone = var.availability_zone

  tags = { Name = "${var.prefix}-private-openai" }
}

resource "aws_route_table" "private_openai" {
  vpc_id = var.vpc_id

  tags = { Name = "${var.prefix}-private-openai" }
}

resource "aws_route" "private_openai_to_nat" {
  route_table_id         = aws_route_table.private_openai.id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.this.id
}

resource "aws_route_table_association" "private_openai" {
  subnet_id      = aws_subnet.private_openai.id
  route_table_id = aws_route_table.private_openai.id
}

resource "aws_security_group" "openai_task" {
  name        = "${var.prefix}-openai-task"
  description = "OpenAI variant task. No inbound. Outbound 443 only."
  vpc_id      = var.vpc_id
}

# api.openai.com has no fixed addresses, so the destination is anywhere, on 443 only. The same
# rule reaches the interface endpoints, whose addresses are inside the VPC.
resource "aws_vpc_security_group_egress_rule" "openai_task_to_internet" {
  security_group_id = aws_security_group.openai_task.id
  description       = "HTTPS to api.openai.com through the NAT gateway, and to the endpoints"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"

  tags = { Name = "${var.prefix}-openai-task-to-internet" }
}

# Private DNS sends the OpenAI task's ECR, logs and Secrets Manager calls to the endpoints, so the
# endpoint security group must admit it too.
resource "aws_vpc_security_group_ingress_rule" "endpoint_from_openai_task" {
  security_group_id            = var.endpoint_security_group_id
  description                  = "HTTPS from the OpenAI task"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.openai_task.id

  tags = { Name = "${var.prefix}-endpoint-from-openai-task" }
}

# Only the OpenAI variant reads a secret, so this endpoint is billed only while the NAT exists.
resource "aws_vpc_endpoint" "secretsmanager" {
  vpc_id              = var.vpc_id
  service_name        = "com.amazonaws.${data.aws_region.current.region}.secretsmanager"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = [aws_subnet.private_openai.id]
  security_group_ids  = [var.endpoint_security_group_id]
  private_dns_enabled = true

  tags = { Name = "${var.prefix}-secretsmanager" }
}
