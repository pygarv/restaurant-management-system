# Frontend

pnpm workspace with two apps and two shared packages.

- `apps/guest`: what a guest sees after scanning the table QR.
- `apps/ops`: the operations app for waiters, cashier, kitchen, manager and owner.
- `packages/ui`: design tokens, base styles and shared components.
- `packages/data`: mock data used by the prototype until the API exists.

```
pnpm install
pnpm dev:guest   # http://localhost:5173
pnpm dev:ops     # http://localhost:5174
pnpm build
```
