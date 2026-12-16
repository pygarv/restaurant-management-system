# Frontend

pnpm workspace with two apps and two shared packages. Both apps talk to the live API.

- `apps/guest`: what a guest sees after scanning the table QR (`/t/<qr_token>`).
- `apps/ops`: the operations app for waiters, cashier, kitchen, manager and owner.
- `packages/ui`: design tokens, base styles and shared components.
- `packages/api`: typed API client (generated from `openapi.json`), auth stores, realtime hook.

```
pnpm install
pnpm dev:guest   # http://localhost:5173
pnpm dev:ops     # http://localhost:5174
pnpm test        # vitest
pnpm build
```

The dev servers proxy `/api` and `/ws` to `http://localhost:8000` (override with `RMS_API_PROXY`).

After an API change, refresh the types:

```
cd backend && uv run python -m app.cli dump-openapi ../frontend/packages/api/openapi.json
cd ../frontend/packages/api && pnpm generate
```

## Look and feel

Both apps use one design system in `packages/ui`: liquid glass surfaces over a soft backdrop, Inter, and a saffron accent, in light and dark. The theme follows the device until someone picks one with the sun/moon toggle; the choice is kept per device (`rms.theme` in local storage). Floating chrome (the sidebar, top bars and the guest action bar) also refracts what scrolls under it in Chromium browsers; Safari and Firefox show the same glass without refraction.
