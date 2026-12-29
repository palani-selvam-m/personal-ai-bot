# TL Agent (prototype)

Ask questions about your Gmail, ERP and Teams data. One user, no login, read-only.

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

## Connect the sources

**Gmail.** In Google Cloud Console: enable the Gmail API, set up the consent screen in Testing
status with your address as a test user, create a *Web application* OAuth client with redirect URI
`http://localhost:8000/api/connections/gmail/callback`, enter the ID and secret under Gmail in the app,
save, and click Sign in with Google. In Testing status the sign-in expires after about 7 days.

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

The app has **no login**: anyone with the URL can ask about your data. Always add a password
(8 characters or more):
```
ngrok http 5173 --basic-auth "demo:choose-a-strong-password"
```
Connections can only be changed on your own machine, so set them up on localhost first.

## Data

Questions and retrieved content are sent to OpenAI. With `TYPESAFE_API_KEY` set, the question is
also sent to TypeSafe (Jev). Tokens are encrypted in `backend/data/`, next to their key, so protect
that folder.
