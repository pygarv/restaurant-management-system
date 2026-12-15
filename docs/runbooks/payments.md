# Payments

Payments go through a provider interface (`backend/app/billing/providers.py`). Two providers ship:

- `sandbox`: no real money. The guest app completes the payment at once. Use for demos and testing.
- `manual`: the cashier records cash, card machine or UPI received. Use when the client has no gateway.

Set the guest-facing one with `RMS_PAYMENT_PROVIDER`. Staff can always record cash, card and UPI on the bill whatever the provider is.

## Adding the client's gateway

A gateway such as Razorpay is added per client after the deal. No gateway adapter is included.

1. Add a class with `name`, `create_checkout`, `parse_webhook` (verify the signature) and `refund`, and call `register(...)`.
2. Webhook URL to give the gateway: `https://<domain>/api/v1/payments/webhook/<provider name>`.
3. Set `RMS_PAYMENT_PROVIDER=<provider name>` and any keys the class reads.
4. Test a full payment, a refund and a webhook that arrives twice (it must not double-count).

A payment that succeeds at the gateway but has no matching bill raises an orphan-payment alert to the owner.

## Day close

The cashier closes the day at the bottom of the Billing screen: count the drawer, enter it, close. It locks the business day's totals; reports and the owner's close summary come from it. The business day rolls over at 05:00 local time.
