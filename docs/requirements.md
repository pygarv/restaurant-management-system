# Restaurant Management System: Requirements

Status: v0.3, 2026-12-15. All open questions answered; ready for scope approval.

This document is the scope agreement for the product. Architecture, data model and
tech choices come after it is approved and live in `docs/design/`.

## 1. Product summary

A complete restaurant operations platform sold as a standardised product, demoed to
restaurant owners, then deployed separately for each client on AWS with per-client
customisation. It is not multi-tenant SaaS: one deployment serves one restaurant
business (which may have several outlets).

It covers the standard operations stack (QR ordering, kitchen display, POS and billing,
staff, inventory, reports) plus two differentiators:

1. **Recipe-driven inventory.** Every dish has a recipe. Stock is deducted automatically
   when the dish is ordered, so inventory is maintained by ordering itself, not by
   separate manual entry.
2. **AI-run customer outreach on WhatsApp.** Phone numbers captured at billing build a
   customer base. An AI module picks audiences, writes messages and proposes campaigns
   (win-back, occasions, loyalty), and the restaurant sends them on WhatsApp with offer
   codes that are tracked back to redemption.

## 2. Decisions already taken

| Topic | Decision |
|---|---|
| Business model | Product, demoed and pitched, deployed per client with customisation. No SaaS. |
| Service modes | v1 is dine-in only, including table reservations. Takeaway, counter tokens, phone and delivery orders are phase 2. The order model stays channel agnostic so they slot in later. |
| Aggregators | Swiggy and Zomato integration out of scope for v1. Design must not block adding it later. |
| Payments | Online from the customer's phone and at the counter. The gateway is pluggable and chosen per client after the deal; the demo runs on a sandbox provider. GST invoicing from day one. |
| Outreach channel | WhatsApp only, on each client's own number and Meta Business account. We do the Meta setup during onboarding. |
| Campaign authoring | Fully AI driven: audience selection, message drafting and campaign suggestions. Human approval before anything is sent (see section 6.3). LLM is any OpenAI-compatible API, configured per deployment, so cheap or free providers can be used. |
| Loyalty | Both a points programme and a prepaid wallet. |
| Hardware | Everything built in house. Must work either as the only POS or alongside an existing POS. Network thermal printers for receipts and kitchen tickets are in v1. |
| Staff management | Full scope: accounts, roles, shifts, attendance, leave, payroll, tips, performance. |
| Inventory | In v1, recipe based, deducted from orders. |
| Hosting | AWS, one deployment per client, optimised for low running cost. |
| Offline | Not supported. Internet is required at the restaurant. |
| Initial scale | Up to 100 tables and about 1,000 orders a day per deployment. |
| Languages | English only in v1. Strings externalised so Hindi and regional languages can be added per client. |
| Guest phone number | Optional while ordering, asked for at billing. |
| Demo data | A generic North Indian menu modelled on popular Delhi restaurants, not a copy of any brand's menu. Menu is fully configurable per client. |

## 3. Users and roles

| Role | Where they work | What they do |
|---|---|---|
| Guest | Own phone via QR, no login | Browse, order, track, call staff, pay, give feedback, join loyalty |
| Waiter | Phone or tablet | See table status, take or edit orders, serve, collect payments, respond to calls |
| Cashier | Counter tablet or PC | Bills, discounts, split and merge, settle payments, day close, refunds |
| Kitchen staff | Kitchen screen | Prepare items, mark ready, mark sold out |
| Manager | Tablet or PC | Menu, tables, staff, inventory, campaigns approval, reports |
| Owner | Phone and PC | Everything the manager does plus payroll, finance reports, settings, outlets |
| Admin (us) | PC | Deployment configuration, feature flags, client customisation |

Permissions are role based and configurable per client. Every bill edit, void, discount
and refund is written to an audit log with who, when and why.

## 4. Functional requirements

### 4.1 Menu and catalogue
- Categories, items, variants (size, portion), add-ons and modifiers, veg flag, allergens, images.
- Price per variant, with a per-channel price override field ready for phase 2 channels, and optional happy-hour pricing.
- Tax (GST slab) per item. Item level availability toggle and timed availability (breakfast only).
- Combos and meals. Item tags for search and for AI segmentation (spicy, biryani, dessert).
- Menu changes reflect on guest phones within seconds without reprinting QR codes.

