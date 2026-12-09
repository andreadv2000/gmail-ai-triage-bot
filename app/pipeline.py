import json
import logging
import time
import uuid
from dataclasses import asdict

from filelock import FileLock
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

from app.config import Settings
from app.database import Database
from app.label_rules import is_access_security_notice, sanitize_classification
from app.models import AccountStats, Classification, Email
from app.reporting import format_report
from app.safety import evaluate_trash, is_important
from app.utils import transient_google

log = logging.getLogger(__name__)
GMAIL_STAGES = {
    "authorization",
    "discovery",
    "fetch",
    "apply",
    "security_cleanup",
    "list_unread",
    "mark_read",
}


def is_gmail_access_failure(error: Exception, stage: str) -> bool:
    if stage not in GMAIL_STAGES:
        return False
    if isinstance(error, RefreshError):
        return not error.retryable
    if isinstance(error, HttpError):
        return error.resp.status in {401, 403} and not transient_google(error)
    return stage == "authorization" and isinstance(
        error, (FileNotFoundError, PermissionError, ValueError)
    )


class Pipeline:
    def __init__(self, settings: Settings, db: Database, gmail_factory, classifier, telegram):
        self.settings = settings
        self.db = db
        self.gmail_factory = gmail_factory
        self.classifier = classifier
        self.telegram = telegram

    def run(
        self,
        *,
        dry_run: bool | None = None,
        account_id: str | None = None,
        backfill_days: int | None = None,
    ) -> str:
        dry = self.settings.dry_run if dry_run is None else dry_run
        if not dry and not self.db.get_setting("live_approved", False):
            raise ValueError("Live mode requires a reviewed, successful two-account dry run")
        with FileLock(str(self.settings.database_path.resolve()) + ".lock", timeout=0):
            return self._run(dry, account_id, backfill_days)

    def _run(self, dry: bool, account_id, backfill_days) -> str:
        started = time.time()
        run_id = uuid.uuid4().hex[:12]
        self.db.execute(
            "UPDATE runs SET status='interrupted', ended_at=? WHERE status='running'", (started,)
        )
        self.db.execute(
            "INSERT INTO runs(id,started_at,dry_run,status) VALUES (?,?,?,'running')",
            (run_id, started, int(dry)),
        )
        self._access_failures = set()
        stats = []
        for account in self.settings.accounts:
            if account_id and account.id != account_id:
                continue
            stat = AccountStats(account.email)
            stats.append(stat)
            client = None
            try:
                checkpoint = self.db.ensure_account(account, started)
                try:
                    client = self.gmail_factory(account)
                except Exception as error:
                    self._error(run_id, account.id, None, "authorization", error, stat)
                    continue
                since = started - backfill_days * 86400 if backfill_days else checkpoint
                discovered_ok = True
                selected_ids = set() if backfill_days else None
                try:
                    # Small overlap tolerates boundary rounding and indexing lag; IDs deduplicate.
                    initial = self.db.get_setting(f"initial_checkpoint:{account.id}", started)
                    lower = int(since) if backfill_days else max(int(initial), int(since) - 300)
                    query = f"after:{lower} before:{int(started) + 1} -in:sent -in:drafts"
                    ids = client.list_ids(query)
                    selected_ids = set(ids) if backfill_days else None
                    for message_id in ids:
                        stat.new += self.db.discover(account.id, message_id)
                except Exception as error:
                    discovered_ok = False
                    self._error(run_id, account.id, None, "discovery", error, stat)
                self._process_pending(account, client, run_id, stat, dry, selected_ids)
                self._cleanup_security_notices(account, client, run_id, stat, dry)
                # Unread removal runs independently for mail past the one-week cutoff,
                # including old mail and failed classifications.
                try:
                    unread = client.unread_ids(
                        before=started - 7 * 86400,
                        inbox_only=self.settings.mark_read_inbox_only,
                    )
                    for offset in range(0, len(unread), 1000):
                        chunk = unread[offset : offset + 1000]
                        try:
                            if not dry:
                                client.mark_read(chunk)
                            stat.marked_read += len(chunk)
                        except Exception as error:
                            self._error(run_id, account.id, None, "mark_read", error, stat)
                except Exception as error:
                    self._error(run_id, account.id, None, "list_unread", error, stat)
                if discovered_ok and not stat.errors and not backfill_days:
                    self.db.checkpoint(account.id, started)
            except Exception as error:
                self._error(run_id, account.id, None, "account", error, stat)
            finally:
                if client:
                    try:
                        client.close()
                    except Exception as error:
                        self._error(run_id, account.id, None, "close", error, stat)
                    if account.id not in self._access_failures:
                        key = f"gmail_access_alert:{account.id}"
                        if self.db.get_setting(key, False):
                            self.db.set_setting(key, False)
                self.db.execute(
                    "INSERT INTO run_account_stats VALUES (?,?,?)",
                    (run_id, account.id, json.dumps(asdict(stat), ensure_ascii=False)),
                )
        ended = time.time()
        pending_reports = self.db.execute(
            "SELECT COUNT(*) FROM runs WHERE report_sent=0 AND id!=?", (run_id,)
        ).fetchone()[0]
        recap = format_report(
            stats, started, ended, dry, self.settings.timezone, run_id, pending_reports
        )
        if backfill_days:
            recap = recap.replace("Gmail Report", f"Gmail Backfill ({backfill_days} days)")
        # Save the recap before attempting delivery. /last can return it after network failure.
        self.db.execute("UPDATE runs SET recap=? WHERE id=?", (recap, run_id))
        status = "success" if not any(s.errors for s in stats) else "partial"
        try:
            self.telegram.send(recap)
            self.db.execute("UPDATE runs SET report_sent=1 WHERE id=?", (run_id,))
        except Exception as error:
            self.db.error(run_id, None, None, "telegram", error)
            status = "partial"
            recap += "\nTelegram delivery was not confirmed; report saved locally."
            log.error("run=%s stage=telegram error=%s", run_id, type(error).__name__)
        self.db.execute(
            "UPDATE runs SET ended_at=?,status=?,recap=? WHERE id=?",
            (time.time(), status, recap, run_id),
        )
        if (
            dry
            and status == "success"
            and not account_id
            and not backfill_days
            and all(stat.classified > 0 for stat in stats)
        ):
            self.db.set_setting("successful_dry_run", run_id)
        log.info(
            "run=%s status=%s dry_run=%s elapsed=%.1f", run_id, status, dry, time.time() - started
        )
        return recap

    def _error(self, run_id, account_id, message_id, stage, error, stat):
        stat.errors += 1
        self.db.error(run_id, account_id, message_id, stage, error)
        log.error(
            "run=%s account=%s message=%s stage=%s error=%s",
            run_id,
            account_id,
            message_id or "-",
            stage,
            type(error).__name__,
        )
        if account_id and is_gmail_access_failure(error, stage):
            self._access_failures.add(account_id)
            self._notify_access_loss(run_id, account_id)

    def _notify_access_loss(self, run_id: str, account_id: str):
        key = f"gmail_access_alert:{account_id}"
        if self.db.get_setting(key, False):
            return
        account = next(account for account in self.settings.accounts if account.id == account_id)
        message = (
            "⚠️ Accesso Gmail non disponibile\n"
            f"Casella: {account.email}\n"
            "Il bot non riesce a leggere questa casella. Controlla l'autorizzazione "
            "Google e, se necessario, riautorizza il bot."
        )
        try:
            self.telegram.send(message)
            self.db.set_setting(key, True)
        except Exception as error:
            self.db.error(run_id, account_id, None, "access_alert", error)
            log.error(
                "run=%s account=%s stage=access_alert error=%s",
                run_id,
                account_id,
                type(error).__name__,
            )

    def _process_pending(self, account, client, run_id, stat, dry, selected_ids):
        rows = self.db.pending(account.id)
        if selected_ids is not None:
            rows = [row for row in rows if row["message_id"] in selected_ids]
        size = self.settings.openai_batch_size
        for offset in range(0, len(rows), size):
            emails, cached = {}, {}
            for row in rows[offset : offset + size]:
                message_id = row["message_id"]
                try:
                    email = client.get(message_id)
                    if set(email.label_ids) & {"TRASH", "SPAM", "SENT", "DRAFT"}:
                        if not dry:
                            self.db.update_message(
                                account.id,
                                message_id,
                                classification_status="complete",
                                processed_at=time.time(),
                            )
                        continue
                    emails[message_id] = email
                    if row["classification_json"]:
                        cached_result = Classification.model_validate_json(
                            row["classification_json"]
                        ).validate_for(account.labels, message_id)
                        cached_result = sanitize_classification(account, email, cached_result)
                        if cached_result.model_dump_json() != row["classification_json"]:
                            self.db.classified(account.id, email, cached_result)
                        cached[message_id] = cached_result
                except HttpError as error:
                    if error.resp.status == 404:
                        self.db.update_message(
                            account.id,
                            message_id,
                            classification_status="complete",
                            last_error="message_no_longer_exists",
                        )
                    else:
                        self._error(run_id, account.id, message_id, "fetch", error, stat)
                except Exception as error:
                    emails.pop(message_id, None)
                    self._error(run_id, account.id, message_id, "fetch", error, stat)
            needed = [email for mid, email in emails.items() if mid not in cached]
            if needed:
                try:
                    classified = self.classifier.classify(account, needed)
                    for mid, value in classified.items():
                        self.db.classified(account.id, emails[mid], value)
                    cached.update(classified)
                except Exception as batch_error:
                    # Isolate bad content/results. Permanent API errors wait for a later run.
                    if len(needed) > 1 and isinstance(batch_error, ValueError):
                        for email in needed:
                            try:
                                value = self.classifier.classify(account, [email])[email.id]
                                self.db.classified(account.id, email, value)
                                cached[email.id] = value
                            except Exception as error:
                                self._error(run_id, account.id, email.id, "classify", error, stat)
                    else:
                        for email in needed:
                            self._error(run_id, account.id, email.id, "classify", batch_error, stat)
            for message_id, result in cached.items():
                try:
                    self._apply(account, client, emails[message_id], result, stat, dry, run_id)
                except Exception as error:
                    self._error(run_id, account.id, message_id, "apply", error, stat)

    def _cleanup_security_notices(self, account, client, run_id, stat, dry):
        cutoff_ms = (time.time() - 7 * 86400) * 1000
        for row in self.db.security_cleanup_candidates(account.id, cutoff_ms):
            message_id = row["message_id"]
            try:
                result = Classification.model_validate_json(row["classification_json"])
                candidate = Email(
                    message_id,
                    row["gmail_internal_date"],
                    subject=row["subject"] or "",
                )
                if not is_access_security_notice(candidate, result):
                    continue
                current = client.get(message_id)
                if (
                    current.internal_date >= cutoff_ms
                    or "INBOX" not in current.label_ids
                    or not is_access_security_notice(current, result)
                ):
                    continue
                if not dry:
                    client.trash(message_id)
                    self.db.update_message(account.id, message_id, trashed=1)
                stat.security_trashed += 1
            except HttpError as error:
                if error.resp.status != 404:
                    self._error(run_id, account.id, message_id, "security_cleanup", error, stat)
            except Exception as error:
                self._error(run_id, account.id, message_id, "security_cleanup", error, stat)

    def _apply(self, account, client, email, result, stat, dry, run_id):
        row = self.db.message(account.id, email.id)
        if not dry and not row["labels_applied"]:
            client.apply_labels(email.id, result.applied_labels)
            self.db.update_message(account.id, email.id, labels_applied=1)
        if not row["promotion_checked"]:
            # Refresh before a live decision: user-added keep/starred labels must veto trash.
            current = email if dry else client.get(email.id)
            existing = {
                name
                for name, label_id in client.labels(refresh=not dry).items()
                if label_id in current.label_ids
            }
            decision = evaluate_trash(
                current, result, existing, self.settings.promotional_trash_threshold
            )
            trash = decision.allowed and self.settings.enable_promotional_trash
            if trash and not row["trashed"]:
                if not dry:
                    client.trash(email.id)
                    self.db.update_message(account.id, email.id, trashed=1)
                stat.trashed += 1
            if not dry:
                self.db.update_message(account.id, email.id, promotion_checked=1)
            log.info(
                "run=%s account=%s message=%s promotion=%s trash=%s dry_run=%s",
                run_id,
                account.id,
                email.id,
                decision.reason,
                trash,
                dry,
            )
        # Gmail internalDate is milliseconds since the epoch.
        cutoff = (time.time() - 7 * 86400) * 1000
        should_trash_security = (
            email.internal_date < cutoff
            and "INBOX" in email.label_ids
            and is_access_security_notice(email, result)
        )
        if should_trash_security:
            if not dry:
                client.trash(email.id)
                self.db.update_message(account.id, email.id, trashed=1)
            stat.security_trashed += 1
            log.info(
                "run=%s account=%s message=%s security_trashed=true dry_run=%s",
                run_id,
                account.id,
                email.id,
                dry,
            )
        if not dry:
            self.db.update_message(
                account.id,
                email.id,
                classification_status="complete",
                processed_at=time.time(),
                last_error=None,
            )
        stat.classified += 1
        stat.action += result.action_required
        stat.keep += result.keep
        if is_important(result):
            stat.important.append(
                {
                    "sender": email.sender,
                    "subject": email.subject,
                    "labels": result.applied_labels,
                    "manual_labels": result.manual_labels,
                    "action": result.action_required,
                    "keep": result.keep,
                }
            )
        log.info(
            "run=%s account=%s message=%s classified=true labels=%s",
            run_id,
            account.id,
            email.id,
            result.applied_labels,
        )
