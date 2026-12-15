variable "client" {
  description = "Short client name, lower case. Used in resource names."
  type        = string
}

variable "domain" {
  description = "Guest app host, for example dine.client.com. The staff app is served at ops.<domain>."
  type        = string
}

variable "route53_zone_id" {
  description = "Hosted zone for the domain. Leave empty to create DNS records by hand."
  type        = string
  default     = ""
}

variable "instance_type" {
  type    = string
  default = "t4g.small"
}

variable "disk_gb" {
  type    = number
  default = 30
}

variable "repo_url" {
  type    = string
  default = "https://github.com/pygarv/restaurant-management-system.git"
}

variable "release_tag" {
  description = "Git tag or branch to deploy."
  type        = string
  default     = "release"
}

variable "timezone" {
  type    = string
  default = "Asia/Kolkata"
}

variable "extra_env" {
  description = "Extra RMS_* settings for the .env file, such as WhatsApp or AI keys."
  type        = map(string)
  default     = {}
  sensitive   = true
}
