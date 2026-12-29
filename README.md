# TL Agent (prototype)

Ask questions about your Gmail, ERP and Teams data. Read-only prototype that runs on one computer.

## Run

1. Copy `.env.example` to `.env` and add the model keys. Gmail and ERP are set up in the app.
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

## Sign in and mail with Microsoft

With onboarding on, users can also sign in with an office Microsoft account and connect Outlook.
An administrator registers an app once in Microsoft Entra: single tenant, platform Web, redirect URI
`http://localhost:8000/api/connections/outlook/callback`, delegated permissions `openid`, `profile`,
`offline_access`, `User.Read` and `Mail.Read`. Put `MS_TENANT_ID`, `MS_CLIENT_ID` and
`MS_CLIENT_SECRET` in `.env`.

## Requests between people

One person's bot asks about another through `container.bot_requests` (or `POST /api/requests`). The
rules are in `domain/policies/access.py`: nobody reads upwards, and messages and mail stay closed
until their owner shares them. The **Requests** page holds approvals and sharing choices. The
hierarchy is a sample in `infrastructure/org/sample_directory.py` until ERP supplies it, and no bot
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
