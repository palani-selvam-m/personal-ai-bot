# Put Autobot on a server

For whoever looks after the server. No Linux knowledge is needed: copy the commands one at a time.
It is written for a free Oracle Cloud server with Ubuntu 24.04, but any Ubuntu server works.

What runs there, each part in a container of its own (a closed box with all it needs):

| Part | What it does |
|---|---|
| `app` | Autobot itself, with its pages |
| `caddy` | Receives visitors, and gets and renews the `https` certificate by itself |
| `backup` | Saves the database once a day |
| `db` | Our own database. Only from part 6 on; before that, the app uses the database it has now |

**Only one copy of the app may run.** Before the server starts, stop the one on your PC, and leave it off.
Two copies would both answer, and both carry out follow-ups.

Commands marked **PC** go into PowerShell on your computer, in the project folder. Commands marked
**Server** go into the window in which you are signed in to the server.

## 1. Before you begin

- The server's **public IP address**, and the **private key** file you downloaded with it (`....key`).
- **Ports 80 and 443 open in Oracle**: Networking → Virtual cloud networks → your network → Security
  Lists → the default one of the public subnet → Add Ingress Rules. Source CIDR `0.0.0.0/0`, IP
  protocol TCP, destination port `80,443`. Leave the rule for port 22 as it is.
