# Copy this folder to clients/<client>/ and fill in the values. One folder per client, one state each.
provider "aws" {
  region = "ap-south-1"
}

module "deploy" {
  source = "../../modules/client-deploy"

  client          = "tadka"
  domain          = "dine.tadkahouse.example"
  route53_zone_id = ""
  release_tag     = "release"

  extra_env = {
    # RMS_WHATSAPP_PROVIDER = "cloud"
    # RMS_WHATSAPP_TOKEN    = "..."
  }
}

output "urls" {
  value = [module.deploy.guest_url, module.deploy.ops_url]
}

output "ip" {
  value = module.deploy.public_ip
}
