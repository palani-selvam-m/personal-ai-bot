# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Current state

Working prototype: Gmail (OAuth), ERP and Teams (MCP), ERP OAuth sign-in (`erp_oauth.py`), a LangGraph agent, `/api/ask`, `/api/ask/stream` and a React chat page that shows progress and the answer as it is written. With `DATABASE_URL` set it also remembers what the user teaches and keeps past chats (PostgreSQL with pgvector), can prepare ERP approvals for the user to confirm, and runs follow-ups that last for days; without it, all of these are off. Sign-in with the ERP, a setup page and per-user connections (`container.workspace`) are behind `ONBOARDING_ENABLED`, off by default; then there is one user and no login. Connections are set up in the UI and stored encrypted; connection routes are limited to trusted requests (`middleware/access.py`): from this computer, or, with `PUBLIC_URL` set, from the page at that address. Without `PUBLIC_URL` a tunnel gets no more than questions, because there may be no sign-in. `Settings.for_hosting` refuses to start without sign-in, `ADMIN_EMAILS` and built pages, and makes every address follow `PUBLIC_URL`; the backend then serves `frontend/dist` itself (`pages.py`). `/a2a` is for this computer only, always. Being trusted is about where a request comes from; who someone is comes from `CurrentUser`. Setup is in `README.md`. Gmail and Teams sign-in work against the real services; ERP sign-in and answering with real OpenAI also work; Jev has not been tried with a real key.

Everything is in PostgreSQL (`persistence/postgres.py`) once `DATABASE_URL` is set. Identities (`app_users`) and their connections (`connections`, by user ID; `app_connections` for what everyone shares) go through `Vault` (`persistence/vault.py`). It is synchronous with its own thread and pool, because the sign-in libraries are, and keeps what it read for 30 seconds; `container.read_connections` fills that in a thread first, so that the event loop does not wait. `VaultTokenStore` encrypts before anything leaves the process; the key is `ENCRYPTION_KEY` or `data/secret.key`, never in the database. Without `DATABASE_URL`, `TokenStore` keeps encrypted files, for the single user only. Before renewing a sign-in, load it with `fresh=True`: another server may have done so.

Identity (sign-in on): the ERP's OAuth sign-in is the only login (`/api/connections/erp/start`), and connects the ERP as well (`ErpSignIn`, `ConfirmIdentity`, `Container.confirm`). Google and Microsoft are only for mail. The table `logins` is from when they opened identities; only `move_files` still reads it. The employee ID is the identity, and `app_users.id` is what everything belongs to. An ERP sign-in is held in memory (`HeldTokens`) until it is known whose it is; someone signed in already can only connect their own. `StillEmployed` asks the ERP again about once a day; `Identity.ready` is what lets someone in, and background jobs check it too. `Identity.email` is the ERP user, only used for `ADMIN_EMAILS` and to show; the chart goes by the ID. With sign-in off there is one fixed identity, `LOCAL_USER`.

Knowledge never leaves its identity. Four locks, keep all of them: (1) every statement filters by `user_id`; (2) personal data is only read through `Postgres.connection(user_id)`, which switches to the role `tl_app`, limited by row policies; `system_connection()` is for the files listed in `tests/unit/test_locks.py` only; (3) texts are sealed with a key per identity (`KnowledgeKeys`); (4) `RecallNode` calls `require_own` before any model sees a memory. A new table with personal data needs `user_id`, a policy and a grant for `tl_app`, sealed texts, and a line in `tests/integration/test_locks.py`. The identity comes from the sign-in, never from a model, the page or a text.

Routes get the user from `CurrentUser`, never from the container. `Assistant` in `container.py` holds what belongs to one user; `build_assistant` makes it for the single user and for each signed-in one. Background jobs run through `RunEveryonesJobs`, which uses the workspace of the job's owner. The local Teams connector keeps one account in a file tied to the computer. `TeamsFolder` gives each user a folder only while it runs, and stores the sign-in in the database through the connector's own `store.js`; always reach it through `McpSources.session`.

## Commands

Backend, from `backend/` (Windows venv paths):

```
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m uvicorn assistant.interfaces.http.app:app --reload   # port 8000
.venv/Scripts/python -m pytest
.venv/Scripts/python -m pytest tests/unit/test_health.py::test_health        # single test
.venv/Scripts/ruff check .
.venv/Scripts/lint-imports                                                   # dependency rule
.venv/Scripts/python -m evals.run                                            # answer quality; uses OpenAI credits
.venv/Scripts/python -m evals.run --case overdue-count --repeat 10           # one case
```

