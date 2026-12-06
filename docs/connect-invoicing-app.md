# Connect the quotation and invoicing app to DP Agent Hub

**Status (4 Dec 2026):** built for client invoices (AR). The app side is on the `agent-api`
branch of `DesignProdigySG/dp-quotation-invoicing`, waiting for its pull request to be merged.
Vendor bills (AP) aren't covered yet.

## How it fits together

```
AP/AR agent (hub)  →  invoicing_* tools  →  /api/agent/* with a secret key  →  the app  →  Supabase / Xero
```

The app exposes a few **fixed flows**, and the hub can only call those:

| Flow | Hub tool | Approval |
|---|---|---|
| Find clients, list and read quotes and invoices (with totals the app works out) | `invoicing_find_client`, `invoicing_list_quotes`, `invoicing_get_quote`, `invoicing_list_invoices`, `invoicing_get_invoice` | No |
| Copy an invoice's status and number from Xero | `invoicing_refresh_from_xero` | No |
| Turn a quote into a **draft** invoice (refused if already invoiced) | `invoicing_invoice_from_quote` | Yes |
| Push a draft invoice to Xero as a **draft** (refused if already there) | `invoicing_push_to_xero` | Yes |

The agent can't mark anything paid, send anything, delete anything, edit amounts or invoice part
of a quote. If a task needs one of those, it stops and says so.

## Set it up

1. **Merge the app's pull request** (branch `agent-api`). Check its Vercel preview first.
2. **In Vercel** (project `dp-quotation-invoicing-app` → Settings → Environment Variables),
   add:
   - `AGENT_API_KEY`: a long random value. Make one with `openssl rand -hex 32`.
   - `AGENT_OWNER_ID`: your own user id in the app's Supabase (Authentication → Users). Invoices
     the agent creates belong to this user.
   Then redeploy.
3. **In the hub's Settings → Invoicing app**, enter the app's address
   (`https://dp-quotation-invoicing.vercel.app`) and the same key.
4. **Install the agent:** `python -m app.presets ap_ar` (on the server:
   `docker compose exec backend python -m app.presets ap_ar`).
5. **Try it:** Board → New task → AP/AR → "Invoice this quote" on a test quote. Approve, and
   check the draft invoice in the app.

## Safety rules

- The app calculates totals, GST and due dates, never the AI.
- The hub never gets the database's master key. The app checks the agent key, then runs its own
  flows.
- Secrets go in Settings or Vercel's environment variables, never in chat or in git.
- The hub has one shared password. Anyone with it could see invoice data and approve these two
  writes, so decide who gets access.
- Only the fields the agent needs are returned (no contact details, tokens or file paths), and
  they're sent to the AI model.

## Not built yet

- **Vendor bills and payments (AP).** The app has no vendor side. The AP/AR agent summarises a
  vendor invoice, checks it against what it's told, and hands it back to the Event Producer to
  log as an open item for a person. Options: add vendor bills to the app (perhaps alongside the
  "Pools & Draws" idea), or read bills from Xero.
- **Part invoices** (deposits, milestones): today a quote becomes one invoice for its full total.
- **Overdue invoices in the Daily Reviewer's digest.**
