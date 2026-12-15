# WhatsApp setup (per client)

Each client sends from their own number in their own Meta Business account. We never use a shared number.

## In Meta

1. Create or use the client's Meta Business account and add a WhatsApp Business app.
2. Add the client's phone number and verify it. A number already on the WhatsApp phone app must be moved to the Cloud API first.
3. Create a system user, give it the app, and generate a permanent access token. Note the phone number ID and the app secret.
4. Create the message templates below. Names, categories, language (English) and number of variables must match exactly. Wait for approval.
5. Webhook: callback URL `https://<domain>/api/v1/webhooks/whatsapp`, verify token the same as `RMS_WHATSAPP_VERIFY_TOKEN`. Subscribe to `messages`. This delivers delivery status and STOP replies.

## In the stack

Set in `/opt/rms/infra/compose/.env`, then `docker compose up -d`:

```
RMS_WHATSAPP_PROVIDER=cloud
RMS_WHATSAPP_TOKEN=<token>
RMS_WHATSAPP_PHONE_ID=<phone number id>
RMS_WHATSAPP_APP_SECRET=<app secret>
RMS_WHATSAPP_VERIFY_TOKEN=<any long random string>
```

With the provider left at `console`, messages are written to the API log and nothing is sent. That is right for demos.

## Templates

Variables are filled in order, `{{1}}` first.

| Name | Category | Variables, in order | Body |
|---|---|---|---|
| `otp_code` | Authentication | code, restaurant | `{{1}} is your verification code for {{2}}. It expires in 10 minutes.` |
| `reservation_confirmed` | Utility | name, guests, restaurant, when | `Hi {{1}}, your table for {{2}} at {{3}} is confirmed for {{4}}. See you soon!` |
| `reservation_reminder` | Utility | name, restaurant, time | `Hi {{1}}, a reminder of your table at {{2}} today at {{3}}. Reply here if plans change.` |
| `visit_thanks` | Utility | restaurant, name, link | `Thanks for dining at {{1}}, {{2}}! Tell us how it was: {{3}}` |
| `offer` | Marketing | name, message, code, restaurant, valid_till | `Hi {{1}}, {{2}} Show this message or use code {{3}} at {{4}}. Valid till {{5}}. Reply STOP to opt out.` |
| `birthday_offer` | Marketing | name, message, restaurant, code | `Happy birthday {{1}}! Enjoy {{2}} at {{3}} this week with code {{4}}. Reply STOP to opt out.` |
| `winback` | Marketing | name, restaurant, message, code, valid_till | `Hi {{1}}, we miss you at {{2}}. {{3}} Use code {{4}} by {{5}}. Reply STOP to opt out.` |
| `owner_alert` | Utility | restaurant, text | `Alert from {{1}}: {{2}}` |

The source of truth is `backend/app/messaging/templates.py`. If a body changes there, the approved template must change too.

## Rules the system enforces

- Marketing messages go only to guests who opted in. Utility messages (OTP, reservation, bill) do not need it.
- A guest who replies STOP is opted out at once.
- Weekly cap per guest, quiet hours, a monthly budget and a pause switch apply to campaigns (Settings keys `campaigns.*`).
- Nothing in the AI planner sends by itself. A person approves every campaign.

## Not verified live

The Cloud API adapter is tested against mocked responses only. Test with a real number before go-live: send an OTP, a reservation confirmation and one approved campaign to your own phone.
