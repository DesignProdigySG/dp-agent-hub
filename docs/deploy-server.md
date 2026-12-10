# Putting the Agent Hub on a server

This gets the hub running all the time on a small rented server, so your team can reach it from a
web address. It takes about an hour. You don't need to be a server expert, but you will type
commands into a terminal.

**Read this first.** Today the hub has *one shared admin password* and no per-person accounts.
Anyone who can reach it and knows the password can approve changes to Marketo. So the hub must
**never be open to the whole internet**. Step 6 puts a login in front of it. Don't skip it.

---

## What you need

- A credit card for the server (a small monthly cost; check the provider's current price)
- Your Anthropic API key and (for the finder agents) a Brave Search API key
- About an hour

Optional but recommended: a **domain name** you control (about US$10 a year). It lets you use
Cloudflare Access (step 6, option A), which gives the team a login screen.

---

## 1. Rent a server

Any of these work: **DigitalOcean**, **Hetzner**, **AWS Lightsail**.

Choose:
- **Ubuntu 24.04** (or 22.04)
- **2 vCPU and 4 GB of memory** (2 GB can work but is tight; the hub runs a database, a Python
  backend and a Node frontend)
- A region near your team (Singapore, if offered)
- **SSH key login** if the provider offers it (more secure than a password)

You'll get an IP address. Connect to it from your computer's terminal:

```bash
ssh root@YOUR_SERVER_IP
```

## 2. Basic safety

On the server:

```bash
apt update && apt upgrade -y
apt install -y ufw
ufw allow OpenSSH
ufw --force enable
```

This turns on a firewall that only allows SSH in. The hub's own ports are bound to the server
itself (not the internet), so nothing else is reachable until you add the tunnel in step 6.

## 3. Install Docker

```bash
curl -fsSL https://get.docker.com | sh
docker --version
docker compose version
```

Docker is set to start on boot, and the hub's containers restart themselves (the compose file has
`restart: unless-stopped`).

## 4. Get the code

```bash
cd /opt
git clone YOUR_REPOSITORY_URL marketo-agent-hub
cd marketo-agent-hub
```

Use the URL of wherever this repository is hosted (GitHub, GitLab, ...). If the repository is
private, use a deploy key or a personal access token, as your provider describes.

## 5. Settings file

Make a `.env` file next to `docker-compose.yml`:

```bash
cp .env.example .env
```

Generate a database password and an encryption key:

```bash
openssl rand -hex 24                                  # use as POSTGRES_PASSWORD
openssl rand -base64 32 | tr '+/' '-_'                # use as HUB_SECRET_KEY
```

Edit `.env` (`nano .env`) and set **only these** (leave `DATABASE_URL` alone; Docker sets it):

```
POSTGRES_PASSWORD=<the first value>
HUB_SECRET_KEY=<the second value>
ADMIN_PASSWORD=<a long password you choose>
COOKIE_SECURE=true
VITE_ALLOWED_HOSTS=hub.yourcompany.com
```

- **Save `HUB_SECRET_KEY` somewhere safe** (a password manager). If you lose it, the API keys
  saved in the hub can't be read again.
- `VITE_ALLOWED_HOSTS` is the web address your team will use (set up in step 6). Without it the
  page shows "Blocked request".
- Don't put your Anthropic, Brave or Marketo keys here. Enter them in the hub's **Settings** page
  after signing in. They're stored encrypted.

Start everything:

```bash
docker compose up -d --build
docker compose ps
```

The first build takes several minutes. All three services (`postgres`, `backend`, `frontend`)
should show as running. If something fails, `docker compose logs backend` shows why.

At this point the hub works **on the server only** (`127.0.0.1`). Next, make it reachable safely.

## 6. Let your team in, safely

Pick one.

### Option A: Cloudflare Tunnel + Access (best for a team; needs a domain)

Cloudflare's free tier is meant for small teams (check their current limits). It gives you HTTPS
and a login screen, and you open no ports on the server.

1. Create a free Cloudflare account and add your domain to it.
2. Open **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel** → **Cloudflared**.
3. Cloudflare shows an install command with a token. Run it on the server.
4. Add a **public hostname**: `hub.yourcompany.com` → service type **HTTP**, URL
   `localhost:5180`.
