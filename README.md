# TL Agent (prototype)

Ask questions about your mail, ERP and Teams data. A prototype that runs on one computer.
It changes nothing by itself: it can prepare ERP approvals, Teams questions and watches, which you confirm with a button.

## Run

1. Copy `.env.example` to `.env` and add `OPENAI_API_KEY` (`TYPESAFE_API_KEY` is optional). Gmail and ERP are set up in the app.
2. Backend:
   ```
   cd backend
   python -m venv .venv
   .venv\Scripts\python -m pip install -e ".[dev]"
   .venv\Scripts\python -m uvicorn assistant.interfaces.http.app:app --reload
   ```
3. Frontend, in a second terminal:
   ```
   cd frontend
   npm install
   npm run dev
   ```
4. Open http://localhost:5173.

## Sign in (off by default)

Set `ONBOARDING_ENABLED=true` in `.env` and restart the backend to turn this on. While it is off,
there is no sign-in or setup page, and the app has one user as described below.
Signed-in users and their encrypted tokens are kept in `backend/data/app.db` (SQLite).

When on, the first page asks you to **Sign in with Google**. This uses the Gmail client below and the same
redirect URI, and reads only your email address. Each user's connections are stored separately.
`GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` must be in `.env`, because signing in comes first.

A fixed `ERP_MCP_TOKEN` or `ERP_MCP_COMMAND` is not used for signed-in users, as it would give
everyone the same ERP account. The local Teams connector holds one account, so only one user of
the computer can connect Teams at a time.

Memory, saved chats, approvals and follow-ups are separate for each signed-in user too. What you
saved while sign-in was off stays with the single user, so it is not shown after you sign in; it is
back when you turn sign-in off. Follow-ups of the other mode wait until that mode is on again.

## Sign in and mail with Microsoft

With onboarding on, users can also sign in with an office Microsoft account and connect Outlook.
An administrator registers an app once in Microsoft Entra: single tenant, platform Web, redirect URI
`http://localhost:8000/api/connections/outlook/callback`, delegated permissions `openid`, `profile`,
`offline_access`, `User.Read` and `Mail.Read`. Put `MS_TENANT_ID`, `MS_CLIENT_ID` and
`MS_CLIENT_SECRET` in `.env`.

## Team chart

Open `http://localhost:5173/admin` to say who is in whose team. The chart has three levels:
managers, the Team Leads under them, and each Team Lead's members. Drag people onto each other. It saves as you go, to `backend/data/team_chart.json`, and the request rules
below read it. For now it starts with made-up people and no real ones: a manager, four TLs and three
members in each team. With sign-in on, only the
emails in `ADMIN_EMAILS` can open it; put yours there.

## Requests between people

One person's bot asks about another through `container.bot_requests` (or `POST /api/requests`). The
rules are in `domain/policies/access.py`: nobody reads upwards, and messages and mail stay closed
until their owner shares them. The **Requests** page holds approvals and sharing choices. The
hierarchy comes from the team chart above, and no bot
answers yet: pass a `Responder` to `BotRequests`.

## Connect the sources

**Gmail.** In Google Cloud Console: enable the Gmail API, set up the consent screen in Testing
status with your address as a test user, create a *Web application* OAuth client with redirect URI
`http://localhost:8000/api/connections/gmail/callback`, put the ID and secret in `.env`,
save, and click Sign in with Google (with onboarding on, click Connect Gmail and pick the account). In Testing status the sign-in expires after about 7 days.

**ERP.** Enter the MCP URL (streamable HTTP) under ERP, save, and click **Connect to ERP** to sign
in on the ERP's own page (OAuth; the app registers itself the first time). Then click **Choose
tools** and tick only the tools that read data. A local command-based server can instead be set with `ERP_MCP_COMMAND` and `ERP_MCP_ARGS`
in `.env`.

