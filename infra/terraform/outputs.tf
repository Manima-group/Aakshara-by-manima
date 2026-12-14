output "load_balancer_dns" {
  value = aws_lb.main.dns_name
}

output "files_bucket" {
  value = aws_s3_bucket.files.bucket
}

output "db_endpoint" {
  value     = aws_db_instance.main.address
  sensitive = true
}

output "ecr_repositories" {
  value = { for k, r in aws_ecr_repository.app : k => r.repository_url }
}

output "migrate_task_definition" {
  value = aws_ecs_task_definition.migrate.arn
}
