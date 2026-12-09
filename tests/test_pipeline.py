import time
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from filelock import FileLock, Timeout
from google.auth.exceptions import RefreshError

from app.config import Settings
from app.database import Database
from app.models import Classification, Email
from app.pipeline import Pipeline


class FakeGmail:
    def __init__(self):
        self.emails = {"m1": Email("m1", 100000, subject="Sale", body="Shop now", bulk=True)}
        self.unread = ["m1", "old"]
        self.applied = []
        self.trashed = []
        self.read = []
        self.unread_before = []
        self.fail_apply = False

    def list_ids(self, query):
        return list(self.emails)

    def get(self, message_id):
        return replace(self.emails[message_id])

    def labels(self, refresh=False):
        return {}

    def apply_labels(self, message_id, names):
        if self.fail_apply:
            raise ConnectionError("private metadata must never reach errors table")
        self.applied.append((message_id, names))

    def trash(self, message_id):
        self.trashed.append(message_id)
        self.emails[message_id].label_ids = ["TRASH"]

    def unread_ids(self, before=None, inbox_only=False):
        self.unread_before.append(before)
        return list(self.unread)

    def mark_read(self, ids):
        self.read.extend(ids)
        self.unread = [mid for mid in self.unread if mid not in ids]

    def close(self):
        pass


class FakeClassifier:
    def __init__(self):
        self.calls = []
        self.fail = False

    def classify(self, account, emails):
        self.calls.extend((account.id, email.id) for email in emails)
        if self.fail:
            raise ValueError("bad model result")
        return {
            email.id: Classification(
                message_id=email.id,
                labels=[],
                action_required=False,
                keep=False,
                promotional=True,
                promotional_confidence=0.99,
                protected_content=False,
                summary="Sale",
                reasoning_summary="Sale",
            )
            for email in emails
        }


@pytest.fixture
def setup(tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'test.db'}")
    db = Database(settings.database_path)
    clients = {a.id: FakeGmail() for a in settings.accounts}
    classifier = FakeClassifier()
    telegram = MagicMock()
    pipeline = Pipeline(settings, db, lambda a: clients[a.id], classifier, telegram)
    yield pipeline, clients, classifier, telegram
    pipeline.db.close()


def approve(pipeline):
    pipeline.db.set_setting("live_approved", True)


def test_dry_run_then_live_reuses_classification(setup):
    pipeline, clients, classifier, telegram = setup
    recap = pipeline.run()
    assert "DRY RUN" in recap
    assert len(classifier.calls) == 2
    for client in clients.values():
        assert not client.applied and not client.trashed and not client.read
    approve(pipeline)
    pipeline.run(dry_run=False)
    for client in clients.values():
        assert client.trashed == ["m1"]
        assert client.read == ["m1", "old"]
    assert len(classifier.calls) == 2
    pipeline.run(dry_run=False)
    assert len(classifier.calls) == 2
    assert telegram.send.call_count == 3


def test_live_applies_semantic_labels_only(setup):
    pipeline, clients, _, _ = setup

    def classify(account, emails):
        return {
            email.id: Classification(
                message_id=email.id,
                labels=[account.labels[0]],
                action_required=True,
                keep=True,
                promotional=False,
                promotional_confidence=0.01,
                protected_content=True,
                summary="Important",
                reasoning_summary="Needs manual review",
            )
            for email in emails
        }

    pipeline.classifier.classify = classify
    approve(pipeline)
    pipeline.run(dry_run=False)

    for account in pipeline.settings.accounts:
        assert clients[account.id].applied == [("m1", [account.labels[0]])]


@pytest.mark.parametrize("age_days, should_trash", [(8, True), (6, False)])
def test_access_security_notice_age_threshold(setup, age_days, should_trash):
    pipeline, clients, _, _ = setup
    client = clients["account_a"]
    client.emails["security"] = Email(
        "security",
        int((time.time() - age_days * 86400) * 1000),
        subject="New sign-in to your account",
        body="We detected a new login and authentication access.",
        label_ids=["INBOX"],
    )

    def classify(account, emails):
        result = {}
        for email in emails:
            security = email.id == "security"
            result[email.id] = Classification(
                message_id=email.id,
                labels=["Sicurezza & Account"] if security else [],
                action_required=False,
                keep=False,
                promotional=not security,
                promotional_confidence=0.99 if not security else 0.01,
                protected_content=security,
                summary="Security notice" if security else "Sale",
                reasoning_summary="Access notification" if security else "Sale",
            )
        return result

    pipeline.classifier.classify = classify
    approve(pipeline)
    recap = pipeline.run(dry_run=False, account_id="account_a")

    assert ("security" in client.trashed) is should_trash
    assert f"Security notices trashed: {int(should_trash)}" in recap
    assert pipeline.db.message("account_a", "security")["trashed"] == int(should_trash)


