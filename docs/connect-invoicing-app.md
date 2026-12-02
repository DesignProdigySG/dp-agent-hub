# Connect my quotations and invoicing app to DP Agent Hub

**Status (26 Nov 2026):** idea saved, nothing built yet.

## Goal

Give an agent in the hub (for example a "Quote Assistant") tools to help me with quotations and
invoices in the web app I built on Vercel.

## How it fits together

```
Quote agent (hub)  →  tool  →  API with a secret key  →  my Vercel app  →  its database
```

The hub can connect to Marketo today, but not to my app. Both sides need a little code.

## To pick this up

Open Claude Code in this project and say:

> Let's continue docs/connect-invoicing-app.md

Have these ready:

- [ ] Where the app's code is (folder on my laptop or GitHub repo name)
- [ ] The first task I want help with, such as "draft a quote from a client email"
- [ ] My pricing rules, tax and payment terms

Claude should read the app's code and propose a plan before changing anything.

## Steps

1. **Vercel app:** add API endpoints that only accept requests with a secret key. Reuse an existing
   API if there is one.
2. **Hub:** add matching tools, plus a place in **Settings** for the key.
3. **Agent:** create the Quote Assistant with my pricing rules, tax and payment terms.
4. **Test on my laptop** with dummy data.
5. **Publish:** commit and push to GitHub, then update the server:
   ```bash
   cd /opt/marketo-agent-hub
   git pull
   docker compose up -d --build
   docker compose exec backend python -m app.presets <name-of-new-agent>
   ```
6. **On the server's web page:** enter the app's key in **Settings**.

## What the agent is allowed to do

| Action | Rule |
|---|---|
| Look up clients, quotes and invoices; spot overdue ones | Runs freely |
| Create or edit a **draft** quote or invoice | Needs my approval |
| Send to a client, mark as paid, delete | **Not given to the agent** at first |

## Safety rules

- The app calculates totals and tax, not the AI.
- Never give the hub the database's master key, because that skips the app's checks.
- Secrets go in Settings or `.env`, never in chat or in git.
- The hub has one shared password. Anyone with it could see financial data and approve changes, so
  decide who gets access first.
- Whatever the agent reads is sent to the AI model, so share only the fields it needs.

## Notes for the developer (or Claude)

- Follow the pattern of `backend/app/websearch.py` (outside API with a saved key) and register the
  tools in `backend/app/agents/tools.py` with the right risk level (`read` or `write`).
- Add the agent as a preset in `backend/app/presets.py`, and add tests in `backend/tests/`.
- The approval window currently shows raw JSON, which makes a quote hard to check. A readable
  preview is worth adding as part of this.
- Using MCP instead of a plain API would also let Claude use the app directly, but the hub would
  need more work. Start with the API.
