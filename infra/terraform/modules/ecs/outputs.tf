output "cluster_name" {
  description = "Name of the cluster the intake tasks run in."
  value       = aws_ecs_cluster.this.name
}