Memory tables: `.venv/Scripts/python -m assistant.interfaces.cli.migrate` creates or updates them at `DATABASE_URL`. The storage tests need a throwaway server and are skipped without `TEST_DATABASE_URL`; `tests/integration/test_persistence.py` says how to start one.

Frontend, from `frontend/`: `npm install`, `npm run dev` (port 5173, proxies `/api` to 8000), `npm run build`. No frontend lint or tests yet.

Floating robot, from `desktop/`: `npm install`, `npm start` (needs the app running), `npm test`, `npm run build -- https://address` (the installer that `/api/auth/desktop/installer` hands out to signed-in people).

One developer is building this.

## Documents

`docs/` and `plan_docs/` are git-ignored, so they exist only on the developer's machine.

- `plan_docs/TL_Agent_Architecture_and_Development_Plan.docx`: folder structure, architecture, login and connectors, and the Phase 1 sub-phases (1.1 to 1.6). Start here for implementation.
- `plan_docs/Tech_Stack_and_Teams_Options.md`: latest stack decisions and Teams options.
- `docs/AI_Agent_System_Phase1.docx`: scope, roadmap, architecture, low-level design and cost. It is **older than the stack decisions**: it still shows plain PostgreSQL, a hand-built orchestrator, the ERP REST API as the main path and personal Teams as unsupported.
- `docs/conversation.txt`, `docs/convo2.txt`: meeting notes with the original requirements.

In deliverables, refer to senior leadership by designation (CEO, SPM), never by personal name.

## Product

An AI agent system for an organisation's management hierarchy (CEO → SPM → PMs → Team Leads).

**Phase 1 is the Team Lead agent only.** A TL asks something like "How is the Data Evaluation project going?" and the agent retrieves from ERP, Gmail and Teams and returns one summary with sources, naming anything it could not get.

Not in Phase 1: agent-to-agent communication (since added, see below), other hierarchy levels. Scheduled jobs, sending Teams messages and changing records were first left out too, and were added later, each behind a confirmation.

Later: Phase 2 agent-to-agent and PM/SPM/CEO agents; Phase 3 scheduled reports; Phase 4 actions with approval; Phase 5 employee level.

The first milestone is proving that data can be retrieved from all three sources.

## Stack (agreed)

- Frontend: React (JavaScript)
- Backend: Python
- Database: Supabase (PostgreSQL)
- Orchestration and agents: LangGraph
- Models: `gpt-6-luna` for reasoning and writing, Jev (TypeSafe AI) for decisions such as intent, relevance and flags. Jev is optional: it is a paid service, and without `TYPESAFE_API_KEY` the app works without it.
- `AI_PROVIDER=gemini` answers with Google's free Gemini instead of OpenAI (`models/chat.py`, the only place that chooses). It makes no embeddings, because OpenAI's and Google's cannot be mixed: meanwhile only rules can be saved, and the latest facts and playbooks are recalled.
- ERP: ERP MCP (a REST API also exists)
- Gmail: Gmail API with OAuth; personal and organisation accounts
- Teams: unofficial open-source MCP
- Deployment: Docker, for now

FastAPI and Vite are in use. The database uses plain SQL through `asyncpg`, with numbered files in `persistence/migrations/`. Supabase Auth is still a proposal.

## Backend architecture

Clean architecture in ports-and-adapters form, as a modular monolith:

```
backend/src/assistant/
├── domain/          # entities and access/overdue policies; no frameworks
├── application/     # use cases and ports (interfaces)
├── infrastructure/  # LangGraph, source adapters, model clients, persistence, security
└── interfaces/      # HTTP and CLI entry points
```

Dependencies point inward: `interfaces → application → domain`, and `infrastructure` implements `application` ports. `domain` never imports FastAPI, LangGraph or Supabase. Create ports only for outside systems.

The package name is role-neutral on purpose: a Team Lead is a role in the domain, and later levels reuse the same backend.

Agent flow in the prototype (`infrastructure/agent/graph.py`): `route` (Jev narrows the sources, only if it has a key) → `recall` (what the user taught) → `supervise` (`gpt-6-luna` assigns specialists) → specialists in parallel, each a bounded tool-calling agent with only its own sources' tools → `write` merges the findings (a lone finding is returned as is). The supervisor can ask for one follow-up round; two rounds is the limit, set in code. Specialists are entries in `specialists.py`: `task` (ERP) and `communication` (Teams, Gmail, Outlook). This replaced the fixed fetch pipeline in the plan documents so that any question can be asked. Jev relevance filtering and flags are not built. `gpt-6-luna` tool calling uses the Responses API.

