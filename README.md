# Gmail AI Automation Telegram Bot

Classify new email in two Gmail accounts with OpenAI, add account-specific labels, conservatively move commercial promotions to Trash, mark unread mail older than one week as read, and send one combined Telegram recap on the configured schedule.

**Dry run is the default.** The application is implemented with offline tests. Supply credentials and review a real two-account dry run before enabling Gmail modifications. No credentials are included.

## Features and structure

- Independent OAuth and mailbox identity verification for both accounts.
- One Telegram alert per mailbox when Gmail authorization is lost; failed alert delivery is retried, and recovery resets the alert.
- Responses API with strict account-specific schemas and local result validation.
- Evidence gates keep semantic labels tied to explicit message content and suppress inferred topics on security-only notices. An explicit sender rule adds `Lavoro e carriera` to Outlier mail from `outlier.ai` in either account.
- Account-specific semantic labels are applied automatically; `🔴 Azione richiesta` and `📌 Da conservare` remain manual-only labels. Existing labels and normal Inbox membership are preserved.
- Conservative promotional cleanup, with no permanent-delete or archive calls.
- Removal of `UNREAD` from unread messages older than seven days, including older mail, spam and trash, independently of classification failures. Backfill uses the same one-week cutoff in the selected account.
- SQLite progress, checkpoints, error records, saved recaps and restart recovery.
- `/start`, `/help`, `/status`, `/check`, `/run`, `/last` restricted to the configured Telegram chat. `/check` starts an immediate Gmail check outside the schedule; `/run` remains a compatibility alias.
- Persistent configurable scheduling, process locks, Docker packaging and CI.

```text
app/
  auth.py             OAuth and mailbox verification
  classifier.py       Strict Responses API classification
  config.py           Environment settings and allowed labels
  database.py         SQLite persistence
  gmail_client.py     MIME extraction and Gmail operations
  main.py             CLI and dry-run review gate
  models.py           Typed message and result models
  pipeline.py         Two-account processing and recovery
  reporting.py        Combined Telegram recaps
  safety.py           Independent promotional protection rules
  scheduler.py        Persistent schedule and locks
  telegram_bot.py     Transport and authorized commands
  utils.py            Retries, logging and atomic token writes
tests/                Offline tests; external networking blocked
credentials/          Ignored OAuth files
data/                 Ignored database and lock files
.github/workflows/    Windows/Linux tests and Docker checks
.env.example          Safe configuration template
requirements.lock     Pinned tested dependencies
Dockerfile
docker-compose.yml
LICENSE
```

## 1. Install the project

Install Python 3.12 and Git. Open PowerShell in the project directory. To clone on another machine:

```powershell
git clone https://github.com/andreadv2000/gmail-ai-triage-bot.git
cd gmail-ai-triage-bot
```

Create the environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.lock
.\.venv\Scripts\python -m pip install -e '.[dev]'
Copy-Item .env.example .env
```

Copy `.env` only on first setup; do not overwrite existing settings. On Linux/macOS use `python3 -m venv .venv`, `.venv/bin/python` in place of `.\.venv\Scripts\python`, and `cp .env.example .env`. Run commands from the project directory. Explicit executable paths avoid needing to activate the environment.

## 2. Create Google credentials

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create a project.
2. Under **APIs & Services → Library**, enable **Gmail API**.
3. Configure the OAuth consent screen in **Google Auth Platform**: app name, support email and developer contact.
4. Choose an **External** audience so both personal and university accounts can authorize. While testing, add both test users: the two addresses set in `GMAIL_ACCOUNT_A` and `GMAIL_ACCOUNT_B`.
5. Add `https://www.googleapis.com/auth/gmail.modify`. This supports all required operations without requesting full `mail.google.com` access.
6. In **Clients**, create an OAuth client of type **Desktop app**.
7. Download its JSON to `credentials/client_secret.json`.

