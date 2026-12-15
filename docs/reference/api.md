# API overview

Base path `/api/v1`. Interactive docs at `/docs`, schema at `/openapi.json`. The frontend types are generated from it: `frontend/packages/api/openapi.json`.

## Conventions

- Money is whole paise. Tax rates are basis points (500 = 5%).
- Times are ISO 8601 with a zone. The business day rolls over at 05:00 local time.
- Errors: `{"error": {"code": "...", "message": "..."}}` with the matching HTTP status.
- Staff calls send `Authorization: Bearer <access token>` and `X-Outlet-Id`. Guest calls send the guest token.
- Lists that can grow take `limit` and, where it makes sense, filters.

## Areas

| Area | Examples |
|---|---|
| Auth | `POST /auth/login`, `/auth/pin-login`, `/auth/refresh`, `/auth/logout` |
| Catalog | `/menu`, `/categories`, `/stations`, `/modifier-groups`, `/price-rules` |
| Floor | `/floor`, `/sections`, `/tables`, `/tables/{id}/seat`, `/sessions/{id}/move`, `/requests` |
| Orders | `/orders`, `/orders/{id}/cancel`, `/order-items/{id}/status` |
| Kitchen and printing | `/kitchen/board`, `/kitchen/tickets/{order}/advance`, `/print/jobs`, `/print/agent/jobs` |
| Billing | `/bills`, `/bills/{id}/issue`, `/payments`, `/discounts`, `/offer`, `/void`, `/billing/day-close` |
| Guest | `/guest/session`, `/guest/menu`, `/guest/orders`, `/guest/requests`, `/guest/bill`, `/guest/bill/pay`, `/guest/feedback`, `/guest/reservations` |
| Customers | `/customers`, `/customers/{id}`, wallet and points adjustments, consent |
| Reservations | `/reservations`, `/reservations/availability` |
| Inventory | `/ingredients`, `/purchases`, `/inventory/wastage`, `/inventory/counts`, recipes under `/menu/items/{id}/recipe` |
| Staff | `/staff`, `/attendance`, `/shifts`, `/leave`, `/payroll/runs` |
| Campaigns | `/segments`, `/campaigns`, `/campaigns/plan`, `/offers`, `/journeys` |
| Messaging | `/messages`, `/messages/templates`, `POST /webhooks/whatsapp` |
| Reports | `/reports/{sales,items,payments,waiters,customers,campaigns,dashboard}` (`?format=csv` on lists) |
| System | `/settings`, `/flags`, `/devices`, `/audit-log`; `/healthz` and `/readyz` at the root |

## Realtime

WebSocket at `/ws?token=<jwt>&channel=<name>&after=<event id>`. Staff channels are `outlet:<id>:<topic>` with topics kitchen, floor, requests, orders, billing, alerts and reservations. A guest listens on `session:<id>`. Events are stored, so a client that reconnects with `after` gets what it missed. The server pings every 25 seconds.

## Settings

Per-outlet values live under `/settings`: `owner_phone`, `google_review_link`, `prep_target_minutes`, `large_order_alert_paise`, `service_charge_percent`, `auto_accept_orders`, and `campaigns.*` (`paused`, `weekly_cap`, `quiet_start_hour`, `quiet_end_hour`, `monthly_budget_paise`, `cost_per_message_paise`). Feature flags under `/flags`: printing, reservations, inventory, loyalty, wallet, campaigns, auto_sold_out.
