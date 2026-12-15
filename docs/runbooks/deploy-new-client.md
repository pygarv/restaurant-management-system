# Deploy a new client

One client gets one EC2 instance, one domain and one set of secrets. Nothing is shared between clients.

## Before you start

Fill in `infra/terraform/clients/example/client.yaml` with the client: legal name, GSTIN, domain, timezone, outlet code and name, table count. You also need the client's own Meta Business account for WhatsApp (see [whatsapp.md](whatsapp.md)) and, later, their payment gateway.

## Steps

1. Copy `infra/terraform/clients/example` to `infra/terraform/clients/<client>` and set `client`, `domain`, `route53_zone_id` (or leave it empty and make the DNS records yourself) and `release_tag`.
2. `terraform init && terraform apply` in that folder. It creates the instance, a public IP, the backup bucket and, if a zone is given, `domain` and `ops.<domain>` records. Secrets are generated and written to the instance. They are also in the Terraform state, so keep the state private.
3. Wait about 10 minutes. The first boot builds the images. Follow it with `aws ssm start-session --target <instance_id>` and `tail -f /var/log/rms-bootstrap.log`.
4. Create the outlet and owner:
   ```
   cd /opt/rms/infra/compose
   docker compose exec api python -m app.cli init-outlet --code <CODE> --name "<Name>" \
     --gstin <GSTIN> --owner-email <email> --owner-password '<strong password>'
   ```
5. Open `https://ops.<domain>`, sign in as the owner. In Setup add sections and tables, categories, stations and offers; in Menu add dishes and recipes; in Staff, People add the team; in Settings set the owner WhatsApp number, Google review link and feature flags.
6. Open Manage, QR codes, print the page and put one code on each table.
7. Pair the printers: [printers.md](printers.md).
8. Take a test order and payment end to end before opening.

## Updating

Pick a new tag, then on the instance:

```
cd /opt/rms && git fetch --tags && git checkout <tag>
cd infra/compose && docker compose up -d --build
```

Migrations run when the API starts. Take a backup first ([backup-restore.md](backup-restore.md)).

## Logs and health

`docker compose ps` shows the state of each service. `docker compose logs -f api worker` follows the logs. The API answers `/healthz` inside the stack.