5. Protect it: **Zero Trust** → **Access** → **Applications** → **Add** → **Self-hosted**.
   Use the same hostname. Add a policy that **allows only emails ending in `@yourcompany.com`**.
   The default "one-time PIN" login emails a code, so you don't need to set up Google sign-in.
6. Make sure the hostname matches `VITE_ALLOWED_HOSTS` in `.env`. If you change `.env`, run
   `docker compose up -d`.

Test it in a private browser window: you should get the Cloudflare login first, then the hub's
own sign-in.

### Option B: Tailscale (simple; no domain; everyone installs an app)

Tailscale makes a private network between your team's devices and the server.

1. Make a Tailscale account, then on the server:
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   tailscale up
   tailscale serve --bg 5180
   ```
2. In the Tailscale admin page, enable **HTTPS certificates** (DNS settings).
3. The server gets an address like `hub.your-tailnet.ts.net`. Put that in `VITE_ALLOWED_HOSTS`,
   then `docker compose up -d`.
4. Each colleague installs Tailscale and you invite them to your tailnet. Check Tailscale's
   current free-plan user limit before you count on it for a whole team.

## 7. First sign-in

Open your hub address. Sign in with the `ADMIN_PASSWORD` you set. Then, in **Settings**:

1. **LLM router**: paste your Anthropic key and press **Test**.
2. **Web search**: paste your Brave key. Optionally add a **page reader key** (jina.ai/reader)
   too. The research agents then also read pages built with JavaScript, and the address of each
   such page is sent to Jina. Without the key, those pages are skipped and the agents use the
   search excerpts.
3. **Marketo**: leave on `demo` until you're ready to connect a **sandbox**.

Install the sample agents on the server:

```bash
cd /opt/marketo-agent-hub
for p in data_doctor data_health_scan designer lead_finder icp_finder \
         reader_researcher proof_librarian moment_scout moment_writer \
         event_producer vendor_researcher daily_reviewer ap_ar \
         terrain_researcher positioning_strategist; do
  docker compose exec backend python -m app.presets $p