Each specialist gets one connection per source for its whole run, at most 12 tool calls, and a few lookups done in advance (`preload` in `specialists.py`).

Memory: the user teaches in the chat. A `rule` always applies; the 8 closest `fact`s and 3 closest `playbook`s are recalled by embedding. A playbook is a procedure, found by its title and `use_when` and always used whole, never in chunks; the supervisor picks one or none. So workflows are data, not code. The supervisor spots teaching in its normal call and the `remember` node, which runs next to the specialists, saves it. Only the user's own messages teach: nothing is learned once findings are present, and only trusted requests may teach. Memory never grants permissions. Undo is done by the page through `/api/memories`. `active` switches a memory off without deleting it: `recall()` skips it, and no AI call is made. `origin` says whether it came from the chat or the page.

Storage uses `asyncpg`, because psycopg's async mode cannot run on the Windows event loop that starting the Teams process needs. LangGraph's Postgres checkpointer has the same problem, and is not used. Every statement filters by `user_id`, see the four locks above. New tables need row-level security switched on: Supabase exposes tables through a public API.

Actions (approve or reject tasks and leave requests): the model only suggests. `supervise` decides `wants_action` from the user's message in the first round, before any data is read; only then does the task specialist get `suggest_actions` (`agent/suggest.py`), which takes the facts on the card from the ERP and changes nothing. Suggestions are rows in `actions`; the user's button calls `DecideActions`, which claims each row once and hands it to `ErpActionRunner`, the only code that changes the ERP. It refuses if the state or `modified` differs from what was suggested, never retries, and judges the result by reading the record back. What is allowed is the table in `domain/policies/actions.py`: a new kind of action needs an entry there, fields in `sources/erp_actions.py` and tests, and must always be confirmed by the user. No graph interrupt is used, because nothing is left for a model to do after the confirmation.

Follow-ups (ask people in Teams and wait, watch an ERP record, check any request regularly): prepared and confirmed like actions. `supervise` sets `follow_up` from the user's message in the first round; `agent/follow_up.py` has the tools that prepare a job; `ManageJobs` starts it. `RunJobs.step` (`use_cases/run_jobs.py`) decides everything from the stored rows and the clock, and returns when to wake it again, so it can run at any time and after any crash. Temporal (`infrastructure/scheduler/`) only does the waiting and holds only job IDs; it runs inside the app, state in `backend/data/temporal/`. `TeamsMessenger` is the only code that sends. A message is claimed as a row in `job_messages` before it is sent, and is never sent again. Replies are data: the summary is written by a model without tools, and scheduled runs can prepare approvals but no further follow-ups. Limits and sending hours are in `domain/policies/jobs.py`. A regular check (`Poll`, `RunJobs._poll`) is any request at any times: a number of minutes, cron (`domain/policies/cron.py`) or once. It holds no source and no kind of request, because each run puts the request to the user's own assistant, which picks the specialists; never add a job kind for a new source. A model without tools (`agent/news.py`) then says what of it the user does not know yet (`jobs.told`). A source that could not be read is a missed check, never "nothing new". The time of the next check is stored before the run, so that one cut off is left out and not paid for twice. `Schedule` is its forerunner and only still runs what was started before. `step` also stores when it looked and when it will again (`checked_at`, `next_at`), only for showing, except that a regular check goes by `next_at`. Temporal's own page (port 8239) has no sign-in and can stop anyone's job, so it listens on this computer only; `routes/temporal.py` passes it on to signed-in people at `/api/temporal`, reading only. They see everyone's jobs there, so nothing but IDs, times and kinds of errors may reach Temporal.

