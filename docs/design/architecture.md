# Servo: architecture and platform design

Status: v1.0, approved 2026-12-15 (all section 11 decisions confirmed).
Scope it implements: [requirements.md](../requirements.md) v0.3.

## 1. Shape in one paragraph

A modular monolith: one Python backend (FastAPI) exposing a REST API and a WebSocket
channel, one PostgreSQL database, Redis for realtime fan-out and queues, one background
worker for jobs (campaigns, WhatsApp sends, reports, printing), and two React web apps
(guest and operations). Everything ships as Docker images and runs per client on a single
small AWS instance with Docker Compose, with S3 for images and backups. No microservices,
no managed queues, no serverless. This is the cheapest shape that still scales to 5x the
v1 target and stays easy for a small team to operate for many clients.

## 2. Components

```
                 guests' phones            staff tablets / KDS TV / owner PC
                      |                                   |
                 guest web app (PWA)             ops web app (PWA)
                      \                                   /
                       \---------- HTTPS + WSS ----------/
                                     |
                               Caddy (TLS, static files, reverse proxy)
                                     |
                      +--------------+---------------+
                      |                              |
                 FastAPI api                     worker (jobs, schedules)
                      |                              |
            +---------+---------+          +---------+---------+
            |                   |          |                   |
        PostgreSQL            Redis   WhatsApp Cloud API   LLM API (OpenAI compatible)
                                      payment provider     thermal printers (LAN)
                                      S3 (images, backups)
```

| Component | Choice | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2 | Typed, fast to build, async fits WebSockets, matches our Python standard. |
| Database | PostgreSQL 16 | Transactions for billing and stock, JSONB for flexible config, row level security not needed since the API is the only client. |
| Realtime | FastAPI WebSockets with Redis pub/sub | KDS, staff and guest trackers subscribe to outlet or table channels. Redis lets several API processes share events. |
| Jobs | Celery with Redis broker and beat scheduler | WhatsApp sends, campaign runs, nightly reports, stock alerts, printer jobs. Well known, retries built in. |
| Guest app | React 19, TypeScript, Vite, plain CSS on design tokens, PWA | Lightweight, mobile first, no login. |
| Ops app | React 19, TypeScript, Vite, plain CSS on design tokens, PWA, role based routes | One app for waiter, cashier, KDS, manager, owner. KDS is a full screen route. |
| Design system | Hallmark "Console" theme: graphite surfaces, Host Grotesk for reading, Atkinson Hyperlegible Mono for figures, amber for people and actions, blue for instrument readings. Tokens in `frontend/packages/ui/src/styles/tokens.css`. | One look across both apps; every colour and font goes through a token so per-client branding is a token swap. |
| Edge | Caddy | Automatic TLS, serves the built frontends, proxies API and WebSockets. |
| Files | S3 (menu images, invoices PDF, payslips, DB backups) | Cheap, durable, keeps the instance stateless except for Postgres. |
| Printing | Server side ESC/POS over LAN from the worker, through a small print agent on a restaurant PC or Pi when the server is in the cloud | Cloud server cannot reach a LAN printer directly. The print agent polls a print queue over HTTPS. |
| WhatsApp | Meta Cloud API adapter, template registry, webhook receiver | Per client credentials. |
| LLM | OpenAI compatible client, base URL and model from config | Provider free. JSON mode and schema validation on every response. |
| Payments | Provider interface with sandbox, Razorpay first real adapter | Per client choice. |

## 3. Backend modules

One codebase, one process, strict module boundaries. Each module owns its tables, its
service layer and its API router. Cross-module calls go through service functions, not
through each other's tables.

| Module | Owns |
|---|---|
| `core` | config, feature flags, auth, outlets, audit log, realtime bus, printing queue |
| `catalog` | categories, items, variants, modifiers, combos, availability, pricing |
| `floor` | sections, tables, QR tokens, seating sessions, reservations |
| `orders` | orders, order items, status lifecycle, guest requests (call waiter) |
| `kitchen` | stations, routing, ticket views, prep timing |
| `billing` | bills, taxes, discounts, invoices, splits, day close, refunds |
| `payments` | provider interface, adapters, payment records, webhooks |
| `staff` | users, roles, PIN login, shifts, attendance, leave, payroll, tips |
| `inventory` | ingredients, recipes, stock ledger, purchases, wastage, counts, alerts |
| `customers` | profiles, consent, merge, loyalty points, wallet ledger, tiers |
| `campaigns` | segments, templates, campaigns, journeys, offer codes, attribution, AI planner |
| `messaging` | WhatsApp adapter, send queue, delivery status, opt-out handling |
| `reports` | queries and exports; reads other modules through read-only views |

Order lifecycle (the backbone): `placed -> accepted -> preparing -> ready -> served -> billed -> paid`,
plus `cancelled` from any state before `billed`. Every transition emits an event on the
realtime bus and into an `order_events` table. Inventory deduction, KDS updates, guest
tracker updates and loyalty accrual all hang off those events.

