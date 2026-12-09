output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "bedrock_subnet_id" {
  description = "ID of the private-bedrock subnet, where the interface endpoints live."
  value       = aws_subnet.private_bedrock.id
}

output "bedrock_route_table_id" {
  description = "ID of the private-bedrock route table, for the S3 gateway endpoint."
  value       = aws_route_table.private_bedrock.id
}

output "endpoint_security_group_id" {
  description = "ID of the security group on every interface endpoint."
  value       = aws_security_group.endpoint.id
}

output "bedrock_task_security_group_id" {
  description = "ID of the Bedrock task's security group, given at run-task."
  value       = aws_security_group.bedrock_task.id
}
