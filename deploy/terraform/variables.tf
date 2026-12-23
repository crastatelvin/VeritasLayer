variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-central-1"
}

variable "name" {
  description = "Resource name prefix."
  type        = string
  default     = "veritaslayer"
}

variable "vpc_cidr" {
  description = "VPC CIDR."
  type        = string
  default     = "10.42.0.0/16"
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.large"
}

variable "db_password" {
  description = "Initial database password (use Secrets Manager in real deployments)."
  type        = string
  sensitive   = true
}

variable "retention_days" {
  description = "S3 Object Lock retention for payload objects."
  type        = number
  default     = 30
}
