# CRT-TBS Research Dashboard

A static, read-only Vite dashboard. It calls the public FastAPI GET endpoints
on the Koyeb service and never stores API secrets or submits trading actions.

## Local development

```bash
cd dashboard
npm install
npm run dev
```

Set `VITE_API_BASE_URL` to override the default Koyeb API base URL.

## Vercel

The repository-root `vercel.json` builds this directory and publishes
`dashboard/dist`. Vercel preview deployments can render the UI while the
backend endpoints are still under review; unavailable endpoints are displayed
as unavailable rather than replaced with invented values.

The backend must allow browser GET requests from the dashboard origin. The
FastAPI app currently exposes read-only GET CORS access without credentials.
