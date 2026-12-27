# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Requirements (`docs/requirements.md`) and architecture (`docs/design/`).
- Frontend prototype: pnpm workspace with the guest app, the operations app and the shared UI package with the Console design tokens.
- Backend (FastAPI, PostgreSQL, Redis, Celery): core (identity, outlets, settings, flags, audit, realtime), catalog, floor and reservations, orders, kitchen and printing, billing with GST and day close, customers with loyalty and wallet, recipe-driven inventory, staff with attendance, leave and payroll, WhatsApp messaging, AI-assisted campaigns and journeys, reports and owner alerts.
- Demo outlet (`seed-demo`, "Tadka House") and an end-to-end test of a full evening.
- Print agent for LAN thermal printers.
- Both apps wired to the live API through a generated typed client, with realtime updates; ops screens for setup, service, people and growth; printable table QR codes.
- Docker images, production Compose stack, backup and restore scripts, Terraform module for one client on EC2.
- Runbooks, security notes, API overview and demo script.
- Liquid glass redesign with light and dark themes.
- Product name Servo and its logo (a bowl with a rising spark: food and AI) in both apps, the favicons and the docs.
- Public demo on Render's free plan (`render.yaml`, `infra/render/`): one container with both apps, the API and the worker. `seed-demo` gains `--if-empty` and `--staff-password`.
- The Render demo runs on one address: the staff app at `/` and the guest app at `/guest`, so it works on Render's own `onrender.com` URL without a custom domain.

### Fixed
- Live updates: the apps opened `/ws`, but the API serves the WebSocket at `/api/v1/ws`, so screens only changed on refresh.
- The kitchen board no longer shows tickets of billed, paid or cancelled orders.

### Not included
- A payment gateway adapter (per client, after the deal), delivery and takeaway orders, offline mode. See `docs/design/architecture.md`, section 12.