done
```

If you already use the hub on a laptop, skip the sample agents and move everything across
instead (next section).

### Moving a laptop hub to the server (optional)

This copies the laptop's whole hub into the server's empty database. That includes agents,
skills, the client library, tasks and their results, events, vendors, settings (API keys
included), the admin password and history. It is a one-off move: afterwards, use only the
server. If you'd rather start fresh, skip this.

What doesn't come across:
- Agents' learned memories, if any.
- Runs waiting for approval. Approve or reject them on the laptop first.
- Proof files uploaded on the laptop. Copy the laptop's `backend/data/proof` folder into the
  server's `/data/proof` if there are any.

1. **On the laptop:**
   - Make sure the server will run the same code: commit and push, then on the server
     `git pull` and `docker compose build backend`.
   - Stop the hub so nothing changes mid-copy.
   - Send the database to the server:

     ```bash
     scp backend/data/hub.db you@your-server:/tmp/laptop-hub.db
     ```

2. **The encryption key.** Saved API keys are encrypted with the laptop's key, so the server
   must use the same one. In the server's `/opt/marketo-agent-hub/.env`, set
   `HUB_SECRET_KEY=` to the contents of the laptop's `backend/data/secret.key` (one line, 44
   characters). Copy it yourself, for example over `scp`. Don't paste it into chat or email.
3. **Copy, on the server** (the hub must not be running):

   ```bash
   cd /opt/marketo-agent-hub
   docker compose stop backend
   docker compose up -d postgres
   docker compose run --rm -v /tmp/laptop-hub.db:/import/hub.db:ro backend \
     python -m app.migrate_sqlite /import/hub.db
   ```

   It sets up the tables, copies everything in one go (if anything fails, nothing is
   written), checks the row counts, and checks that the saved API keys open with this
   server's `HUB_SECRET_KEY`. It refuses to run if the server's database already holds data.
   If that data is only from trying the empty hub, add `--wipe` to empty it first.
4. **Start and check:**
   - Run `docker compose up -d`, then sign in with the laptop's admin password (it comes
     across too).
   - Check that Settings shows your keys as set, and that your agents, events and client
     library are there.
   - Delete the copy: `rm /tmp/laptop-hub.db`.

### Email channels (optional)

To have agents read email sent to Google Groups such as events@ and accounts@, follow
[email-channels.md](email-channels.md) once the hub is reachable at its address.

## 8. Backups

The database holds your agents, tasks and history. Back it up daily:

```bash
mkdir -p /opt/backups
crontab -e
```

Add this line (runs at 3am every day, keeps the files in `/opt/backups`):

```
0 3 * * * cd /opt/marketo-agent-hub && docker compose exec -T postgres pg_dump -U hub hub | gzip > /opt/backups/hub-$(date +\%F).sql.gz
```

Proof uploaded on the Events page (screenshots, signed PDFs, receipt photos) is stored as files
in the backend's `/data/proof` folder, not in the database. Back that up too, with a second
line in the same crontab (4am):

```
0 4 * * * cd /opt/marketo-agent-hub && docker compose exec -T backend tar czf - -C /data proof > /opt/backups/proof-$(date +\%F).tar.gz
```

Copy those files off the server now and then (to Google Drive or another machine). A backup on
the same server doesn't help if the server is lost. Also keep a copy of `.env`, especially
`HUB_SECRET_KEY`.

## 9. Updating the hub later

```bash
cd /opt/marketo-agent-hub
git pull
docker compose up -d --build
```

Database changes apply automatically on start-up.

When an update improves a sample agent's instructions, installing the preset again leaves the
agent as it is. To bring it up to date, use `--update`. This replaces the instructions and
title, and adds new tools while keeping any you added. The previous instructions are saved in
the audit log:

```bash
docker compose exec backend python -m app.presets ap_ar --update
```

## 10. Letting other apps start agents (triggers, optional)

A **trigger** lets another app start an agent by calling the hub, for example your invoicing app
when a deposit is late. Each call becomes an ordinary task, so approvals still apply.

**Make one:** on the board, open **Triggers** → **New trigger**. Pick the agent and say what it
should do with the data it's sent. The hub then shows the trigger's address and **secret once**.
Put the secret in the other app's settings, never in code or chat. Use the flask button to send a
test from the hub.

**Let apps on the internet reach it.** With Tailscale (option B) the hub is private, so an app on
Vercel can't call it. Tailscale **Funnel** can make *only the trigger addresses* public, while
the rest of the hub stays private:

1. In the Tailscale admin page, allow Funnel for the server. Follow Tailscale's current Funnel
   guide.
2. On the server:
   ```bash
   tailscale funnel --bg --https=443 --set-path=/api/hooks http://127.0.0.1:8000/api/hooks
   tailscale funnel status
   ```
3. **Check it** from a phone with Tailscale switched **off** (or any computer outside your
   tailnet):
   - Run `curl -i -X POST https://YOUR-HUB.ts.net/api/hooks/trg_test -H "X-Hub-Secret: x"`.
     It should answer **401** "Unknown trigger or wrong secret". That means it works.
     If it answers **404 Not Found**, the path is doubled: turn it off (below) and run the
     command again ending in `http://127.0.0.1:8000` instead.
   - Open `https://YOUR-HUB.ts.net/` in the browser. It should **not** load. If the hub's sign-in
     page appears, the whole hub is public: turn Funnel off straight away and ask for help.
4. To turn it off:
   ```bash
   tailscale funnel --https=443 --set-path=/api/hooks off
   ```

Each trigger refuses wrong secrets (and slows down repeated guesses), has a calls-per-hour limit,
and can be paused. If a secret leaks, press the key button to make a new one; the old one stops
working at once.

---

## If something goes wrong

| Problem | What to check |
|---|---|
| Page says "Blocked request" | `VITE_ALLOWED_HOSTS` doesn't match the address you typed. Fix `.env`, run `docker compose up -d`. |
| Can't sign in / cookie problems | You're on HTTPS but `COOKIE_SECURE` isn't `true`, or the reverse. |
| Containers won't start | `docker compose logs backend` (or `postgres`, `frontend`). |
| Server rebooted and the hub is down | `docker compose ps`. They should restart by themselves; if not, `docker compose up -d`. |
| Lost `HUB_SECRET_KEY` | Saved API keys in Settings can't be read. Enter them again after setting a new key. |
| Agents' tasks fail straight away | No Anthropic key in Settings, or it's wrong. |

## What this does not give you yet

- **Individual accounts.** Everyone shares the one admin password, and approvals aren't tied to
  a person. Cloudflare Access at least records who reached the hub.
- **Roles.** Anyone signed in can edit any agent and see Settings.

Both are planned as the next step.
