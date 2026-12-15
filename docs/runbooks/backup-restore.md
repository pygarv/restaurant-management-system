# Backup and restore

## What is backed up

`infra/scripts/backup.sh` writes a PostgreSQL dump and a copy of uploaded media. Terraform installs it as a nightly job at 02:00 on the instance. Files are kept 14 days on disk and uploaded to the client's S3 bucket (kept 35 days for dumps).

## Run one now

```
sudo BACKUP_BUCKET=<bucket> /opt/rms/infra/scripts/backup.sh
```

## Restore

1. Copy the dump to the instance (from S3: `aws s3 cp s3://<bucket>/db/<file> .`).
2. `sudo /opt/rms/infra/scripts/restore.sh /path/to/db-<stamp>.dump`. It asks for confirmation, replaces the database and starts the stack again.
3. Sign in and check today's bills.

## Test restores

Restore into a spare instance or a local stack once a quarter and open the reports. A backup nobody has restored is a guess.

## Losing the instance

Run Terraform again for the client to make a new instance, restore the latest dump, and copy the `.env` secrets from the Terraform state. The encryption key matters: without the original `RMS_ENCRYPTION_KEY` and `RMS_HASH_KEY`, stored phone numbers cannot be read.
