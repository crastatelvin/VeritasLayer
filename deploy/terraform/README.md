# Terraform/OpenTofu skeleton

A minimal AWS footprint for VeritasLayer: a VPC with private subnets, a
multi-AZ RDS Postgres 18 instance, a KMS key and an S3 bucket with Object Lock
(COMPLIANCE mode) and versioning for payload ciphertext.

This is a **skeleton**, not a complete production stack. Add at least: remote
state with locking, Secrets Manager for `db_password`, IAM roles for the API and
worker workloads, WAF, and the compute layer (EKS/ECS).

```bash
terraform init
terraform plan -var db_password="$(openssl rand -base64 24)"
```

`terraform`/`tofu` were not available in the development environment where
this skeleton was written, so it has not been validated with `terraform validate`.
