# Autobot (prototype)

Ask questions about your mail, ERP and Teams data. A prototype that runs on one computer.
It can also change things in Teams, the ERP and Gmail. When it asks first is set by each person under Connections. It also prepares ERP approvals, Teams questions and watches, which you confirm with a button.

## Run

1. Copy `.env.example` to `.env` and add `OPENAI_API_KEY` (`TYPESAFE_API_KEY` is optional). Gmail and ERP are set up in the app.
2. Backend:
   ```
   cd backend
   python -m venv .venv
   .venv\Scripts\python -m pip install -e ".[dev]"
   .venv\Scripts\python -m uvicorn assistant.interfaces.http.app:app --reload --timeout-graceful-shutdown 5
   ```
3. Frontend, in a second terminal:
   ```
   cd frontend
   npm install
   npm run dev
   ```
4. Open http://localhost:5173.

The pages are Chat, Communication (`/communication`, with Needs your action, In progress and Completed), Memory & Rules (`/memory`), Connections (`/connections`)
and, with sign-in on, Team Chart (`/team`). Pick the light or dark theme at the top. `COMPANY_NAME` in `.env` puts your company's name
on the pages. After updating the app, run the `pip install` line above and the `migrate` command below before you restart the backend.

## Sign in (off by default)

Set `ONBOARDING_ENABLED=true` in `.env` and restart the backend to turn this on. While it is off,
there is no sign-in or setup page, and the app has one user as described below. Sign-in needs
`DATABASE_URL`, because users and their connections are kept there (see "Where connections are kept").

When on, there are two steps, and only the first one after that:

1. **Sign in with the ERP**, with your own employee account, on the ERP's own page. The app reads your
   Employee record there and keeps your **employee ID**: that is your identity here. The same sign-in
   connects the ERP. Without an active employee record there is no access, and nothing is stored.
2. **Connect** mail and Teams. These can be any accounts of yours, and are not used for signing in.

  Otherwise each person first has to choose them under Connections.
- About once a day, and whenever you sign in, the app checks that you are still an active employee.
  If you are not, you cannot get in and your follow-ups stop. If your ERP sign-in has ended, you
  sign in again, and follow-ups wait until then.
- While the ERP is away nobody can sign in, but those who are signed in stay so, for up to 30 days.
- Signing out here does not sign you out of the ERP. On a shared computer do both, or the next person
  may get in as you.
- Someone who used the app before there were employee IDs gets their things back if their old sign-in
  address is the same as their ERP user.
- Only your own employee account can be connected as ERP.
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `ERP_MCP_URL` belong in `.env`. With sign-in on, they
  cannot be changed on the page, because they apply to everyone. Each person chooses which ERP tools
  their own assistant may use.
- A fixed `ERP_MCP_TOKEN` or `ERP_MCP_COMMAND` is not used for signed-in users, as it would give
  everyone the same ERP account.

What you saved while sign-in was off stays with the single user, so it is not shown after you sign
in; it is back when you turn sign-in off. Follow-ups of the other mode wait until that mode is on.

### Your knowledge is yours alone

Rules, facts, workflows, chats and follow-ups belong to your identity, and cannot be shared. Four
things keep it that way: every query asks only for your rows; the database gives out only your rows,
even if a query forgot to ask; the texts are encrypted with a key made for you; and before anything
goes to the AI, the app checks once more that it is yours.

In the Supabase page these texts are scrambled, so they can only be changed in the app. Dates, status,
approval cards and the number patterns used for searching are not encrypted. Whoever runs the server
has both the database and the key, so they could read everything.

## Mail with Microsoft

With onboarding on, users can also connect the Outlook mail of an office Microsoft account. Gmail
and Outlook can be connected at the same time; a question about mail then looks in both.
An administrator registers an app once in Microsoft Entra: single tenant, platform Web, redirect URI
`http://localhost:8000/api/connections/outlook/callback`, delegated permissions
`offline_access`, `User.Read` and `Mail.Read`. Put `MS_TENANT_ID`, `MS_CLIENT_ID` and
`MS_CLIENT_SECRET` in `.env`.

## Team chart

