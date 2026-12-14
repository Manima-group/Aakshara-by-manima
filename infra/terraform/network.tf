# Security groups and the public HTTPS load balancer.

resource "aws_security_group" "alb" {
  name        = "aakshara-${var.environment}-alb"
  description = "Public HTTPS entry"
  vpc_id      = var.vpc_id
  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"] # public website and app entry point
  }
  ingress {
    description = "HTTP (redirected to HTTPS only)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    description     = "To app tasks"
    from_port       = 0
    to_port         = 65535
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

resource "aws_security_group" "app" {
  name        = "aakshara-${var.environment}-app"
  description = "ECS tasks (web, api, worker, scheduler)"
  vpc_id      = var.vpc_id
  # Provider endpoints (payment gateway, messaging, AWS APIs) have no fixed IP ranges; egress is HTTPS-only via NAT.
  # Tighten with VPC endpoints + an egress proxy allowlist when Manima selects the live providers.
  #trivy:ignore:AVD-AWS-0104
  egress {
    description = "Outbound HTTPS to providers via NAT (payments, messaging, AWS APIs)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group_rule" "app_from_alb" {
  type                     = "ingress"
  description              = "From load balancer"
  security_group_id        = aws_security_group.app.id
  source_security_group_id = aws_security_group.alb.id
  from_port                = 3000
  to_port                  = 8000
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "app_to_db" {
  type                     = "egress"
  description              = "To PostgreSQL"
  security_group_id        = aws_security_group.app.id
  source_security_group_id = aws_security_group.db.id
  from_port                = 5432
  to_port                  = 5432
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "app_to_redis" {
  type                     = "egress"
  description              = "To Redis"
  security_group_id        = aws_security_group.app.id
  source_security_group_id = aws_security_group.redis.id
  from_port                = 6379
  to_port                  = 6379
  protocol                 = "tcp"
}

resource "aws_security_group" "db" {
  name        = "aakshara-${var.environment}-db"
  description = "PostgreSQL, reachable only from app tasks"
  vpc_id      = var.vpc_id
  ingress {
    description     = "From app tasks"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

resource "aws_security_group" "redis" {
  name        = "aakshara-${var.environment}-redis"
  description = "Redis, reachable only from app tasks"
  vpc_id      = var.vpc_id
  ingress {
    description     = "From app tasks"
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

# Public by design: it serves the public website and the institution app (HTTPS only, invalid headers dropped).
#trivy:ignore:AVD-AWS-0053
resource "aws_lb" "main" {
  name                       = "aakshara-${var.environment}"
  load_balancer_type         = "application"
  internal                   = false # public website + app
  security_groups            = [aws_security_group.alb.id]
  subnets                    = var.public_subnet_ids
  drop_invalid_header_fields = true
  enable_deletion_protection = true
}

resource "aws_lb_target_group" "web" {
  name        = "aakshara-${var.environment}-web"
  port        = 3000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path = "/"
  }
}

resource "aws_lb_target_group" "api" {
  name        = "aakshara-${var.environment}-api"
  port        = 8000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path = "/health/ready"
  }
}

resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.main.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web.arn
  }
}

# Webhooks and API calls reach the API directly (raw body preserved for signature checks, SEC-19).
resource "aws_lb_listener_rule" "api" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
  condition {
    path_pattern {
      values = ["/api/*", "/health/*"]
    }
  }
}