### 4.2 Tables, floor and QR
- Floor plan with sections (AC hall, rooftop), tables with capacity, merge and split tables.
- One permanent QR per table. Scanning opens the menu with the table already known.
- A seating session starts on first order and ends on payment. Multiple guests at a table can order into the same session.
- Table states: free, occupied, bill requested, needs cleaning, reserved.
- Reservations (v1): booking with date, time slot, guest count, name and phone; staff create them, guests can request one from the QR landing page; table assignment, reminders on WhatsApp, no-show marking, and a reservation view on the floor plan.

### 4.3 Guest ordering (QR)
- Mobile web, no install. Works on any phone browser.
- Browse, search, filter (veg, category), cart, notes per item, place order, order more into the same session.
- Live order tracker: received, preparing, ready, served.
- Call staff: waiter, water, bill. Rate limited per table.
- Pay: online from the phone, or request bill and pay at table or counter.
- Feedback after the meal: star rating, comment, then a Google review link shown to everyone (no review gating).
- Optional phone number at order time for order updates and loyalty. Mandatory capture happens at billing (section 6.1).
- Languages: English first. Design for adding Hindi and regional languages per client.
- Server computes every price and total. The phone never sends prices.

### 4.4 Other order channels
- v1: waiter takes an order on behalf of a table (walk-ins who do not scan).
- Phase 2: counter and takeaway orders with token numbers, phone orders, delivery with own staff.
- All channels create the same order object so kitchen, billing, inventory and reports are channel agnostic. v1 builds the order model with a channel field from the start.

### 4.5 Kitchen display (KDS)
- Full screen board for a TV or tablet: new, preparing, ready columns. Large text, sound on new order.
- Tickets show table or token, items, quantities, notes, elapsed time, colour warning past the prep target.
- Per station routing (tandoor, chinese, bar, dessert) so each kitchen screen shows only its items.
- Mark item or whole ticket ready. Mark item sold out from the kitchen.
- Optional kitchen ticket printer per station for clients who want paper.

### 4.6 POS and billing
- Table view with live status, open orders and running totals.
- Add, remove, transfer items between tables, cancel with reason (audited).
- Bill: GST compliant invoice with restaurant GSTIN, HSN or SAC, CGST and SGST split, invoice numbering per outlet and financial year, service charge if configured.
- Split bill by items or equal shares, merge tables, partial payments.
- Discounts: percentage, flat, item level, coupon and offer codes, loyalty points, wallet balance. Manager approval threshold configurable.
- Payment modes: UPI and card via the configured online gateway, cash, card on a client's own machine (recorded manually), wallet, points, mixed.
- Gateway abstraction: one payment provider interface (create payment, verify callback, refund) with a sandbox implementation for demos and real providers (Razorpay, Cashfree, PhonePe, others) added per client. Switching providers is configuration, not code change.
- Refunds and voids with reason and approval.
- Day close: cash reconciliation, summary, lock the day.
- Receipt printing (ESC/POS thermal printers over network) and WhatsApp or SMS e-bill.
- Coexistence mode: QR ordering and KDS can run while billing stays on the client's existing POS. In that mode our system exports orders (CSV, API, or printed slip) and does not issue invoices. Decided per client via feature flags.

### 4.7 Staff management
- Accounts with roles and outlet assignment. Login by PIN on shared devices, password or OTP on personal devices.
- Shift roster: weekly schedule, shift swap requests, manager approval.
- Attendance: clock in and out from a restaurant device (PIN or QR) with timestamp. Late and overtime computed.
- Leave: types, balances, requests, approvals.
- Payroll: monthly salary, hourly or daily wage, overtime, deductions, advances, tips distribution. Payslip PDF. Export for the accountant. Statutory calculations (PF, ESI, TDS) are out of scope for v1; we export the base figures.
- Tips: captured at payment, pooled or per waiter, included in payroll.
- Performance: orders served, sales per waiter, average table time, feedback ratings tied to the waiter, kitchen prep times per station.

