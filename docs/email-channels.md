# Email channels: Google Groups that agents read

People write to a group address, such as **events@** or **accounts@**. The hub reads that email
and gives it to the agent that reads that channel first. For example, the **Event Producer** reads
events@ and **AP/AR** reads accounts@. Each email becomes a task on the board, and every change
an agent proposes still waits for your approval.

```
client / vendor / colleague
   └─► events@ ──┐      accounts@ ──┐       (Google Groups; colleagues are members too)
                 └──► agents@ ◄─────┘       (the hub's own mailbox, a member of every group)
                          │  checked every 2 minutes
                          ▼
              one task for the channel's agent
```

How it behaves:
- **Each email is handled once.** If an email goes to both groups, the channel ranked first
  handles it and hands the rest to the other agent.
- **A conversation stays with its agent.** A reply in the same thread goes back to the same
  agent, along with what happened earlier and the event it's linked to.
- **Colleagues' replies are kept as notes.** A reply from someone at DP inside a thread is noted
  for the agent and doesn't start a new task. A colleague *starting* a thread (for example,
  forwarding a vendor quote to events@) does start one.
- **Some email is skipped:** auto-replies, bounces, bulk mail, and anything older than the
  channel.
- **Replies are Gmail drafts, never sent by the hub.** An agent writes the reply and you approve
  it on the board. The hub then saves it as a draft in the same thread, sent from the group's
  address. Someone opens the hub's mailbox, checks the draft and presses Send.
- **You can see in Gmail what the hub picked up.** Handled email gets the labels `Hub/Done` and
  `Hub/<channel>`.

The setup takes about 30 minutes and needs a Google Workspace admin.

## 1. The hub's mailbox
In the **Admin console**, go to **Directory → Users → Add new user**: `agents@yourcompany.com`.
This uses one Workspace licence. Give it a strong password and turn on 2-step verification.

## 2. The groups
For each channel, go to **Directory → Groups → Create group** (e.g. `events@`, then
`accounts@`):
1. **Members:** the people who should see this email, **plus `agents@`**.
2. **Access settings → Who can post:** **Anyone on the web**, so that clients and vendors outside
   the company can write to it.
3. In **Google Groups** (groups.google.com), open the group, go to **Members** and set
   **agents@**'s subscription to **Each email**.

## 3. Replying from the group's address
Sign in to Gmail as **agents@**, then go to **Settings → See all settings → Accounts → Send
mail as → Add another email address**:
- Add `events@yourcompany.com`. Gmail emails a confirmation code to the group, and agents@
  receives it as a member.
- Do the same for `accounts@yourcompany.com`.

Then let people open agents@'s drafts:
1. In the **Admin console**, go to **Apps → Google Workspace → Gmail → User settings → Mail
   delegation** and turn it on.
2. In Gmail as agents@, go to **Settings → Accounts → Grant access to your account** and add each
   person who will send replies. They then see agents@ under their profile picture in Gmail.

## 4. A Google sign-in for the hub
In **Google Cloud Console** (console.cloud.google.com), you can use an existing project, such as
the invoicing app's:
1. **APIs & Services → Library**: enable the **Gmail API**.
2. **OAuth consent screen**:
   - user type **Internal**, which needs no Google review;
   - app name "DP Agent Hub";
   - add the scope `.../auth/gmail.modify`, which lets the hub read, label and save drafts. The
     hub never sends.
3. **Credentials → Create credentials → OAuth client ID**: type **Web application**. Under
   **Authorised redirect URIs**, add the hub's address followed by `/api/email/oauth/callback`,
   e.g. `https://hub.your-tailnet.ts.net/api/email/oauth/callback`. The hub's Email panel shows
   this exact address.
4. Copy the **client ID** and **client secret**.

Your browser handles the sign-in, so a private Tailscale address works. Google never needs to
reach the hub itself.

## 5. Connect the hub
1. In the hub's **Settings → Email channels**:
   - paste the client ID and secret;
   - check that **Settings → Approval notifications → Hub address for links** is the hub's real
     address (the redirect address is built from it).
2. On the **board**, open **Email channels** and press **Connect Google**. Sign in **as
   agents@** (not as yourself) and allow access.
3. Click **New channel** for each group:
   - **Events:** `events@…`, read first by the Event Producer, rank 0;
   - **Accounts:** `accounts@…`, read first by AP/AR, rank 1.
4. Send a test email to events@ from a personal address. Within about two minutes, it appears
   under **Recent email** and a task starts. Press **Check now** to skip the wait.

## Day to day
- **Pause a channel** with its pause button. Its email waits until you resume it.
- **"waiting"** in the panel means a channel hit its hourly limit or its agent is turned off. That
  email is picked up at a later check; nothing is lost.
- **"needs attention"** means Google refused the sign-in (for example, agents@'s password
  changed). Press **Reconnect**.
- **To stop completely,** use the unlink button. The hub then stops reading the mailbox. To also
  remove its access, go to agents@'s Google Account → **Security → Third-party access**.

## What the agents do with it
- **Event Producer (events@):**
  - finds the event and proposes one tracker update (using the Gmail thread as proof);
  - drafts the reply;
  - hands money matters to AP/AR and supplier searches to the Vendor Researcher.
- **AP/AR (accounts@):**
  - quote requests go to the invoicing app's review inbox, with a suggested client and a Slack
    message, the same as from the app's own Gmail watcher. A person prices and creates the
    quote there. This needs the app's `quotes/from-email` endpoint (Decision 37);
  - POs and accepted quotes become draft invoices;
  - payment questions are checked against Xero, and chasers get a draft reply;
  - vendor bills are summarised and passed to the Event Producer to log.

Everything that writes, including tracker updates, quotes, invoices and reply drafts, waits for
approval on the board.
