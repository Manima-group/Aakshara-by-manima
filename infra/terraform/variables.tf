variable "region" {
  description = "AWS region. Default Mumbai for Indian data residency (assumption, see docs/decisions.md)."
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "staging | production"
  type        = string
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production"
  }
}

variable "vpc_id" {
  description = "Existing VPC (network is provisioned by the platform team)."
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnets for ECS tasks, RDS and Redis (at least two AZs)."
  type        = list(string)
}

variable "public_subnet_ids" {
  description = "Public subnets for the load balancer."
  type        = list(string)
}

variable "certificate_arn" {
  description = "ACM certificate for the public hostnames (HTTPS only, SEC-08)."
  type        = string
}

variable "image_tag" {
  description = "Immutable image tag (git SHA) to deploy."
  type        = string
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "redis_node_type" {
  type    = string
  default = "cache.t4g.small"
}

variable "api_desired_count" {
  type    = number
  default = 2
}

variable "web_desired_count" {
  type    = number
  default = 2
}

variable "worker_desired_count" {
  type    = number
  default = 1
}

variable "public_origin" {
  description = "Public web origin, e.g. https://app.aakshara.example"
  type        = string
}
