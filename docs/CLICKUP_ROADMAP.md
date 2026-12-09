# ClickUp organization — Gmail AI Telegram Bot

## Recommended hierarchy

- **Space:** Gmail AI Telegram Bot
- **Folders:** Product, Engineering, Operations
- **Lists:** Backlog, In progress, Done, Incidents

## Custom fields

- Priority: Urgent / High / Normal / Low
- Area: Gmail, AI, Telegram, Runtime, Deployment, Security
- Environment: Local, Google Cloud, Both
- Risk: Low / Medium / High

## Current baseline

The production-ready baseline is implemented in the repository. Local execution is the default, Google Cloud is available on demand, dry-run is the safe default, and live execution requires an approved dry run.

## Roadmap

### Backlog

- Add retry classification diagnostics for transient OpenAI and Gmail errors.
- Add a Telegram command to select dry-run or live execution explicitly.
- Add a Telegram command to show the last failed messages and retry them.
- Add historical GitHub backfill for existing mail in account A.
- Add automated monitoring and alerting for service stopped or repeated partial runs.
- Add encrypted secret management for optional Google Cloud deployment.
- Add dashboard for run history, error rate, and label counts.
- Review label taxonomy quarterly and remove unused labels.

### Operations

- Verify Windows lid-close setting keeps the laptop awake when required.
- Review the latest live report after each first production run.
- Keep only one scheduler active when switching between local and Google Cloud.
- Confirm Google Cloud VM remains stopped when not explicitly needed.

## Done

- Two-account Gmail OAuth and token separation.
- Strict OpenAI structured classification with account-specific labels.
- Manual-only operational labels `🔴 Azione richiesta` and `📌 Da conservare`.
- Conservative promotional Trash rules.
- Inbox-only unread marking option (`MARK_READ_INBOX_ONLY=true`).
- GitHub semantic label for account A.
- Telegram `/check` command and command menu.
- Local Windows startup task and local/server switch helper.
- Google Cloud Compute Engine deployment helper.