### 4.8 Inventory (recipe driven)
- Ingredients with unit, cost, supplier, reorder level, storage location.
- Recipe per dish and variant: ingredient quantities. Sub-recipes (gravy base used in many dishes).
- Automatic deduction when an order item is confirmed (configurable: on order placed, or on kitchen marks preparing). Cancelled items reverse the deduction.
- Stock in: purchase entries, supplier invoices, goods received.
- Wastage and manual adjustment with reason. Periodic physical count with variance report.
- Low stock alerts to the manager. Auto mark dish sold out when a required ingredient runs out (configurable).
- Food cost per dish from recipe and current ingredient cost. Gross margin reporting.
- Note: recipe based inventory exists in enterprise POS products. Our differentiator is that it is default, simple and tied directly to QR ordering, not a paid add-on with manual mapping.

### 4.9 Reports and dashboards
- Owner home: live orders, today's sales, occupancy, average prep time, alerts.
- Sales by day, hour, item, category, payment mode, waiter, outlet.
- Inventory: consumption, wastage, stock value, variance.
- Staff: attendance, overtime, sales per staff.
- Customers: new vs returning, visit frequency, lifetime value, churn risk.
- Campaigns: sent, delivered, read, redeemed, revenue attributed, cost per campaign.
- Exports to CSV and PDF. Email or WhatsApp daily summary to the owner.

### 4.10 Notifications
- Owner and manager alerts on WhatsApp: large order, low feedback rating, waiter call open too long, low stock, daily summary.
- Guest notifications on WhatsApp when a number is given: e-bill, loyalty earned, reservation confirmation and reminder.
- In-app alerts for staff (sound and badge).

## 5. Customer data and loyalty

### 5.1 Customer capture
- At billing the cashier asks for the phone number. The guest can also enter it on their own phone during QR ordering.
- Consent for WhatsApp marketing is recorded explicitly (checkbox on guest phone, or cashier confirms the guest agreed) with timestamp and source. Opt-out via WhatsApp reply (STOP) or staff is honoured immediately.
- Profile: phone, name (optional), birthday and anniversary (optional), visit history, orders, spend, favourite items, average bill, last visit, tags, outlet.
- Duplicate numbers merge into one profile. Phone numbers are stored encrypted at rest and masked in staff screens except for the manager.

### 5.2 Loyalty
- Points: earn rate per rupee (configurable), bonus on occasions, redeem at billing with a minimum, expiry rules.
- Wallet: prepaid top up at the counter or online, bonus on top up (pay 1000 get 1100), pay bills from the wallet, balance and ledger visible to the guest.
- Tiers (regular, silver, gold) based on spend or visits, used by the AI for segmentation and offers.
- Guest view: a loyalty page reachable from the QR menu after phone verification by OTP on WhatsApp.

## 6. AI outreach module

### 6.1 Goal
Bring customers back and increase spend with minimal manager effort. The manager sets goals and a budget. The AI does the rest and asks for approval.

### 6.2 Capabilities
- **Segmentation.** The AI builds audiences from profile and order data: lapsed 30 days, high spenders, weekend regulars, biryani lovers, birthday this week, new customers after first visit, low rating last visit.
- **Campaign proposals.** Weekly the AI proposes campaigns: trigger, audience, offer, message draft, expected cost, expected return based on past campaigns. Also reacts to calendar occasions (festivals, local events, weather if configured) and to business signals (slow weekday, excess stock of an ingredient).
- **Message generation.** Drafts in the restaurant's tone, in English or Hindi or Hinglish, personalised with name and favourite item. Drafts must map to WhatsApp approved templates (see 6.4).
- **Offers.** Creates unique or shared offer codes with validity, conditions and limits. Codes are redeemable at the POS and on the QR menu.
- **Automated journeys.** Always-on flows once approved: welcome after first visit, win-back after N days, birthday wish, post-visit thank you with feedback link, loyalty tier upgrade.
- **Learning.** Tracks delivery, reads, redemptions and revenue per campaign and uses it to improve future proposals. Reports in plain language.
- **Guardrails.** Frequency cap per customer (for example at most 2 marketing messages a week), quiet hours, consent check on every send, budget cap per month, no sends without approval unless the journey was approved as automatic.

### 6.3 Human in the loop
- Every new campaign and every new journey needs manager approval in the dashboard. Approved journeys then run automatically.
- The manager can edit the AI's audience and message before approving.
- An emergency stop pauses all sends.