def test_security_notice_is_revisited_after_seven_days(setup, monkeypatch):
    pipeline, clients, classifier, _ = setup
    client = clients["account_a"]
    now = time.time()
    client.emails["security"] = Email(
        "security",
        int((now - 6 * 86400) * 1000),
        subject="New sign-in to your account",
        body="We detected a new login.",
        label_ids=["INBOX"],
    )

    def classify(account, emails):
        return {
            email.id: Classification(
                message_id=email.id,
                labels=["Sicurezza & Account"] if email.id == "security" else [],
                action_required=False,
                keep=False,
                promotional=False,
                promotional_confidence=0,
                protected_content=email.id == "security",
                summary="Access notification",
                reasoning_summary="Access notification",
            )
            for email in emails
        }

    classifier.classify = classify
    approve(pipeline)
    pipeline.run(dry_run=False, account_id="account_a")
    assert "security" not in client.trashed
    assert pipeline.db.message("account_a", "security")["classification_status"] == "complete"

    monkeypatch.setattr("app.pipeline.time.time", lambda: now + 2 * 86400)
    recap = pipeline.run(dry_run=False, account_id="account_a")
    assert client.trashed == ["security"]
    assert "Security notices trashed: 1" in recap


def test_partial_failure_resumes_without_reclassification_after_restart(setup):
    pipeline, clients, classifier, _ = setup
    approve(pipeline)
    clients["account_a"].fail_apply = True
    pipeline.run(dry_run=False)
    assert clients["account_b"].trashed == ["m1"]
    assert clients["account_a"].read == ["m1", "old"]
    assert pipeline.db.message("account_a", "m1")["classification_status"] == "failed"
    pipeline.db.close()
    pipeline.db = Database(pipeline.settings.database_path)
    clients["account_a"].fail_apply = False
    pipeline.run(dry_run=False)
    assert len(classifier.calls) == 2
    assert clients["account_a"].trashed == ["m1"]
    errors = pipeline.db.execute("SELECT error_type FROM errors").fetchall()
    assert [row[0] for row in errors] == ["ConnectionError"]


def test_failed_classification_retried_and_unread_still_removed(setup):
    pipeline, clients, classifier, _ = setup
    approve(pipeline)
    classifier.fail = True
    pipeline.run(dry_run=False)
    assert all(client.read == ["m1", "old"] for client in clients.values())
    classifier.fail = False
    pipeline.run(dry_run=False)
    assert len(classifier.calls) == 4
    assert all(client.trashed == ["m1"] for client in clients.values())


def test_telegram_failure_retains_recap_and_prevents_dry_run_approval(setup):
    pipeline, _, _, telegram = setup
    telegram.send.side_effect = ConnectionError()
    pipeline.run()
    assert pipeline.db.latest_run()["recap"]
    assert pipeline.db.latest_run()["report_sent"] == 0
    assert not pipeline.db.get_setting("successful_dry_run")
    telegram.send.side_effect = None
    assert "Previous reports not confirmed delivered: 1" in pipeline.run()


def test_overlap_lock_and_live_gate(setup):
    pipeline, _, _, _ = setup
    with pytest.raises(ValueError):
        pipeline.run(dry_run=False)
    with FileLock(str(pipeline.settings.database_path.resolve()) + ".lock"):
        with pytest.raises(Timeout):
            pipeline.run()


def test_failing_account_does_not_abort_other_account(setup):
    pipeline, clients, _, _ = setup

    def factory(account):
        if account.id == "account_a":
            raise ValueError("OAuth")
        return clients[account.id]

    pipeline.gmail_factory = factory
    recap = pipeline.run()
    assert "Classified: 1" in recap
    assert pipeline.db.latest_run()["status"] == "partial"


def test_gmail_access_alert_is_sent_once_per_outage(setup):
    pipeline, clients, _, telegram = setup
    failing = {"account_a": True}

    def factory(account):
        if failing.get(account.id):
            raise RefreshError("invalid_grant")
        return clients[account.id]

    pipeline.gmail_factory = factory
    pipeline.run()
    alerts = [
        call.args[0]
        for call in telegram.send.call_args_list
        if "Accesso Gmail non disponibile" in call.args[0]
    ]
    assert len(alerts) == 1
    assert pipeline.settings.accounts[0].email in alerts[0]
    assert pipeline.db.get_setting("gmail_access_alert:account_a") is True

    pipeline.run()
    assert (
        sum(
            "Accesso Gmail non disponibile" in call.args[0] for call in telegram.send.call_args_list
        )
        == 1
    )

    failing["account_a"] = False
    pipeline.run()
    assert pipeline.db.get_setting("gmail_access_alert:account_a") is False

    failing["account_a"] = True
    pipeline.run()
    assert (
        sum(
            "Accesso Gmail non disponibile" in call.args[0] for call in telegram.send.call_args_list
        )
        == 2
    )


