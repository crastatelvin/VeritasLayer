output "database_endpoint" {
  description = "Postgres endpoint for VERITAS_DATABASE_URL."
  value = aws_db_instance.main.endpoint
}

output "payload_bucket" {
  description = "Object-locked bucket for payload ciphertext."
  value = aws_s3_bucket.payloads.bucket
}

output "kms_key_arn" {
  description = "KMS key for tenant KEK and checkpoint signing."
  value = aws_kms_key.app.arn
}