External apps left in Testing commonly receive refresh tokens lasting seven days; choose the appropriate publishing/verification status for unattended operation. University policy may block third-party OAuth or Gmail API access and require administrator help. Follow [Google's Python quickstart](https://developers.google.com/workspace/gmail/api/quickstart/python) and [refresh-token expiration guidance](https://developers.google.com/identity/protocols/oauth2#expiration).

## 3. Configure OpenAI and Telegram

Edit `.env` with your secrets:

```dotenv
OPENAI_API_KEY=your_openai_api_key
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_numeric_private_chat_id
```

**OpenAI:** create a project key in [OpenAI Platform](https://platform.openai.com/api-keys), configure API billing, and set a spending limit. `OPENAI_MODEL=gpt-5.4-mini` is the configurable smaller-model default, supporting Responses and Structured Outputs. Change this one environment variable to use another supported model. See [the model reference](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).

**Telegram:** open the verified **@BotFather**, send `/newbot`, and follow its prompts. Put the generated token into `.env`. Open your new bot's private conversation and send `/start` so it can message you. Obtain your numeric user/chat ID through Telegram's **@userinfobot** in a private chat, and put the number in `TELEGRAM_CHAT_ID`. Alternatively, inspect `message.chat.id` in the Bot API's `getUpdates` response before starting the service. Avoid exposing the token in browser history, screenshots or shared commands. See [Telegram's tutorial](https://core.telegram.org/bots/tutorial) and [Bot API](https://core.telegram.org/bots/api).

Use a private chat. If you deliberately configure a group ID, every member of that group can invoke commands. Keep `DRY_RUN=true` during setup. Never commit or paste secrets into GitHub.

## 4. Authorize each Gmail account

Run locally on a machine with a browser:

```powershell
.\.venv\Scripts\python -m app.auth --account account_a
.\.venv\Scripts\python -m app.auth --account account_b
```

Select the correct mailbox in each consent flow. The app verifies Gmail's returned address before saving separate token files. Tokens are saved atomically; their refresh tokens enable unattended operation.
To complete authorization in a different browser, add `--no-browser` to print the consent URL while the local callback server waits.

Authorization initializes each new-mail checkpoint. Normal classification starts at that boundary and does not scan your historical mail automatically. Later runs use a short overlap for indexing delays without crossing the initial boundary. The one-week read cutoff remains independent of this classification boundary.

## 5. First dry run

Run the safety tests and preview:

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m app run-once --dry-run
```

This reads Gmail, classifies messages, saves results and a recap locally, and sends the combined recap to Telegram. It creates no labels, changes no messages, and marks nothing read. Counts describe planned actions and the recap says **DRY RUN**. OpenAI usage may incur charges.

For a meaningful end-to-end check, arrange at least one new message in each mailbox after authorization. Alternatively, explicitly preview recent history:

```powershell
.\.venv\Scripts\python -m app backfill --account account_a --days 7 --dry-run
.\.venv\Scripts\python -m app backfill --account account_b --days 7 --dry-run
.\.venv\Scripts\python -m app run-once --dry-run
```

Backfill previews are saved as pending work. **Enabling live mode later applies these pending backfill actions too.** Include them in your review. Backfill does not reclassify completed messages. Repeated dry runs reuse successfully saved classifications.

Inspect the Telegram recap and local status:

```powershell
.\.venv\Scripts\python -m app last
.\.venv\Scripts\python -m app status
```

For message-level detail, inspect `data/gmail_bot.db` with a trusted SQLite viewer. It stores sender, subject, short classification results and run metadata; no email bodies or attachment contents. Logs show account aliases, message IDs, labels and protection decision codes. Recaps include a run ID.

## 6. Review before live changes

Do not enable real changes until both accounts authenticate, each has a successfully classified dry-run message, Telegram delivery works, safety tests pass, and you have manually reviewed proposed labels, trash actions, unread counts and any backfill.

Only after those checks, record your review of the latest successful combined dry run. Replace `RUN_ID` with its recap ID:

```powershell
.\.venv\Scripts\python -m app approve-live --run-id RUN_ID --reviewed
```

An empty run or failed account/report cannot establish readiness. Changing `DRY_RUN` alone cannot bypass this gate. It is an operational safeguard, not protection against someone with database write access.

After review, set `DRY_RUN=false` in `.env`. For one real run:

```powershell
.\.venv\Scripts\python -m app run-once
```

Return to previews with `DRY_RUN=true` or the `--dry-run` one-shot flag. Set `ENABLE_PROMOTIONAL_TRASH=false` to disable only promotional cleanup.

## 7. Hourly startup

After the applicable dry-run or live setup, start:

```powershell
.\.venv\Scripts\python -m app serve
```

The first service start runs immediately, then every `RUN_INTERVAL_MINUTES` (default 480, or 8 hours). The schedule persists across restarts. Missed intervals coalesce into one catch-up run; long executions do not overlap. Telegram is polled between runs, so commands wait while a run is active. Stop with Ctrl+C.

`/run` sends the normal combined recap; `/status` shows the last outcome, last successful run and next schedule; `/last` reads the saved recap even after a failed delivery. Other chats are ignored. Local `status` reads stored state and does not establish whether another service process is alive.

For unattended use without Docker, run this foreground command through your OS service manager with automatic restart and the project as working directory. Keep the machine awake and connected.

## 8. Docker deployment

Install Docker with Compose. Complete OAuth using your local browser, then securely transfer `.env`, both token files, and the database with checkpoints/review to the host. Preserve the database to preserve processing history. Avoid running local and container schedulers against separate copies of state for the same mailboxes.

The container uses UID/GID `10001`. On Linux, make the mounted directories writable by that user:

```sh
sudo chown -R 10001:10001 data credentials
sudo chmod -R u+rwX,go-rwx data credentials
```

Build and preview first:

```sh
docker compose build
docker compose run --rm gmail-bot python -m app run-once --dry-run
```

After required review and configuration:

```sh
docker compose up -d
docker compose logs --tail 100 -f
```

Other operations:

```sh
docker compose exec gmail-bot python -m app status
docker compose exec gmail-bot python -m app last
docker compose down
```

`/app/data` and `/app/credentials` are persistent bind mounts; credentials must be writable for refresh. The image copies only source and dependencies, with no secrets or database. It has a read-only root filesystem, writable temporary `/tmp`, dropped Linux capabilities, and restart-unless-stopped behavior. Recreate the container after environment changes with `docker compose up -d --force-recreate`.

A VPS or compatible 64-bit Raspberry Pi/home server can use the container. Managed hosts need a **background worker**, persistent local disk for SQLite/tokens, writable secret files, outbound HTTPS, and one replica. Avoid ephemeral storage, request-only serverless execution, and network filesystems. Process locks protect instances sharing the same database path and lock files; they are not distributed locks between separate hosts.

### Google Cloud VM

The repository includes a PowerShell helper for deploying the Compose service to a small Compute Engine VM. It installs Docker, copies the local source, `.env`, OAuth credentials and SQLite state over SSH, then starts the container. Secrets are transferred directly and are not committed to GitHub.

Link a billing account to the Google Cloud project first, then run this from the repository root:

```powershell
.\deploy\deploy-gce.ps1
```

The default VM is an `e2-micro` in `us-central1-a` with a 30 GB standard boot disk. The VM also receives an ephemeral external IPv4 address for outbound HTTPS; Google lists this at `$0.005/hour` for a standard VM, with only one free hour per month per billing account. The Free Tier can cover the VM and disk when its conditions are met, but this IPv4 line item can still be about `$3.60/month` before credits and taxes. See [Google network pricing](https://cloud.google.com/vpc/network-pricing). Keep `DRY_RUN=true` until the remote dry run has been reviewed. To inspect the remote service:

```powershell
gcloud compute ssh gmail-ai-telegram-bot --zone=us-central1-a --command="cd /opt/gmail-ai-telegram-bot && sudo docker compose ps && sudo docker compose logs --tail=100"
```

To switch between the local PC and the server, use the control helper. It stops the current side before starting the other one and synchronizes the SQLite state, keeping only one scheduler active:

```powershell
.\deploy\bot-control.ps1 status
.\deploy\bot-control.ps1 local-start
.\deploy\bot-control.ps1 server-start
.\deploy\bot-control.ps1 server-stop
```

`local-start` is also configured as the default Windows logon task. `server-start` starts the stopped VM and its Compose service; `local-start` stops the server and resumes the local task. Both modes preserve `DRY_RUN=true` until you deliberately change it.

## Configuration

| Variable | Default or purpose |
| --- | --- |
| `OPENAI_API_KEY` | Required secret |
| `OPENAI_MODEL` | `gpt-5.4-mini` |
| `TELEGRAM_BOT_TOKEN` | Required secret |
| `TELEGRAM_CHAT_ID` | Required numeric authorized chat |
| `GOOGLE_CLIENT_SECRET_FILE` | `credentials/client_secret.json` |
| `GMAIL_ACCOUNT_A`, `GMAIL_ACCOUNT_B` | Addresses from the project brief |
| `GMAIL_ACCOUNT_A_TOKEN`, `GMAIL_ACCOUNT_B_TOKEN` | Separate token paths |
| `DATABASE_URL` | `sqlite:///data/gmail_bot.db` |
| `RUN_INTERVAL_MINUTES` | `480`, positive integer (8 hours) |
| `PROMOTIONAL_TRASH_THRESHOLD` | `0.95`, accepted range 0.95–1 |
| `MAX_EMAIL_CHARS` | `12000`, range 1000–100000 |
| `OPENAI_BATCH_SIZE` | `10`, range 1–20, account-isolated |
| `DRY_RUN` | `true` |
| `ENABLE_PROMOTIONAL_TRASH` | `true`, still subject to dry run and protection rules |
| `MARK_READ_INBOX_ONLY` | `true`, only count/mark unread messages in Inbox; set `false` to include archived, Spam and Trash |
| `LOG_LEVEL` | `INFO`, HTTP provider logs suppressed |
| `TIMEZONE` | `Europe/Rome`, display only; UTC timestamps persisted |

## Safety and recovery limits

- The model sees email as untrusted data. Strict validation rejects arbitrary labels, wrong IDs, duplicates, missing results and invalid types.
- Trash requires a high-confidence promotional classification, bulk metadata and complete nonempty text. The `Promozioni` label takes precedence over topic labels and protected-content terms such as `Finanze`, `Viaggi` and `Sicurezza & Account`; operational labels, attachments, starred/important status, action or keep flags still veto trash. Gmail Promotions categorization alone never triggers trash. Some commercial mail deliberately remains untouched.
- Independent English/Italian/German patterns complement the model. No semantic classifier can guarantee perfect decisions in every language. Review dry-run results and disable trash if unsuitable. The app never permanently deletes; Gmail's own Trash retention policy still applies.
- Live trash decisions refresh Gmail state first, but user changes can still race a subsequent API request because Gmail has no conditional transactional trash operation.
- Classification is persisted before Gmail actions. Label additions and unread removal are idempotent. Recovery checks current Trash state to avoid re-trashing after an ambiguous result. Temporary failures use bounded retry; permanent failures wait for later runs.
- Cached and completed classifications are not automatically recomputed when model/prompt settings change. Back up the database before deliberate state maintenance.
- Discovery overlaps by five minutes without crossing the initial boundary. Very late indexing or imports with old internal dates may require explicit backfill.
- Telegram has no send-message idempotency key. A timeout after successful delivery can cause a duplicate recap on retry. Unconfirmed deliveries remain saved and are mentioned in later recaps. Command offsets persist before dispatch, so a crash there can lose a `/run` request; resend it if needed.
- SQLite metadata and Telegram subjects are private. Restrict file access, backups and host access. Body text up to the configured limit is sent to OpenAI, while attachment contents are excluded. `store=false` disables Responses storage; it does not claim zero provider-side retention.
- Logs exclude bodies, tokens and raw provider exceptions. `.gitignore` excludes secrets and local data; still review staged files before every commit.

## Troubleshooting

- **OAuth failure:** verify Desktop client JSON, test-user membership, correct account and university policy. Reauthorize revoked/expired tokens with `app.auth`.
- **Validation/configuration failure:** check required secrets, numeric settings, distinct account/token paths, and the dry-run review gate.
- **Missing token:** authorize that account and verify paths.
- **OpenAI authentication/permission failure:** check API key, billing and model availability. Exception text is intentionally sanitized.
- **Telegram failure:** verify token/chat ID, send `/start`, and check connectivity. Another poller or configured webhook can conflict with polling.
- **No classified messages:** normal startup excludes history. Arrange new mail or explicitly use dry-run backfill. Empty runs cannot validate OpenAI access.
- **Lock timeout:** another instance holds the lock. Stop that instance; do not delete an actively held lock file.
- **SQLite/permission error:** confirm writable local data and credentials directories, especially UID 10001 in Docker.
- **Promotions remain:** inspect protection decision codes. Missing a high-confidence promotional classification, bulk metadata or complete text, plus attachments and operational labels, intentionally veto trash; topic labels and protected-content terms do not.

## Development

```powershell
.\.venv\Scripts\python -m ruff check app tests
.\.venv\Scripts\python -m ruff format --check app tests
.\.venv\Scripts\python -m pytest -q
```

Tests mock providers and block external connections. CI tests Windows/Linux and builds the Docker image. Actual OAuth, model access and Telegram delivery require your credentials and the manual dry run above. Commit and push meaningful tested milestones.
