# ECS Fargate: web, api, worker, scheduler and a one-off migration task (run by the deploy pipeline).

resource "aws_ecs_cluster" "main" {
  name = "aakshara-${var.environment}"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  for_each          = toset(["web", "api", "worker", "scheduler", "migrate"])
  name              = "/aakshara/${var.environment}/${each.value}"
  retention_in_days = 90
  kms_key_id        = aws_kms_key.main.arn
}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "aakshara-${var.environment}-ecs-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "execution_secrets" {
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = concat([for s in aws_secretsmanager_secret.app : s.arn], [aws_secretsmanager_secret.redis_url.arn])
  }
  statement {
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.main.arn]
  }
}

resource "aws_iam_role_policy" "execution_secrets" {
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.execution_secrets.json
}

resource "aws_iam_role" "task" {
  name               = "aakshara-${var.environment}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

# Least privilege: object access to the private bucket only (presigned URLs are generated from this role).
data "aws_iam_policy_document" "task" {
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.files.arn}/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.files.arn]
  }
  statement {
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.main.arn]
  }
}

resource "aws_iam_role_policy" "task" {
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task.json
}

locals {
  api_image = "${aws_ecr_repository.app["api"].repository_url}:${var.image_tag}"
  web_image = "${aws_ecr_repository.app["web"].repository_url}:${var.image_tag}"
  api_env = [
    { name = "AAKSHARA_ENV", value = var.environment },
    { name = "AAKSHARA_HTTPS_ONLY", value = "true" },
    { name = "AAKSHARA_CORS_ORIGINS", value = jsonencode([var.public_origin]) },
    { name = "AAKSHARA_PUBLIC_BASE_URL", value = var.public_origin },
    { name = "AAKSHARA_TRUSTED_HOSTS", value = jsonencode([replace(var.public_origin, "https://", "")]) },
    { name = "AAKSHARA_STORAGE_BACKEND", value = "s3" },
    { name = "AAKSHARA_S3_BUCKET", value = aws_s3_bucket.files.bucket },
    { name = "AAKSHARA_RATE_LIMIT_BACKEND", value = "redis" },
    { name = "AAKSHARA_CELERY_EAGER", value = "false" },
    { name = "AAKSHARA_CAPTCHA_PROVIDER", value = "turnstile" },
    { name = "AAKSHARA_MALWARE_SCANNER", value = "clamav" },
  ]
  api_secrets = [
    { name = "AAKSHARA_SECRET_KEY", valueFrom = aws_secretsmanager_secret.app["secret-key"].arn },
    { name = "AAKSHARA_DATABASE_URL", valueFrom = aws_secretsmanager_secret.app["database-url"].arn },
    { name = "AAKSHARA_CAPTCHA_SECRET", valueFrom = aws_secretsmanager_secret.app["captcha-secret"].arn },
    { name = "AAKSHARA_REDIS_URL", valueFrom = aws_secretsmanager_secret.redis_url.arn },
  ]
  services = {
    api       = { image = local.api_image, command = null, port = 8000, cpu = 512, memory = 1024, count = var.api_desired_count }
    worker    = { image = local.api_image, command = ["celery", "-A", "aakshara.workers.celery_app:app", "worker", "-l", "info"], port = null, cpu = 512, memory = 1024, count = var.worker_desired_count }
    scheduler = { image = local.api_image, command = ["celery", "-A", "aakshara.workers.celery_app:app", "beat", "-l", "info", "-s", "/tmp/celerybeat-schedule"], port = null, cpu = 256, memory = 512, count = 1 }
    web       = { image = local.web_image, command = null, port = 3000, cpu = 256, memory = 512, count = var.web_desired_count }
  }
}

resource "aws_ecs_task_definition" "svc" {
  for_each                 = local.services
  family                   = "aakshara-${var.environment}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  container_definitions = jsonencode([{
    name                   = each.key
    image                  = each.value.image
    command                = each.value.command
    essential              = true
    readonlyRootFilesystem = false
    user                   = "10001"
    portMappings           = each.value.port == null ? [] : [{ containerPort = each.value.port, protocol = "tcp" }]
    environment            = each.key == "web" ? [{ name = "AAKSHARA_HTTPS", value = "true" }] : local.api_env
    secrets                = each.key == "web" ? [] : local.api_secrets
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app[each.key].name
        awslogs-region        = var.region
        awslogs-stream-prefix = each.key
      }
    }
  }])
}

resource "aws_ecs_service" "svc" {
  for_each        = local.services
  name            = each.key
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.svc[each.key].arn
  desired_count   = each.value.count
  launch_type     = "FARGATE"
  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true # automatic rollback to the previous task definition on failed deploys
  }
  dynamic "load_balancer" {
    for_each = each.key == "api" ? [aws_lb_target_group.api.arn] : each.key == "web" ? [aws_lb_target_group.web.arn] : []
    content {
      target_group_arn = load_balancer.value
      container_name   = each.key
      container_port   = each.value.port
    }
  }
}

# One-off migration task (owner URL) invoked by the deploy pipeline before services roll.
resource "aws_ecs_task_definition" "migrate" {
  family                   = "aakshara-${var.environment}-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  container_definitions = jsonencode([{
    name        = "migrate"
    image       = local.api_image
    command     = ["alembic", "upgrade", "head"]
    essential   = true
    user        = "10001"
    environment = local.api_env
    secrets = concat(local.api_secrets, [
      { name = "AAKSHARA_DATABASE_OWNER_URL", valueFrom = aws_secretsmanager_secret.app["database-owner-url"].arn },
    ])
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app["migrate"].name
        awslogs-region        = var.region
        awslogs-stream-prefix = "migrate"
      }
    }
  }])
}