**Teams (personal accounts only).** This uses the unofficial
[msteams-personal-mcp](https://github.com/Vishnuhh/msteams-personal-mcp) (checked at commit
`b7a594b`). From the repository root:
```
git clone https://github.com/Vishnuhh/msteams-personal-mcp.git vendor/msteams-personal-mcp
cd vendor/msteams-personal-mcp
git checkout b7a594b
npm ci --omit=dev --ignore-scripts
```
The app finds it there (or set `TEAMS_MCP_PATH`). Click Connect under Teams, then enter the code on
Microsoft's page. It uses undocumented endpoints, so use a test account first. The sign-in token
is stored in `%APPDATA%\teams-personal-mcp\`.

## Memory and saved chats (optional)

1. Create a project on [supabase.com](https://supabase.com). Saved chats contain details from your
   ERP, mail and Teams, so check first that this is allowed.
2. Under **Connect**, copy the **Session pooler** address and put it in `.env` as `DATABASE_URL`,
   with your database password in place of the placeholder. Special characters in the password must
   be URL-encoded (`@` becomes `%40`).
3. Create the tables, then restart the backend:
   ```
   cd backend
   .venv\Scripts\python -m assistant.interfaces.cli.migrate
   ```

Then teach the assistant in the chat: "Pending Review doesn't count as overdue", or explain a whole
procedure step by step. It shows what it saved, with Undo and Edit. Chats are deleted 30 days after
their last message, the next time the app is used. Teaching, the Memory panel and saved chats work
only on the computer running the app. Free Supabase projects pause after about a week without use;
answers still work then, with a warning.

## Approve and reject in the ERP

Needs the database above, and `get_list`, `get_workflow_actions` and `get_doc` allowed under
Connections. After updating the app, run the `migrate` command again.

Ask, for example, "Check Ravi's tasks waiting for my review and approve the good ones". The answer
comes with a card: untick what you disagree with, then press Confirm. Only then is the ERP changed,
as you and with your ERP permissions. It cannot be undone here.

- Possible: completing or rejecting tasks in Pending Review, and approving or rejecting leave
  requests in Draft. At most 20 at a time.
- A suggestion lapses after 24 hours, or when the record is edited after it was checked.
- The Activity panel lists what is waiting and what was decided. This log is kept.
- Only on the computer running the app, never through ngrok.

## Follow-ups: work that takes days

These need `DATABASE_URL` (after an update, run the `migrate` command again). Ask, for example:

- "Ask Ravi and Meena in Teams for the status of the login page. Remind them tomorrow at 11, give up
  on Friday." You confirm the people, the text and the reminders once, on a card. It then waits,
  reminds only those who have not replied, and tells you who said what.
- "Tell me when TASK-2026-00123 moves to Pending Review", or "tell me on Friday at 5 if it still
  isn't finished". This works for tasks and leave requests.
- "Every Monday at 10, review last Saturday's utilization." It runs each week, and can prepare
  approvals, which still wait for you.

Good to know:

- Everything runs only while this computer and the app are on. It catches up at the next start; a
  weekly run missed by more than 12 hours is left out.
- Results appear under **Follow-ups** and in the chat where you asked, with a browser notification
  while the page is open. You can stop a job there at any time.
- Messages go only to one-to-one chats, at most 10 people, with 2 reminders, for 14 days. Reminders
  go out Monday to Saturday, 9:00 to 19:00. A message is never sent twice: if it is unclear whether
  one went out, you are asked to check.
- Teams is reached through an unofficial connection. Sending is riskier for the account than
  reading, so keep the numbers small.
- The first start downloads a small Temporal server (about 120 MB) to `backend/data/temporal/`. Set
  `TEMPORAL_ADDRESS` to use a server of your own.

## Check answer quality

```
cd backend
.venv\Scripts\python -m evals.run
```
Asks the real model 45 questions about a made-up company, 3 times each, and checks the answers. It
takes a few minutes and uses OpenAI credits. Answers are saved in `backend/exports/evals/`. Use
`--case NAME` and `--repeat N` for a smaller or more thorough run.

## Share with ngrok

With onboarding off the app has **no login**: anyone with the URL can ask about your data. Always add a password
(8 characters or more):
```
ngrok http 5173 --basic-auth "demo:choose-a-strong-password"
```
Connections can only be changed on your own machine, so set them up on localhost first.

## Data

Questions and retrieved content are sent to OpenAI. With `TYPESAFE_API_KEY` set, the question is
also sent to TypeSafe (Jev). Tokens are encrypted in `backend/data/`, next to their key, so protect
that folder.