**Team Chart** in the menu on the left (`http://localhost:5173/team`) says who has which role and
who reports to whom: CEO, SPM, PM, Team Lead, Member. It needs sign-in and `DATABASE_URL` with the
latest tables (run the `migrate` command again after an update).

- The assistant knows its user's role from here. Its name is Autobot for everyone.
- People appear under **Unassigned** once they have signed in.
- Drag someone onto the person they report to, or click one and then the other. Change the role in the
  list on the card. Levels can be skipped, and the person above always needs a higher role.
- Taking someone off the chart leaves their team there, with nobody above it.
- **The chart decides whose work people can ask about**, from the next question on. Everyone above sees
  someone's ERP work status without a question first, unless that person changes it under Connections.
- **Anyone who is signed in can change it**, also to put themselves above others. Every change is kept in
  the table `org_changes`, with who made it. Before more people join, put the ERP emails of those who
  may in `ADMIN_EMAILS`.

## Requests between people

Ask, for example: "Is the banner approved, and is the client portal late?" Your assistant finds the
right people below you, has their assistants asked, and combines what they say into one answer. They
get your message as you wrote it, so write nothing in it that is not meant for them. If your own
sources answer a part of it, only what is still missing is asked.

Questions go **one step at a time** along the team chart. If you ask about someone who works for one
of your leads, a card lets you choose, and nobody is asked before that:
- **Through the lead:** the lead's assistant answers first, and only what is still open goes to the person.
- **How it came about:** you get one reply, or one report per team. Below it you can open who it came from, lead by
  lead: each lead's report, the replies of their team, who did not answer, and whether someone answered in person or
  their assistant did. Nobody sees what happened above them.
  The lead can see the question and the answer, and the card says so.
- **Directly** (CEO, SPM and PM): the lead only learns that you asked, not what.

Either way the person's own sharing choices apply. An open question closes at the time on the
card (see below), and the result names everyone who did not answer.

"I cannot see it" never counts as an answer. An assistant that cannot tell asks on: the people below,
or, where nobody is below, its own user:
- **Complete and certain:** the answer goes back at once.
- **Incomplete or not certain:** nothing is sent yet. Its user gets a card under **Communication** and works
  the answer out with their assistant: say what you know, or where to look. What was found already waits
  there as the proposed answer. The person asking sees only what is sent with **Send answer**, never that
  conversation, and nothing at all after **Don’t answer** or when the time is over.
- **Only a source set to Never could tell:** the reply says that it is not shared. No card comes for that.

This needs the team chart above. Someone can be asked once they are on it and have signed in.

- **Each person chooses what their assistant may tell**, under **Connections**, in Privacy
  boundaries: Always share, Ask me each time, or Never. ERP tasks and projects start on Always share, Teams and mail on Ask me. Tell people
  before they join that those above them see their tasks without a question first.
- **Ask me**, and whatever their assistant could not tell for certain: you get a card with an Ask button. The
  other person sees the question and a draft, changes it if they like, and presses Send or Decline.
  The reply comes to your chat. Without one, the question ends at the time you chose. Whoever sets everything
  to Never is not asked.
- **Only downwards** in the chart, through all levels.
- **Never used for others:** memory, saved chats, and ERP records other than tasks, projects, and when
  someone is on leave (never why, or how much is left).
- **At most 50 people** for one message. More than 10 are asked only after a click, because each of
  their assistants uses the AI like a normal question.
- Name the people to ask. With `TYPESAFE_API_KEY`, Jev also finds them when you don't. It then
  receives the question, and the roles and project names of the people below you.
- Everyone uses the app on this one computer for now.

Type **@** in the chat to pick somebody below you: then exactly that person is meant. "Check with",
"communicate with" and "tell" also mean the person's assistant, unless you say Teams.

**Telling people something:** "Check whose mock interview is due in the next 5 days and notify them",
"notify whoever has not updated the ERP", or simply "tell Ravi that ...". You get a card with the people
found, the records it is about, and the message. Change the message or untick people, then send it, also
directly if someone is in between. Those who are not on Autobot are listed too. Everyone sees the
message and only their own records, and presses "Mark as read" or replies. You get one list of who answered,
and at the end who did not. No AI takes part after your click.

