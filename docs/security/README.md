# Security notes

What the system does, and what the operator must do.

## Built in

| Area | Control |
|---|---|
| Passwords | Argon2 hashes. Lockout after 5 failed sign-ins for 10 minutes. |
| Sign-in | Short-lived access tokens (15 min) with a refresh token. Staff on tablets use a PIN with a device token. |
| Guests | Scanning a table QR gives a guest token limited to that table's session, valid 8 hours. Guests never see other tables. |
| Permissions | Roles hold named permissions, checked on every staff endpoint. The ops app hides what a role cannot use, but the server is the gate. |
| Outlet isolation | Every business row carries an `outlet_id`; queries are scoped to the signed-in outlet. |
| Phone numbers | Encrypted at rest (Fernet) with a keyed hash for lookup. Masked in the app below the `customers.view_phone` permission. |
| Consent | WhatsApp marketing only to guests who opted in. STOP replies opt out immediately. Utility messages are separate. |
| Payments | Webhooks are signature-checked and a repeated delivery does not pay twice. A payment with no bill raises an alert. Money is whole paise. |
| Audit | Voids, refunds, discounts, day close, settings and device changes are written to an audit log (`GET /api/v1/audit-log`; no screen yet). |
| CSV export | Cells that start with a formula character are escaped. |
| AI | The planner sees totals and segments, never names or phone numbers. Every proposal is validated and needs human approval. |
| Rate limits | Guest join, phone entry, OTP requests and reservations are limited per client address. |
| Network | Only ports 80 and 443 are open. Shell access is through AWS Session Manager. HTTPS certificates are automatic. |
| Production guard | `RMS_ENV=prod` refuses to start without real secrets for the JWT, encryption key, hash key and Redis. |

## Operator checklist

- Keep the Terraform state private: it holds the generated secrets.
- Never lose `RMS_ENCRYPTION_KEY` and `RMS_HASH_KEY`. Phone numbers cannot be recovered without them.
- Never run `seed-demo` on a real system. It creates known passwords.
- Set the owner WhatsApp number so alerts reach someone.
- Test a restore each quarter ([backup and restore](../runbooks/backup-restore.md)).
- Apply OS updates on the instance monthly (`sudo dnf update`) and deploy new releases.

## Known limits

- The rate limiter is in memory, per API process. With one process per client this is fine; with more it is looser.
- Secrets live in a `.env` file on the instance (mode 600) and in the Terraform state. A secrets manager is a later step.
- No penetration test has been run. Do one before the first client with heavy card or wallet volume.
- With the WhatsApp provider on `console`, OTP codes are shown in the guest app and logged. Never leave a live system on `console`.

## Reporting

Report a suspected vulnerability privately to the repository owner, not in a public issue.