### 6.4 WhatsApp constraints that shape the design
- Sending uses the WhatsApp Business Platform (Cloud API) under the client's own Meta Business account and phone number. Each client needs Meta Business verification. This is an onboarding step we must document and support.
- Marketing messages to customers must use pre-approved message templates with variables. The AI therefore composes within a library of approved templates and proposes new templates for approval when it wants a new format. Template approval takes hours to days.
- Free form replies are allowed only within 24 hours of the customer messaging the business. Two-way conversation (answering questions, taking bookings) is a phase 2 feature.
- Opt-in is required before marketing messages. Meta charges per marketing message delivered (in India roughly under one rupee per message; verify current pricing before quoting). The budget cap in 6.2 covers this.
- Low quality ratings or user blocks reduce the account's sending limits. Frequency caps and relevance protect this.

### 6.5 AI provider
- Any OpenAI-compatible chat API, configured per deployment (base URL, model, key). This keeps the choice open for cheap or free providers per client. Prompts must work with mid-tier models: structured JSON outputs, small context, deterministic post-validation of every audience and offer the model proposes. Customer data sent to the model is minimised (no raw phone numbers; use internal IDs and aggregated attributes).

## 7. Non-functional requirements

| Area | Requirement |
|---|---|
| Devices | Guest: any modern phone browser. Staff: Android tablets and phones, Windows PC, Chrome. KDS: Android TV stick or tablet. |
| Performance | Order appears on KDS within 2 seconds of placing. Menu loads within 2 seconds on 4G. Supports 100 tables and 1,000 orders a day with headroom to 5x. |
| Availability | Target 99.5% during restaurant hours. Internet outage at the restaurant stops ordering; the system shows a clear message and recovers automatically. |
| Security | Role based access, server side price calculation, rate limiting on guest endpoints, secrets outside the codebase, TLS everywhere, audit log on money actions, phone numbers encrypted at rest. |
| Privacy | Consent stored, opt-out honoured, data deletion on request, data kept in AWS India regions. Comply with the Digital Personal Data Protection Act 2023 and Meta WhatsApp policies. |
| Cost | One client deployment should run on a small AWS footprint (target well under a few thousand rupees a month excluding WhatsApp and payment fees). Architecture phase decides the exact shape. |
| Customisation | Per-client branding, feature flags, menu, taxes and roles through configuration, not code forks. Client specific code changes live behind flags so one codebase serves all clients. |
| Multi-outlet | One deployment can hold several outlets of the same business, each with its own menu overrides, tables, staff and reports, with consolidated owner reporting. |
| Observability | Central logs, error alerts to us, uptime monitoring per client. |
| Backups | Daily database backups with 30 day retention, tested restore. |

## 8. Out of scope for v1

- Swiggy, Zomato and other aggregator integrations.
- Takeaway, counter tokens, phone orders and delivery (phase 2).
- Offline operation.
- Statutory payroll filings (PF, ESI, TDS). We export figures only.
- Two-way WhatsApp conversations and bookings over chat.
- SMS and email channels.
- Native app store apps. Staff and guest apps are web apps installable to the home screen.
- Hindi and regional language UI (per client, after v1).
- Accounting integration (Tally, Zoho Books). Exports only.
- Multi-currency. India and INR only.

## 9. Resolved questions

| Question | Answer |
|---|---|
| Payment gateway | Pluggable. Chosen per client after the deal is locked; sandbox provider for the demo. |
| WhatsApp number | Each client's own number and Meta Business account. |
| AI provider | Any OpenAI-compatible API, configurable, likely a cheap or free provider. |
| Guest phone number | Optional during ordering, asked at billing. |
| Delivery | Not in v1. Dine-in only. |
| Reservations | In v1. |
| Languages | English only in v1. |
| Printers | Network thermal printers in v1. |
| Demo client | None. Demo menu modelled on popular Delhi restaurants, fully replaceable per client. |

## 10. Next steps

1. Approve the scope.
2. Architecture and platform design in `docs/design/`: system components, data model, API, AWS deployment shape per client, cost estimate.
3. Repo setup under the delivery framework (`docs/process/`, GitHub templates, `CHANGELOG.md`).
4. Build in phases: ordering core (menu, QR, KDS, POS, billing, reservations), then staff and inventory, then CRM, loyalty and AI outreach.