## 4. Data model, key tables

Every row carries `outlet_id`. Money is stored in paise as integers. All timestamps UTC.

- `outlets`, `feature_flags`, `settings`, `audit_log`
- `users`, `roles`, `role_permissions`, `user_outlets`, `shifts`, `attendance`, `leave_requests`, `payroll_runs`, `payslips`, `tips`
- `categories`, `menu_items`, `item_variants`, `modifier_groups`, `modifiers`, `combos`, `item_availability`
- `sections`, `tables`, `seating_sessions`, `reservations`
- `orders`, `order_items`, `order_item_modifiers`, `order_events`, `guest_requests`
- `kitchen_stations`, `station_routes`
- `bills`, `bill_items`, `bill_taxes`, `discounts`, `invoices` (immutable, numbered per outlet and financial year), `day_closes`
- `payments`, `payment_attempts`, `refunds`
- `ingredients`, `recipes`, `recipe_lines`, `stock_ledger` (append only), `purchases`, `purchase_lines`, `stock_counts`
- `customers`, `customer_consents`, `customer_tags`, `loyalty_accounts`, `points_ledger`, `wallet_ledger`, `tiers`
- `segments`, `message_templates`, `campaigns`, `campaign_recipients`, `journeys`, `journey_runs`, `offer_codes`, `offer_redemptions`
- `outbound_messages`, `inbound_messages`, `print_jobs`

Ledgers (stock, points, wallet) are append only. Balances are computed or cached, never
edited in place. Invoices are immutable once issued; corrections are credit notes.

## 5. Guest and staff sessions

- **Guest.** Scanning `/t/{qr_token}` creates a signed session cookie bound to the table
  and the open seating session. Guests only see their own session's orders. Rate limits
  per table and per IP. Optional phone number with WhatsApp OTP unlocks loyalty.
- **Staff.** Email or phone plus password for personal devices; 4 to 6 digit PIN quick
  switch on shared devices (KDS, counter) with a device registration step. Short lived
  JWT access tokens, refresh tokens in HTTP-only cookies, permissions embedded per role.

## 6. Realtime

Channels: `outlet:{id}:kitchen:{station}`, `outlet:{id}:floor`, `table:{id}`,
`outlet:{id}:requests`. The API publishes to Redis after each committed transaction; the
WebSocket layer fans out to subscribed clients. Clients reconnect with the last event id
and get a replay from `order_events`, so a dropped Wi-Fi does not lose tickets.

## 7. AI outreach pipeline

1. **Nightly features job.** Computes per-customer attributes: days since last visit,
   visits in 30 and 90 days, spend, favourite category, tier, consent, last rating.
   Stored in `customer_features`. No LLM involved.
2. **Planner.** Weekly, or on demand, the planner gives the LLM a compact summary
   (segment sizes, recent campaign results, calendar, menu highlights, budget left,
   approved template library) and asks for up to N campaign proposals in a strict JSON
   schema: segment rule, template id, variables, offer definition, send window,
   expected cost. The backend validates every proposal: segment rule compiles, template
   exists and is approved, offer within policy, cost within budget. Invalid proposals
   are dropped or returned to the model once for repair.
3. **Approval.** Proposals appear in the ops app. Manager edits, approves or rejects.
4. **Execution.** Worker expands the segment at send time, applies consent, frequency
   caps and quiet hours, generates per-recipient variables and offer codes, and queues
   WhatsApp sends with rate limiting. Delivery and read receipts come back by webhook.
5. **Attribution.** Offer code redemption at billing links revenue to the campaign.
   Results feed the next planning round.

Journeys (welcome, win-back, birthday) are the same pipeline with a trigger rule
instead of a one-off audience, approved once and then automatic.

Using mid-tier OpenAI-compatible models is safe here because the model only chooses
among validated building blocks; it never computes money, never sees phone numbers,
and never sends anything itself.

## 8. Per-client deployment on AWS

Target: one client, one AWS account or one isolated VPC in ours, one instance.

| Resource | Spec | Approx monthly cost (Mumbai, INR) |
|---|---|---|
| EC2 `t4g.small` (ARM, 2 vCPU, 2 GB) running Caddy, api, worker, Postgres, Redis via Docker Compose | on demand | about 1,300 |
| EBS 30 GB gp3 | | about 250 |
| S3 images, invoices, backups (under 20 GB) | | under 100 |
| Elastic IP, data transfer | | about 100 to 300 |
| Route 53 hosted zone | | about 50 |
| **Total** | | **about 1,800 to 2,000** |

Upgrade path when a client grows: `t4g.medium`, then move Postgres to RDS. Nothing in
the code changes; only the compose file and the database URL.

Operations:
- Images built once in CI, tagged by version, pulled by every client instance. Per-client
  differences live in environment variables, the `settings` and `feature_flags` tables,
  branding assets in S3, and a per-client `client.yaml` kept in the infra repo.
