output "public_ip" {
  value = aws_eip.app.public_ip
}

output "guest_url" {
  value = "https://${var.domain}"
}

output "ops_url" {
  value = "https://ops.${var.domain}"
}

output "backup_bucket" {
  value = aws_s3_bucket.data.id
}

output "instance_id" {
  description = "Open a shell with: aws ssm start-session --target <id>"
  value       = aws_instance.app.id
}