- **A name for the server**: sign in at [duckdns.org](https://www.duckdns.org), add a name, and put the
  public IP address into its field "current ip". The examples here use `autobot.duckdns.org`.
- **The new address in the sign-in services**, next to the old ones:
  - Google Cloud → your OAuth client → redirect URI
    `https://autobot.duckdns.org/api/connections/gmail/callback`
  - **The ERP**, without which nobody can sign in: it lets an app register itself only for localhost. Ask an
    ERP administrator to add an **OAuth Client** with the redirect URI
    `https://autobot.duckdns.org/api/connections/erp/callback`, grant type *Authorization Code* and scope `all`.
    Put its ID and secret into `.env` as `ERP_CLIENT_ID` and `ERP_CLIENT_SECRET`.
  - Microsoft Entra, if you use Outlook: `https://autobot.duckdns.org/api/connections/outlook/callback`

## 2. Prepare the server

**PC:** sign in to the server. Answer `yes` to the question at the first time.

```
ssh -i C:\path\to\your.key ubuntu@PUBLIC-IP
```

If it complains that the key is "too open", run this on the PC and try again:
`icacls C:\path\to\your.key /inheritance:r /grant:r "$($env:USERNAME):R"`

**Server:** fetch the project and prepare the server. This takes a few minutes.

```
git clone https://github.com/palani-selvam-m/personal-ai-bot.git
cd personal-ai-bot
bash docker/prepare-server.sh
exit
```

`exit` is needed once, so that you may use Docker after signing in again.

## 3. Bring your settings

**PC:** this makes a file `.env.server` from your `.env`, with the key that opens the saved chats in it. It
asks for the address and the administrators, and shows no keys.

```
powershell -ExecutionPolicy Bypass -File docker\make-server-env.ps1
scp -i C:\path\to\your.key .env.server ubuntu@PUBLIC-IP:personal-ai-bot/.env
Remove-Item .env.server
```

Keep a copy of `ENCRYPTION_KEY` somewhere safe that is not this server, such as a password manager. **If it is
lost, all saved chats and connections are lost for good**, also those in the backups.

## 4. Start

**PC:** stop the app on your PC.

**Server:** sign in again as in step 2, then:

```
cd personal-ai-bot
chmod 600 .env
docker compose build
docker compose run --rm app python -m assistant.interfaces.cli.migrate
docker compose up -d
docker compose ps
```

The first build can take 10 minutes or more on a small server. In the end `app` must say `healthy`, which can
take a minute. Open `https://autobot.duckdns.org` and sign in with your ERP account.

Everyone connects Teams, Gmail and the ERP on the page as before. What was connected already stays connected.

### If it does not work

| What you see | What to do |
|---|---|
| The page does not open at all | Check the rule for ports 80 and 443 in Oracle, and the IP address at DuckDNS |
| The browser warns about the certificate | `docker compose logs caddy`. Usually the name does not lead to this server yet: wait a few minutes, then `docker compose restart caddy` |
| `app` is not `healthy` or starts again and again | `docker compose logs app --tail 50`. The last lines say which setting is missing |
| "redirect_uri_mismatch" when connecting Gmail | The redirect address from part 1 is missing or has a typing mistake |

### If the server is too small to build the app

With 1 GB of memory, build it on your PC instead (Docker Desktop has to run). **PC:**

```
powershell -ExecutionPolicy Bypass -File docker\send-to-server.ps1 -Server PUBLIC-IP -Key C:\path\to\your.key
```

Do this in place of `docker compose build`, and later in place of `sh docker/update.sh`: it updates a running app as well.
Merge your changes on GitHub first, since the server takes its scripts from there.

## 5. Everyday

All on the **Server**, in the folder `personal-ai-bot`:

| To do | Command |
|---|---|
| See if everything runs | `docker compose ps` |
| See what the app says | `docker compose logs app --tail 100` |
| See the memory in use | `docker stats --no-stream` |
| Start the app again | `docker compose restart app` |
| After changing `.env` (`nano .env`) | `docker compose up -d --force-recreate` |
| Get the newest version from GitHub | `sh docker/update.sh` |
| Turn all off | `docker compose down` (never add `-v`: that deletes the data) |

After a restart of the server everything starts by itself. An update makes a backup first; the app is away for
about a minute, and answers being written at that moment are cut off.

### Backups

One file a day in the folder `backups`, kept for 14 days. To save at once:

```
docker compose exec backup sh /backup.sh now
```

If the server is lost, files on it are lost too, so have a copy sent to Oracle's storage:

1. Oracle → Storage → Buckets → Create bucket, such as `autobot-backups`. Leave it private.
2. In the bucket: Pre-Authenticated Requests → Create. Target **Bucket**, access **Permit object writes**, and
   a date far ahead. This address can only add files, not read them.
3. Copy the address, which is shown only once, into `.env` as `BACKUP_UPLOAD_URL=`, and run
   `docker compose up -d`. Within half an hour `docker compose logs backup` says `Sent ...`.

Note the date: after it nothing is sent any more, and the log says so. Files in the bucket are not deleted by
themselves; a lifecycle rule in Oracle can do that.

### Bring a backup back

This replaces everything in our own database (part 6) with what is in the file:

```
docker compose stop app
sh docker/restore.sh backups/autobot-DATE.dump --replace
docker compose start app
```

If anything goes wrong on the way, nothing has changed.

## 6. Move the database to the server

Do this once the server has run well for some days, and before everybody joins. The app is off for a few
minutes.

```
sh docker/use-own-database.sh
```

It brings the old database up to date, saves it, copies all of it into our own, and starts the app with that. If a
step fails, the app goes on with the old database. Look afterwards whether your chats are there.

**To go back:** `cp .env.before-move .env && docker compose up -d`. What was written since the move is then
only in our own database. Keep the old database for a few weeks, and only then delete it and
`.env.before-move`.

From now on the backups are the only other copy, so set up the sending to Oracle's storage first.

## 7. New mail (optional)

The bell for new Gmail messages needs the key file of Google Pub/Sub (see README, "New messages"). Copy it to the
server, **PC:**

```
scp -i C:\path\to\your.key C:\path\to\pubsub.json ubuntu@PUBLIC-IP:pubsub.json
```

**Server:** put `GOOGLE_PUBSUB_KEY_FILE=/home/ubuntu/pubsub.json` into `.env`, then `chmod 600 ~/pubsub.json` and
`docker compose up -d --force-recreate`.

## Good to know

- Oracle may take back a free server that does almost nothing for 7 days: processor, network and memory all under
  20 %. With 2 GB of memory, the running app alone should keep it above that.
- To make the server bigger: Oracle → the server → Edit → Shape. It restarts once.
- Never publish `.env`, and never send it by mail or chat. It holds every key of the app.