- Nightly `pg_dump` to S3 with 30 day lifecycle. Restore tested in CI monthly.
- Uptime checks and error reporting (Sentry self-hosted or free tier) across all clients
  on one dashboard we own.
- Terraform (or a short CDK) module `client-deploy` that creates the instance, security
  group, S3 bucket, DNS record and bootstraps compose. Spinning up a new client should
  take under an hour.

Cost outside AWS: WhatsApp marketing messages (per message, charged by Meta to the
client's account), payment gateway fees (charged to the client), LLM API (small).

## 9. Repository layout

Single repository, delivery framework applied.

```
restaurant/
  backend/            FastAPI app, modules under app/<module>/, tests/
  frontend/
    apps/guest/       guest PWA
    apps/ops/         staff, KDS, manager, owner PWA
    packages/ui/      shared components, tokens.css, base.css, app.css
    packages/data/    mock data until the API exists
    packages/api/     generated TypeScript client from the OpenAPI schema
  print-agent/        small Python service for LAN printers
  infra/              compose files, Terraform module, client configs (secrets excluded)
  docs/               requirements, design, process, runbooks
  CHANGELOG.md
```

Tooling: `uv` for Python, `ruff` and `mypy --strict`, `pytest` with a Postgres test
container; `pnpm` workspaces, `eslint`, `vitest`, Playwright for the ordering flow.
GitHub Actions: lint, type check, tests, image build on `release` tags.

## 10. Build phases

| Phase | Delivers | Demo moment |
|---|---|---|
| 1. Ordering core | catalog, floor and QR, guest ordering, KDS, waiter screen, billing with GST, sandbox payment, printing, reservations | Scan, order, see it in the kitchen, pay, print the bill |
| 2. Operations | staff module (roster, attendance, leave, payroll, tips), inventory with recipes, reports | Order a dish, watch the stock move, close the day, run payroll |
| 3. Growth | customers, consent, loyalty points and wallet, WhatsApp messaging, AI campaigns and journeys, attribution | Pay the bill, get a WhatsApp, come back with an offer code |
| 4. Client readiness | Terraform client deploy, branding, feature flags, onboarding runbook (Meta, gateway, printers), real payment adapter | Spin up a new client in an hour |

Each phase ends with a tagged release and a demo script in `docs/reference/`.

## 11. Decisions to confirm

1. FastAPI modular monolith instead of Django. Django brings an admin and batteries but
   fights async WebSockets and typed services. Recommendation: FastAPI.
2. Single EC2 instance with Docker Compose per client instead of ECS or managed services.
   Cheapest by far, simple to operate, upgrade path exists. Recommendation: yes.
3. Celery for background jobs. Alternatives are lighter but less known. Recommendation: Celery.
4. One ops app for all staff roles instead of separate waiter, KDS and admin apps.
   Fewer builds, shared components, role routing. Recommendation: one app.
5. Print agent on a restaurant device for LAN printers. Unavoidable with a cloud server
   unless the client buys cloud-capable printers. Recommendation: build the agent.
6. Monorepo with backend, frontend, print agent and infra together. Recommendation: yes.

## 12. As built

Where the build differs from the plan above. The plan stays as the intent; this section is the record.

- **Modules.** Identity (users, roles, devices, outlets, settings, flags, audit, realtime, printing queue) lives in `core`; stations live in `catalog`; payment providers live in `billing/providers.py` rather than a separate `payments` module; the print queue is its own `printing` module; the guest API is its own `guest` module that calls the other services.
- **Realtime.** A WebSocket at `/ws` (not under `/api/v1`) with stored events and replay by id. Redis carries events between processes.
- **Hooks.** Modules react to each other through an in-process hook registry (`core.hooks`), inside the caller's transaction, so inventory, loyalty, alerts and printing never need a call back into the module that fired the event.
- **Frontend.** One typed client package (`@rms/api`) generated from the OpenAPI schema; TanStack Query for data; the guest and ops apps are separate Vite builds served by Caddy on two hostnames.
- **Deployment.** The Compose stack is `api`, `worker`, `beat`, `web` (Caddy plus both builds), `postgres` and `redis`. Terraform creates the instance, address, bucket and DNS. Migrations run when the API starts.
- **Print agent.** A separate Python package in `print-agent/` that polls over HTTPS and prints to TCP, USB or file targets.

### Not built, on purpose

- A payment gateway adapter (added per client after the deal).
- Takeaway, counter, phone and delivery orders (phase 2; orders keep a `channel` field).
- Offline mode.

### Limits to know

- PDF export exists for invoices and payslips only. Reports export CSV.
- The setting `waiter_call_alert_minutes` exists but no alert uses it yet.
- Modifier options do not deduct stock; only the dish recipe does.
- After a bill is issued, a single line cannot be credited; void the whole bill instead.
- A guest can redeem points only on an open bill.
- Staff ordering on the ops app does not offer choices and add-ons; guests do.
- The audit log has an API but no screen.
- WhatsApp Cloud and payment gateway code is tested against mocks, not live accounts.
