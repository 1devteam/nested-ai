# Nested A1 private Cloudflare frontend
This is a deployment transport, not a second application or an intelligence mechanism.
The Worker serves the existing Vite build and forwards only the same-origin
`/api`, `/api/*`, and `/health` paths to the fixed API origin
`https://api.nested-ai.net`. Native bearer authorization, application cookies,
request bodies, idempotency keys and error status are retained. Cloudflare
Access cookies and incoming service credentials are not forwarded, and an API
Access cookie never overwrites the frontend Access session. Redirects are
manual and must stay on the fixed origin. API responses are not cached.

## Cloudflare configuration (operator only)
- Worker: `nested-ai-frontend`. Root directory: `frontend`.
- Frontend Access application: `app.nested-ai.net`, restricted to the approved
  operator. Attach this Access policy to the Worker itself as well; disable
  workers.dev and preview URLs. No public bypass policy.
- Set Worker runtime variables `ACCESS_ISSUER` to the exact HTTPS team-domain
  issuer and `ACCESS_AUDIENCE` to the frontend Access application audience.
  These are dashboard runtime variables, retained by `keep_vars`; absent or
  invalid configuration fails closed. The Worker verifies RS256 application
  JWTs using the configured issuer's signing keys before any asset/API access.
- API Access application: `api.nested-ai.net`, Service Auth policy matching
  only the actual Worker service token. Set the Worker secrets
  `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` directly in Cloudflare.
  Never put either in the repository, frontend build variables, or chat.
- Configure remotely managed tunnel `nested-ai-origin` ingress to
  `http://127.0.0.1:18000`, require Access JWT validation with the API app's
  audience and team's domain; catch-all 404. No direct PostgreSQL/NATS access.
  Retrieve its connector token from the Cloudflare dashboard and run on the
  actual host. Only the new app and api hostnames are needed; no apex/www cutover.

## Git builds
Connect the existing Worker to `1devteam/nested-ai`, production branch main,
root `frontend`. The repository must be authorized to Cloudflare first.
Build command: `npm ci && node --test edge/index.test.mjs && npm run build`.
Deploy command: `npx wrangler@4.177.0 deploy`.
Disable nonproduction branch deploys initially. The frontend deploy cannot
upgrade the backend or database. Preserve the existing secrets and runtime
variables and review every deployment's configuration.

## Operational verification
Run `node --test frontend/edge/index.test.mjs` and the existing frontend
production build. In the current A1 checkout, verify native health on
`http://127.0.0.1:18000/health`. Run a separate cloudflared connector for this
tunnel (do not overwrite an Ajenda service). Then verify an unauthenticated app
request redirects to Access, an unauthenticated API request denies, and
workers.dev is disabled. Sign into Access and Nested with the actual operator;
verify health, read an existing mission, refresh and logout through the same
browser origin. Verify the original old token fails. Do not claim end-to-end
availability until these real-host checks pass.
