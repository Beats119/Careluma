# Clinic Voice Receptionist — dashboard + landing page

Next.js 15 (App Router, TypeScript strict) + Tailwind CSS v4 +
shadcn-style components + Recharts. This is the product dashboard
and landing page for the FastAPI backend in the repo root.

## Run it

```bash
npm install
cp .env.example .env.local   # BACKEND_URL, default http://127.0.0.1:8000
npm run dev                  # http://localhost:3000
```

The FastAPI backend must be running first (see the repo-root
README). The browser never talks to FastAPI directly: login sets
httpOnly session cookies via the route handlers under
`src/app/api/auth/*`, and dashboard calls go through the
same-origin proxy `src/app/api/backend/[...path]`.

Production:

```bash
npm run build
npm run start
```

## Checks

```bash
npm test   # Vitest + Testing Library (24 tests)
npm run lint
```

## Pages

- `/` — public landing: hero, features, how-it-works, pricing
  (₹5,000/month + ₹15,000 one-time setup), FAQ, footer.
- `/login` — sign-in (accounts are created by the clinic operator;
  there is no public sign-up).
- `/dashboard` — overview (stats, bookings chart, call outcomes,
  subscription card), appointments (book / reschedule / cancel),
  call logs, per-clinic settings, audit log and users (owner only).

Design tokens live in `src/app/globals.css` (indigo primary,
emerald success, warm stone neutrals, class-based dark mode via
the header toggle). Decisions are logged in
`../docs/decisions.md` (DV-27…DV-35).