def test_access_alert_retries_delivery_but_ignores_transient_refresh_errors(setup):
    pipeline, clients, _, telegram = setup
    retryable = {"value": True}
    alert_delivery_fails = {"value": True}

    def factory(account):
        if account.id == "account_a":
            raise RefreshError(
                "temporary" if retryable["value"] else "invalid_grant",
                retryable=retryable["value"],
            )
        return clients[account.id]

    def send(message):
        if "Accesso Gmail non disponibile" in message and alert_delivery_fails["value"]:
            raise ConnectionError("Telegram unavailable")

    pipeline.gmail_factory = factory
    telegram.send.side_effect = send
    pipeline.run()
    assert pipeline.db.get_setting("gmail_access_alert:account_a", False) is False
    assert telegram.send.call_count == 1  # Only the routine recap for a transient failure.

    retryable["value"] = False
    pipeline.run()
    assert pipeline.db.get_setting("gmail_access_alert:account_a", False) is False
    alert_errors = pipeline.db.execute(
        "SELECT COUNT(*) FROM errors WHERE stage='access_alert'"
    ).fetchone()[0]
    assert alert_errors == 1

    alert_delivery_fails["value"] = False
    pipeline.run()
    assert pipeline.db.get_setting("gmail_access_alert:account_a") is True


def test_initial_boundary_and_no_automatic_historical_backfill(setup, monkeypatch):
    pipeline, clients, _, _ = setup
    monkeypatch.setattr("app.pipeline.time.time", lambda: 1000.0)
    captured = []
    for client in clients.values():
        client.list_ids = lambda query: captured.append(query) or []
    pipeline.run()
    assert all("after:1000 " in query for query in captured)
    assert all(client.unread_before == [1000.0 - 7 * 86400] for client in clients.values())
    assert not pipeline.db.get_setting("successful_dry_run")
    captured.clear()
    monkeypatch.setattr("app.pipeline.time.time", lambda: 1100.0)
    pipeline.run()
    assert all("after:1000 " in query for query in captured)
    assert all(
        client.unread_before == [1000.0 - 7 * 86400, 1100.0 - 7 * 86400]
        for client in clients.values()
    )


def test_crash_after_remote_trash_does_not_trash_twice(setup):
    pipeline, clients, classifier, _ = setup
    approve(pipeline)
    client = clients["account_a"]
    original_trash = client.trash

    def ambiguous_trash(message_id):
        original_trash(message_id)
        raise ConnectionError("Response lost after server applied trash")

    client.trash = ambiguous_trash
    pipeline.run(dry_run=False)
    pipeline.run(dry_run=False)
    assert client.trashed == ["m1"]
    assert len(classifier.calls) == 2
    assert pipeline.db.message("account_a", "m1")["classification_status"] == "complete"


def test_batch_validation_failure_isolated_per_message(setup):
    pipeline, clients, classifier, _ = setup
    clients["account_a"].emails["bad"] = Email("bad", 100000, body="unparseable")
    original = classifier.classify

    def selective(account, emails):
        if any(email.id == "bad" for email in emails):
            raise ValueError("invalid result")
        return original(account, emails)

    classifier.classify = selective
    approve(pipeline)
    pipeline.run(dry_run=False)
    assert clients["account_a"].trashed == ["m1"]
    assert pipeline.db.message("account_a", "bad")["classification_status"] == "failed"


def test_unread_chunks_and_backfill_account_isolation(setup):
    pipeline, clients, _, _ = setup
    client = clients["account_a"]
    client.unread = [str(i) for i in range(2001)]
    original = client.mark_read
    chunks = []

    def mark(ids):
        chunks.append(len(ids))
        original(ids)

    client.mark_read = mark
    approve(pipeline)
    pipeline.run(dry_run=False, account_id="account_a", backfill_days=7)
    assert chunks == [1000, 1000, 1]
    assert not clients["account_b"].read


def test_user_keep_label_added_before_live_decision_vetoes_trash(setup):
    pipeline, clients, _, _ = setup
    client = clients["account_a"]

    def apply(message_id, names):
        client.emails[message_id].label_ids.append("keep-id")

    client.apply_labels = apply
    client.labels = lambda refresh=False: {"📌 Da conservare": "keep-id"}
    approve(pipeline)
    pipeline.run(dry_run=False)
    assert not client.trashed


def test_close_error_does_not_prevent_other_account(setup):
    pipeline, clients, _, _ = setup
    clients["account_a"].close = MagicMock(side_effect=ConnectionError())
    pipeline.run()
    assert pipeline.db.message("account_b", "m1")["classification_json"]