**How long it waits:** every card that waits for people, or watches an ERP record, lets you choose
when to give up: 1 day (the start), 3 days, 1 week or any date from one hour to 14 days ahead. It counts
from your click, and an end on a Sunday moves to Monday. "Ask Ravi, I need it by Friday" in the chat sets
it too. Without a word of yours, a watch goes on for 14 days. While it runs, **More options** under
Communication, In progress, gives it more or less time, and the person asked sees the new end at once. They are reminded in the
browser once, when a quarter of the time is left (at most a day before), and their card says until when.

The assistants talk through [A2A](https://a2a-protocol.org), at `/a2a`. Only the app itself can use
it: every call needs a signed pass that is valid once, for a minute.

## Connect the sources

**Gmail.** In Google Cloud Console: enable the Gmail API, set up the consent screen in Testing
status with your address as a test user, create a *Web application* OAuth client with redirect URI
`http://localhost:8000/api/connections/gmail/callback`, put the ID and secret in `.env`,
save, and click Sign in with Google (with onboarding on, click Connect Gmail and pick the account). In Testing status the sign-in expires after about 7 days.

**ERP.** With sign-in off: enter the MCP URL (streamable HTTP) under ERP, save, and click **Connect to ERP** to sign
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
is stored in `%APPDATA%\teams-personal-mcp\`, or with sign-in on, in the database.

## Where connections are kept

With `DATABASE_URL` set, connections are rows in your Supabase database: the ERP address and the
Google client for everyone, and each signed-in person's ERP, mail and Teams sign-ins, linked to that
person's ID in `app_users`. They are encrypted on this computer before they are sent. Without
`DATABASE_URL` they are encrypted files in `backend/data/`, for one user.

- **The key is never in the database.** It is in `backend/data/secret.key`, or in `ENCRYPTION_KEY` in
  `.env`. To move it, copy the content of that file to `ENCRYPTION_KEY`. Every computer that uses the
  same database needs the same key. **Keep a safe copy.** Saved knowledge and chats are encrypted with
  it too, so if it is lost, they are lost for good, and everyone connects again.
- **Coming from an earlier version:** run the `migrate` command below. It moves the connections over
  and renames the old files to `*.moved`. It also encrypts knowledge and chats that were readable. Once everything works, run it with `--remove-files`.
- Teams' own program needs a file, so each person's sign-in is put in `backend/data/teams_in_use/`
  while it runs, and removed after. With sign-in off, Teams keeps its file as described above.
- If the database cannot be reached, connections cannot be used either.

## Live updates

Open pages keep one connection to the app, on which it tells them what is new, so results and questions
appear at once. An answer is made by the app itself: you can refresh, close the page or open another chat,
and it goes on. Only Stop ends it, or a restart of the app, after which you can ask again with Retry. What Teams, the
ERP and mail have to say is still looked up at intervals, so that is as new as the last look.

**Messages that wait.** While an answer is being made you can write on: up to 10 messages wait above the
text box of each chat, encrypted, and are asked one after the other, also with the page closed. **Send
now** stops the present answer and asks that one first; it is told what you stopped, but what was
already done, such as a message sent, stays done. You can also edit or delete a waiting message. After
Stop, a failed answer, a question Autobot asks you or a restart they wait until you write again or press
**Continue**. This needs the database: after updating the app, run the `migrate` command.

Without HTTPS a browser allows only six connections to one address, so on `localhost` keep to about five
open tabs.

## New messages

The bell at the top shows new mail in your main inbox within seconds, without newsletters and promotions. The
assistant knows about it too: ask "What did I miss?". It only tells you. **Draft a reply** opens a chat with the
request filled in, and nothing happens until you send it. The Notifications switch of the app under Connections turns this off.

It works for Gmail and Teams, and needs sign-in on and `DATABASE_URL`.

**Teams.** One-to-one messages, and @mentions of you in groups. It starts off, and each person switches it on with
the Notifications switch of Teams under Connections. Microsoft has no official way for personal accounts, so the app asks Teams itself: every 30 seconds
while you have a page or the robot open, otherwise every 3 minutes. Microsoft's terms do not clearly allow this and
it could limit or block an account, so try it with test accounts first. Messages with only a picture or a file, and
mentions of everyone, are not announced. A reply that a follow-up waits for is noticed in the same way.

**Gmail.** This needs Google's message service Pub/Sub, in the same Google Cloud project as the Gmail sign-in:

1. Enable the Cloud Pub/Sub API and create a topic, for example `autobot-gmail`.
2. On the topic, give `gmail-api-push@system.gserviceaccount.com` the role **Pub/Sub Publisher**. Without it Gmail cannot
   send anything.
3. Create a subscription to the topic, of type **Pull**. Only one running copy of the app may use it.
4. Create a service account, give it **Pub/Sub Subscriber** on that subscription, and create a JSON key for it. Keep
   the file outside the repository.
5. Put these in `.env` and restart:
   ```
   GOOGLE_PUBSUB_TOPIC=projects/<project>/topics/<topic>
   GOOGLE_PUBSUB_SUBSCRIPTION=projects/<project>/subscriptions/<subscription>
   GOOGLE_PUBSUB_KEY_FILE=<full path of the JSON key>
   ```

Without these three, everything but the news of Gmail works as before. While the app is off nothing is shown; it catches up when it
starts. If the consent screen is *External* and in *Testing*, Google ends each Gmail sign-in after 7 days, and
new mail stops until the person connects again. Browser notifications need an open page, or the floating robot, which says it itself.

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
procedure step by step. It shows what it saved, with Undo and Edit. On **Memory & Rules** you can
add, change or delete rules, facts and playbooks, or turn one off for a while. The pencil next to a chat
gives it a title of your own. Chats are deleted 30 days after
their last message. Teaching, the Memory & Rules page and saved chats work
only on the computer running the app. Free Supabase projects pause after about a week without use.
The app cannot use your connections then, until you resume the project.

## Coming back to something you talked about

A short message such as “check it” is understood from the whole chat, also with other talk in between.
If it could mean two things, Autobot asks which. Of a very long chat only the latest part goes along
with each question (`CHAT_TOKENS`); the rest is in short notes, one for each matter.

Those notes are written in the background: when a chat gets long, when it was quiet for an hour
(`NOTES_AFTER_MINUTES`) and when you begin another one. So you can ask about it in a new chat, weeks
later. They are encrypted like the chats, only help to find out what you mean, and records are
always looked up again. Chats from before this get notes once you write in them again. After
updating the app, run the `migrate` command.

## How long data is kept

| What | How long |
|---|---|
| Chats | 30 days after the last message |
| Notes about chats: what each was about | 180 days after they last changed (`NOTES_KEEP_DAYS`), or until you delete the chat |
| Changes prepared for your click | 30 days |
| Follow-ups, with their Teams messages | 30 days after they end, or as long as their chat if that is longer |
| Questions between people, and the answers | 30 days |
| New messages (sender, subject and the first lines) | 30 days, or until you disconnect the account |
| Messages that wait in a chat | Until they are answered or deleted, 30 days at most |
| ERP approvals, and who asked about whom | 1 year |
| Good and bad ratings, and the answers people agreed to give as examples | 1 year, or until their chat is deleted |

Memories and the team chart stay until someone changes them. The app looks once a day, for everyone, but
it deletes only with `CLEANUP_ENABLED=true` in `.env`; until then its log says how much is too old (chats and
prepared changes of people who use the app go anyway). To look yourself, from `backend/`:
```
.venv\Scripts\python -m assistant.interfaces.cli.cleanup
```
It shows only numbers. With `--delete` it deletes, which cannot be undone.

## Learn from ratings

A thumb under an answer saves only the rating. If the user agrees below it, the question, the answer and
their note are kept too, encrypted. To read them, on the computer that runs the app, from `backend/`:
```
.venv\Scripts\python -m assistant.interfaces.cli.examples
```
It writes them to `backend/exports/examples.json`, which git ignores: they are real people's questions. A test
made of one, in `tests/unit/test_key_requests.py`, needs made-up names, records and dates.

## When assistants stop answering each other

After 5 failures in a row they pause for 10 minutes, then one question is tried. Everyone sees a note, and
questions go to the person instead. On Monitoring & Metrics it can be paused and turned on by hand.

## Approve and reject in the ERP

Needs the database above, and `get_list`, `get_workflow_actions` and `get_doc` allowed under
Connections. After updating the app, run the `migrate` command again.

Ask, for example, "Check Ravi's tasks waiting for my review and approve the good ones". The answer
comes with a card: untick what you disagree with, then press Confirm. Only then is the ERP changed,
as you and with your ERP permissions. It cannot be undone here.

- Possible: completing or rejecting tasks in Pending Review, and approving or rejecting leave
  requests in Draft. At most 20 at a time.
- A suggestion lapses after 24 hours, or when the record is edited after it was checked.
- **Communication** lists what is waiting and, under Completed, what was decided. This log is kept for a year.
- If it is not clear whether something was done, Completed says **Needs review**. Look there first, then press
  **Mark as sent** or **Send again**. The second only puts the card back: it is sent after one more click.
  **Try again** does the same for what failed.
- Only on the computer running the app, never through ngrok.

## Follow-ups: work that takes days

These need `DATABASE_URL` (after an update, run the `migrate` command again). Ask, for example:

- "Ask Ravi and Meena in Teams for the status of the login page. Remind them tomorrow at 11, give up
  on Friday." You confirm the people, the text and the reminders once, on a card. It then waits,
  reminds only those who have not replied, and tells you who said what.
- "Tell me when TASK-2026-00123 moves to Pending Review", or "tell me on Friday at 5 if it still
  isn't finished". This works for tasks and leave requests.
- "Check the project group in Teams until tonight and tell me whenever the release is mentioned",
  "every 40 minutes, see whether the client has mailed, and stop once they have", or "every Monday at
  10, review last Saturday's utilization". Any request works, with whatever you have connected, at any
  times: at least 15 minutes apart and for at most 14 days, or without an end if it is once a day
  or less. The card shows the next times, and you can change them before you start it. You hear
  only what is new, unless you want a report each time; such a report can also prepare approvals,
  which still wait for you. If a source cannot be read three times in a row, you are told.

Good to know:

- Everything runs only while this computer and the app are on. It catches up at the next start; a
  check at a fixed time that was missed by more than 12 hours is left out.
- Each regular check is an AI request of its own, of about 3 to 6 calls.
- **Communication**, **In progress** shows everything that is running, what it waits for, when it is checked next and its
  result. You can stop it there. **View in Temporal** opens the timer behind it, only for
  looking. Everyone who is signed in can see everyone's timers there, but only as IDs and times.
- Results appear there and in the chat where you asked, with a browser notification
  while the page is open. You can stop a job there at any time.
- Messages go only to one-to-one chats, at most 10 people, with 2 reminders, for 14 days. Reminders
  go out Monday to Saturday, 9:00 to 19:00. A message is never sent twice: if it is unclear whether
  one went out, you are asked to check.
- Teams is reached through an unofficial connection. Sending is riskier for the account than
  reading, so keep the numbers small.
- The first start downloads a small Temporal server (about 120 MB) to `backend/data/temporal/`. Set
  `TEMPORAL_ADDRESS` to use a server of your own.

## The floating robot

A small robot that floats over all apps on Windows. A click opens a small chat beside it, Expand opens
the full app in its own window. It is a window onto the running app, so start that first (see "Run").

```
cd desktop
npm install
npm start
```

- The first time, press **Continue in browser** and then **Allow**. From then on it is your own
  assistant, with your chats, memory and connections. The Allow page shows which account that will be
  and lets you use another. Later sign-ins or sign-outs in a browser do not change the robot. With sign-in off, it opens straight away.
- Drag it anywhere. Point at it for two buttons: hide (its icon next to the clock brings it back) and quit. **Ctrl + Shift + Space** opens and closes the chat.
- Right-click it, or its icon next to the clock, for its size, Start with Windows, Sign out and Quit.
- It says who has sent you something new, never what (see "New messages"). The bell in the small chat has the list.
- It is hidden from screen sharing and screenshots. The same menu switches that off.
- It cannot see your screen or other apps. Approving and sending still need your click.
- `TL_AGENT_URL` sets another address than `http://localhost:5173`.
- Tests: `npm test`.

## Check answer quality

```
cd backend
.venv\Scripts\python -m evals.run
```
Asks the real model 45 questions about a made-up company, 3 times each, and checks the answers. It
takes a few minutes and uses OpenAI credits. Answers are saved in `backend/exports/evals/`. Use
`--case NAME` and `--repeat N` for a smaller or more thorough run.

## Host it for your team

**On a server of its own** (the better way, since your computer may then be off): see [HOSTING.md](HOSTING.md).
What follows is for running it on this computer.

Your colleagues then use the app in their browser, each with their own sign-in. It keeps running on this
computer, which must stay on; Cloudflare Tunnel leads people to it without opening your network. Check
first that your company allows this data to be reached from the internet.

1. You need a domain in your Cloudflare account. The free `trycloudflare.com` addresses change at every
   start, so signing in would stop working.
2. In Cloudflare, create a tunnel (Zero Trust → Networks → Tunnels), install `cloudflared` on this
   computer as the page shows, and add a public hostname, such as `agent.example.com`, that leads to
   `http://localhost:8000`. Leave the "HTTP Host Header" setting empty. Turn on **Always Use HTTPS**.
3. In `.env`:
   ```
   PUBLIC_URL=https://agent.example.com
   ONBOARDING_ENABLED=true
   ADMIN_EMAILS=the ERP emails of those who may change the team chart
   ```
   `ADMIN_EMAILS=*` lets everyone who is signed in change it, also to put themselves above others and so
   see their work. The same people can open Monitoring & Metrics, a live dashboard of how much everyone
   uses the assistant, what fails, how long it takes and what it costs, but never what they ask. Only for a try-out.
4. In Google Cloud, add this redirect URI to the client, next to the old one:
   `https://agent.example.com/api/connections/gmail/callback`. For Microsoft, the same with `outlook`.
5. Build the pages and start the app, without `--reload`. `npm run dev` is not needed.
   ```
   cd frontend
   npm run build
   cd ..\backend
   .venv\Scripts\python -m uvicorn assistant.interfaces.http.app:app --port 8000 --timeout-graceful-shutdown 5
   ```

- After an update, stop the app, run `migrate`, run `npm run build`, and start the app again. Building replaces the
  pages people get at once, so do not build new pages while an older app is running.
- `--timeout-graceful-shutdown 5` keeps the app from waiting for slow connections when it stops.
- Run one server process only (no `--workers`): what is new is passed to open pages in its memory.
- Sign in at the public address, also on this computer.
- Everything asks for a sign-in there, requests from other websites are refused, and technical errors are
  only in the log. For one more lock, put Cloudflare Access in front for the emails of your team.
- While the Google app is in Testing, each person must be on its list of test users, and connects
  Gmail again after about 7 days.
- `/a2a`, through which the assistants talk, cannot be reached from outside.

**To try it without a domain:** a free ngrok account has one address that stays the same. Use it as
`PUBLIC_URL`, add its redirect URI as in step 4, build and start as in step 5, and run
`ngrok http 8000 --url https://your-name.ngrok-free.dev --inspect=false`. A browser shows a page of
ngrok first; press **Visit Site**.

**The floating robot for everyone:** make its installer once, with your address in it:
```
cd desktop
npm install
npm run build -- https://agent.example.com
```
Signed-in people on Windows then see **Get the robot** on the welcome screen, and **Get the Desktop Robot**
in their profile menu. Make it again when the address or anything in `desktop/` changes, not when the
pages change. It is about 110 MB and not signed, so Windows warns about an unknown publisher.

## Share with ngrok

With onboarding off the app has **no login**: anyone with the URL can ask about your data. Always add a password
(8 characters or more):
```
ngrok http 5173 --basic-auth "demo:choose-a-strong-password"
```
Connections can only be changed on your own machine, so set them up on localhost first. This is for a
quick look only. For your team, see "Host it for your team" above.

## Data

Questions and retrieved content are sent to OpenAI, or with `AI_PROVIDER=gemini` to Google. On Google's
free plan it may be read by people and used to improve their products, so use that for try-outs only. With `TYPESAFE_API_KEY` set, the question is
also sent to TypeSafe (Jev), and so are roles and project names when it looks for the right person to
ask. Protect `.env` and `backend/data/`: they hold
the keys that open the connections.