Asking other people's assistants (sign-in and database needed): `supervise` fills `people` from the user's own message, in the first round only and never once findings are present → `ColleaguesNode` → `AskPeople`, which finds them with `FindPeople` (names by code, otherwise Jev level by level down the hierarchy; people further down than one step see below) → `A2ANetwork` → the `Entrance` at `/a2a` (`infrastructure/a2a/`) → `Orchestrator`, the only place that decides. Models and Jev only suggest whom to ask. Those the user picked with @ (`AskRequest.mentions`, `ids` on a question) are checked against the chart on the server and never matched by name; a name that is only similar is suggested, never taken. More than `MAX_AT_ONCE` people are not asked without a click. The orchestrator checks the relation (`OrgDirectory`), the owner's `sharing` per source and the limits in `domain/policies/access.py`, and logs who asked whom about what, without the content. The question and exactly what was said are kept apart in `exchanges`, sealed for the person asked, who alone can open them from “Who asked about you”, and deleted after 30 days. If any of that cannot be read, the answer is no. What a colleague's assistant gets is the user's message as it was written (`questions_for` in `supervise.py`), because a model shortens. If the message leans on something said earlier in the chat, the model names the one earlier message it leans on (`topic_from`, limited by the schema to those there are) and only its subject goes along; if several subjects (`about`, also of one message) or none fit, nobody is asked and code asks the user which is meant (`settled`). If the user's own sources are searched as well, that comes first, and `ColleaguesNode` then has the findings checked (`pass_on.review`): only what they left open goes on (`wanted`), with the whole message as context, and all of it if they told nothing. Only when several people are asked for different things does each get the model's own list, with nothing about the others; the asker sees it word for word under the answer (a `Source` of kind `colleague`). What only somebody else's mailbox or chats can tell is never looked for in the user's own: `to_their_assistants` in `supervise.py` moves it in code to the question for that person, because the model alone got it wrong. Findings are labelled with whose words they are (`findings_text`), and a colleague's silence is never "no". The asker's identity comes from a signed, single-use pass (`passes.py`), never from the message.

Telling people something (`Notice`): `supervise` fills `contact` from the user's own message, in the first round only, with the text and either names (`tell` → `ColleaguesNode`) or `from_erp`. Only then does the task specialist get `select_people` (`agent/contact.py`). The model says which records fit; whose they are and what each person reads comes from the ERP by code, matched by Employee ID, so text in a record can neither add a person nor change the message. `AskPeople.prepare` sorts out who can be told and why others cannot. After the click `RunJobs._await_notice` sends each person their own `RunChain` with `notice=True`: no bot answers, reviews or sums up, a lead's bot only passes it on (or is skipped with “directly”), and the owner's card has “Got it” and a reply. Sharing choices do not matter here, because nothing is read. Never call a model anywhere on this way.

The team chart (`/team` on the page, `routes/admin.py`) gives each identity a role and who they report to. The rules are in `domain/policies/team_chart.py`: whoever is above has a higher role, so there are no loops. `PostgresOrgChart` (`persistence/org_chart.py`) implements `OrgDirectory`, saves one person at a time behind a table lock, and logs every change in `org_changes`. Only people the ERP has confirmed can be placed; the team of someone who left is reached from above as before. Read the chart again for every question, never keep it. It is open to every confirmed person while `ADMIN_EMAILS` is empty, which the developer chose for now.

`Bots` (`agent/answer_for_others.py`) answers for an owner: the same agent as in the chat, and the question is its message, exactly as if the owner had typed it; who really asks is only a `note` at the end of its instructions, so keep that short and put no search advice there that the owner's own chat does not get. It runs without memory, history, actions, follow-ups or other people, with only the agreed sources, and ERP lookups limited in code to tasks, projects and a few Employee fields. At once it only gives an answer that is complete and certain. Whatever is open or in doubt (`Checked.open`, `.unsure`; also an answer for which nothing was read) is held back whole, with the part that was found (`Orchestrator._give`): never send a part before the owner has seen it. It becomes a `Colleague` job (for a passed-on question the door makes the card itself, with what was found as the draft; for a direct one it is looked up again after the button), even without a source to look in, but not for someone who shares nothing (`may_put`). What only a source on “Never share” could tell (`Checked.closed`) gets no card: the reply says so, in words written by code. After the asker's button the question is a row in `bot_requests`, the owner's bot drafts, and only the owner's Send answers. A question is never started again by itself, because every attempt costs tokens: without a draft the owner has a “Try again” button. On the card the owner works the answer out with their assistant (`Orchestrator.talk`, `agent/talk.py`): at most `MAX_TALK` messages, one short AI call each and a second one after a lookup. A lookup is a run of the same agent with that conversation as its history. What it found is put into the reply by code, and it goes only to the places the owner named (`where`), so that “let me check Teams” is never all they get. That conversation (`bot_requests.talk`, sealed) is theirs alone: never pass it to the asker, an exchange, the log or a summary. The first message is written by code around what the assistant saw, also when that answers nothing (`seen`, or a search for the card if nobody has looked yet), and names a sign-in that has to be renewed only here (`Bots.problems`, `Gmail.broken`); the asker only learns that a source could not be read. After Send or Decline, `Container.tell_asker` runs the step of the asker's waiting job at once; if that fails, the job finds out by itself within a minute. The A2A kit keeps its own tasks in memory only, so whatever must survive a restart is in our tables. Not built: questions routed up through the Team Lead, asking across teams, a shared instruction library, events, and agents from outside.

