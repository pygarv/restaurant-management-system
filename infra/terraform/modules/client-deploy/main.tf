# One client = one EC2 instance running the Docker Compose stack, plus a bucket for backups.

locals {
  name = "rms-${var.client}"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_ssm_parameter" "ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "random_password" "jwt" {
  length  = 64
  special = false
}

resource "random_password" "hash" {
  length  = 48
  special = false
}

resource "random_password" "webhook" {
  length  = 32
  special = false
}

resource "random_id" "fernet" {
  byte_length = 32
}

resource "aws_s3_bucket" "data" {
  bucket = "${local.name}-data"
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    id     = "expire-old-backups"
    status = "Enabled"
    filter { prefix = "db/" }
    expiration { days = 35 }
  }
}

resource "aws_iam_role" "host" {
  name = "${local.name}-host"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

# Shell access goes through Session Manager, so no SSH port is open.
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.host.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "bucket" {
  name = "data-bucket"
  role = aws_iam_role.host.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:GetObject", "s3:ListBucket", "s3:DeleteObject"]
      Resource = [aws_s3_bucket.data.arn, "${aws_s3_bucket.data.arn}/*"]
    }]
  })
}

resource "aws_iam_instance_profile" "host" {
  name = "${local.name}-host"
  role = aws_iam_role.host.name
}

resource "aws_security_group" "web" {
  name        = "${local.name}-web"
  description = "HTTP and HTTPS only"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    from_port        = 80
    to_port          = 80
    protocol         = "tcp"
    cidr_blocks      = ["0.0.0.0/0"]
    ipv6_cidr_blocks = ["::/0"]
  }
  ingress {
    from_port        = 443
    to_port          = 443
    protocol         = "tcp"
    cidr_blocks      = ["0.0.0.0/0"]
    ipv6_cidr_blocks = ["::/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_instance" "app" {
  ami                    = data.aws_ssm_parameter.ami.value
  instance_type          = var.instance_type
  iam_instance_profile   = aws_iam_instance_profile.host.name
  vpc_security_group_ids = [aws_security_group.web.id]

  root_block_device {
    volume_size = var.disk_gb
    volume_type = "gp3"
    encrypted   = true
  }
  metadata_options {
    http_tokens = "required"
  }
  user_data_replace_on_change = false
  user_data = templatefile("${path.module}/bootstrap.sh.tftpl", {
    repo_url    = var.repo_url
    release_tag = var.release_tag
    bucket      = aws_s3_bucket.data.id
    env_file = join("\n", concat(
      [
        "RMS_VERSION=${var.release_tag}",
        "DOMAIN=${var.domain}",
        "POSTGRES_PASSWORD=${random_password.db.result}",
        "RMS_JWT_SECRET=${random_password.jwt.result}",
        "RMS_ENCRYPTION_KEY=${random_id.fernet.b64_url}=",
        "RMS_HASH_KEY=${random_password.hash.result}",
        "RMS_PAYMENT_WEBHOOK_SECRET=${random_password.webhook.result}",
        "RMS_PUBLIC_BASE_URL=https://${var.domain}",
        "RMS_CORS_ORIGINS=[\"https://${var.domain}\",\"https://ops.${var.domain}\"]",
        "RMS_MEDIA_BASE_URL=https://${var.domain}/media",
        "RMS_COOKIE_SECURE=true",
        "RMS_DEFAULT_TIMEZONE=${var.timezone}",
      ],
      [for k, v in var.extra_env : "${k}=${v}"],
    ))
  })

  tags = { Name = local.name }
  lifecycle { ignore_changes = [ami] }
}

resource "aws_eip" "app" {
  instance = aws_instance.app.id
  domain   = "vpc"
}

resource "aws_route53_record" "guest" {
  count   = var.route53_zone_id == "" ? 0 : 1
  zone_id = var.route53_zone_id
  name    = var.domain
  type    = "A"
  ttl     = 300
  records = [aws_eip.app.public_ip]
}

resource "aws_route53_record" "ops" {
  count   = var.route53_zone_id == "" ? 0 : 1
  zone_id = var.route53_zone_id
  name    = "ops.${var.domain}"
  type    = "A"
  ttl     = 300
  records = [aws_eip.app.public_ip]
}