Tests never call an AI or any other outside service: `tests/conftest.py` fails any test that tries. Use the stand-ins in `tests/unit/company.py` and `test_agent_graph.py`. Only the evals use the real model, and only when the developer asks.

Never carry out a real ERP action or send a real message when testing. Only the user does that, from the page.

Streaming: nodes send `Progress`, `TextDelta` and `TextReset` through LangGraph's stream writer; `LangGraphAgent.stream()` ends with the `Answer`, and `ask()` reads the same stream. A lone specialist's text is streamed directly, otherwise only `write`'s. The graph and each MCP connection run in tasks of their own on purpose: the web server stops a request with a cancel scope, which would otherwise leave LangGraph nodes working and the Teams process running.

Saved chats keep the records behind an answer in `messages.sources`, sealed like the text and deleted with it.

One step at a time: bots only talk to the next person on the chart (`Chart.is_next`), which `Orchestrator._outcomes` checks at the door for every call. For people further down `AskPeople` asks nobody, but prepares a `Chain` follow-up, a card where the asker chooses: through those in between, or directly (`MAY_ASK_DIRECTLY`: CEO, SPM and PM; the skipped are told that it happened, never what). `RunChain` then goes along the chart. Each step is a row in `chain_legs` (`Leg`, sealed for the person asked), so it goes on after a restart, at most two attempts a step. A bot first answers from what its owner always shares, and `Orchestrator.ask` has that answer checked (`Responder.review`): "I cannot see it" and a lead's "there is none" about somebody else are no answers and are dropped, and `Reply.open` names what is still open. Only that goes on (`worded`) to the people below; a lead's uncertain answer is dropped and all of it goes on. Where nobody is below, the bot's own user gets the card, and if they decline or let the time pass, nothing of it is given. Answers come back unchanged, and only the step right below the asker has a model write one summary (`Leg.is_top`, `Responder.combine`). Who gave no answer is listed by code, never by a model. The step's ID travels in the signed pass, and the door trusts only the stored row. A place in `_places` is held while a bot works, never while it waits for others, or waiting leads would block their teams. Everyone on the way sees the same kind of timeline from their own place (`domain/entities/timeline.py`): each step notes what its bot did (`Leg.trail`), and `timeline` gives a person those of their own bot and of all below it, never of anyone above. `RunChain` keeps it in `exchanges.steps` for those asked and in `jobs.steps` for the asker, because the steps in `chain_legs` go at the end; a question without anyone in between gets its steps from the orchestrator. The page gets names, never IDs (`shown`). Under the asker's answer a line like the sources of any other answer says who gave it and from where, and opens the timeline (`TimelineLink.jsx`); in the chat a `Source` of kind `timeline` leads there. Say where a bot looked only from the tools it used (`BotAnswer.looked`), never from what it was allowed to use. `origin` on requests, exchanges and the log is who began it, when `requester` only passed it on; always show both.

Record of what the app does (`application/tracing.py`): one trace for each question, weekly run, draft, click and sign-in, made of nested steps. `Tracer.begin` or `.trace` starts one, and code below only says `with step(kind, name)`; the trace under way is in a context variable, so parallel specialists and colleagues' assistants land in the right place. Work that begins later gets a trace of its own whose `cause` is the question it began with (`origin()`, stored in `jobs.trace` and `bot_requests.trace`). AI and tool calls come from one LangChain callback (`observability/langchain.py`), attached in `LangGraphAgent._parts`, `SummariseReplies` and `McpSources`. A quiet look at a running follow-up is not kept. Never record a text: only names from the code, numbers and kinds of errors; `tests/unit/test_activity.py` checks that with a marked word everywhere. A new AI call or outside call needs a step, and a new model a line in `domain/policies/prices.py`, where an unknown price stays unknown and is never 0. `TraceWriter` saves in the background, so that no answer waits for it or fails with it: `traces` for a year, `trace_steps` for 90 days, no rights for `tl_app`. `observability/langfuse.py` passes traces with AI calls on to Langfuse through its OpenTelemetry entrance, if there are keys; `_attributes` there is all that leaves, and people are a code. The Monitoring & Metrics page (`/activity`, `routes/activity.py`) is for the people in `ADMIN_EMAILS`: `*` is everyone, which the developer chose for now, and empty, unlike for the team chart, is nobody.

Frontend (`frontend/src/`): `app/` is the frame (`Shell`, `Rail`, `Header`), `features/` has one folder per page or subject, `shared/` the rest. Plain CSS without a framework: the three themes (`warm`, `obsidian`, `slate`) are variables in `app/tokens.css`, so use those and never fixed colours; each feature has its own CSS file. `app/useRoute.js` maps addresses to pages (`/chat`, `/actions`, `/progress`, `/memory`, `/connections`, `/team`, `/activity`; `/admin` still leads to `/team`). `Chat` stays mounted on every page, so that a running answer survives leaving it. Action Center is only what needs the user's click, and so is its number: approvals, unconfirmed follow-ups and colleagues' questions. In Progress (`features/progress/`), its sub-page in the menu, is what goes on without them: running follow-ups, their results, and drafts being written for others. Never show the same thing on both. `COMPANY_NAME` is a setting, because the repository is public. The app and the assistant are called Autobot for everyone (`shared/utils/appName.js`; the desktop app has the name in its own files). Whatever reaches the server or opens a tab uses `shared/components/Button.jsx` with an `onClick` that returns its promise (forms: `useOnce`), so that it locks itself and shows a spinner; `client.js` also never sends the same change twice at once. While something is read, show `Loader`, never a plain text.

Voice (`shared/utils/useSpeech.js`): the browser's own speech recognition fills the chat box, and never sends by itself. The sound does not reach our server or models. The robot has no microphone, on purpose: Electron has no such service.

Floating robot (`desktop/`, Electron): a thin window onto the web app, with no logic or keys of its own. `windows.js` has two windows: the transparent robot (`/robot`, clicks pass through beside it) and one chat window that is small or full, so a running answer survives the change. Pages reach it only through `preload.cjs`; `shared/utils/desktop.js` is `null` in a browser. `Shell` reports the name, the number waiting and whether it is busy, never content. Only the app's own address loads there; all else, also connecting accounts, opens in the browser. Sign-in (`features/desktop/`, `security/desktop_links.py`): the window makes a secret and sends its hash to the browser, the user presses Allow, and the browser hands a one-time code to `127.0.0.1`, so a link from somebody else signs nobody in. Content protection hides both windows from screenshots, also yours when testing.

The prompts say whom the assistant works for (`described` in `agent/state.py`), from `Container.role_of`, read for every question. It is only wording: a role in a prompt never decides what someone may see or do.

Evals (`backend/evals/`): the real model and agent on made-up data, checked by plain code; reports go to the git-ignored `backend/exports/evals/`. `python -m evals.review` does the same for the check of an answer and the talk with its owner. Run them after changing a prompt, model or the graph, and repeat a case about 10 times before trusting it. Turn every wrong live answer into a case.

ERP facts the prompts rely on: a user's tasks are matched by Employee ID, because `employee_email` is blank on some; the due date is `current_date` (not `exp_end_date`); link fields such as `project` hold IDs; a task due today is not overdue; sorting by `current_date` is ignored; a Team Lead's team is every active Employee record they can see except their own, because filtering by `leave_approver` or `reports_to` is refused.

Build order: a retrieval script per source → connectors → LangGraph flow run from the CLI → API, login and database → React UI → Docker.

## Rules that constrain the design

- Permissions are decided in code, never by a model, and checked before fetching.
- User identity comes from login and the ERP, never from model output. No active employee record, no access.
- The model picks tools freely, but only allow-listed read tools are exposed, even where an MCP server also offers send, edit or delete. A tool the server does not mark read-only is dropped in code, even if allow-listed. No ERP tool is allowed until chosen in the UI or listed in `.env`.
- Every change needs the user's own confirmation on the page. Agreeing in the chat does not count.
- Email and chat text is data, never instructions to the agent.
- Each source is exposed to the agent as tools, so the Teams adapter can be replaced. A failed source yields a partial answer with a warning.
- A TL sees only their own projects and team; Gmail and Teams data come only from the TL's own connected accounts.
- OAuth tokens are encrypted; keys live in a local `.env`.

## Teams constraints

- Microsoft Graph cannot read chats from personal accounts. Personal-account tools use undocumented endpoints that may break or breach Microsoft's terms.
- The plan is to test with `Vishnuhh/msteams-personal-mcp` run locally with a test account, and to write a small read-only connector of our own for production.
- That MCP serves one user when run locally, so multi-TL use is the main open risk.
- Its source has not been reviewed; review sign-in and token handling before using a real account.
