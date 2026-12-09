from app.config import Settings
from app.label_rules import filter_labels, is_access_security_notice
from app.models import Classification, Email


def test_security_notice_does_not_inherit_location_or_university_labels():
    account = Settings(_env_file=None).accounts[0]
    email = Email(
        "m1",
        0,
        sender="OpenAI <noreply@example.com>",
        subject="New sign-in to your OpenAI account",
        body="A sign-in was detected from Hallein.",
    )
    labels = filter_labels(
        account,
        email,
        ["Sicurezza & Account", "Salzburg", "Università"],
    )
    assert labels == ["Sicurezza & Account"]


def test_explicit_evidence_allows_multiple_topic_labels():
    account = Settings(_env_file=None).accounts[0]
    email = Email(
        "m1",
        0,
        sender="Travel Office",
        subject="Salzburg train booking invoice",
        body="Your ticket and payment receipt are attached.",
    )
    labels = filter_labels(account, email, ["Salzburg", "Viaggi", "Finanze"])
    assert labels == ["Salzburg", "Viaggi", "Finanze"]


def test_unmatched_semantic_labels_are_removed():
    account = Settings(_env_file=None).accounts[1]
    email = Email("m1", 0, subject="General account access", body="Authentication completed.")
    labels = filter_labels(
        account,
        email,
        ["Università", "Comunicazioni generali"],
    )
    assert labels == []


def test_github_label_requires_direct_github_evidence():
    account = Settings(_env_file=None).accounts[0]
    email = Email("m1", 100, "notifications@github.com", "Pull request opened", "")
    assert filter_labels(account, email, ["GitHub"]) == ["GitHub"]

    unrelated = Email("m2", 100, "alerts@example.com", "New repository", "project update")
    assert filter_labels(account, unrelated, ["GitHub"]) == []


def test_outlier_sender_gets_work_label_even_for_security_notice():
    account = Settings(_env_file=None).accounts[0]
    email = Email(
        "m1",
        0,
        sender="Outlier AI <no-reply@outlier.ai>",
        subject="New sign-in to your account",
        body="A login was detected.",
    )
    assert filter_labels(account, email, ["Sicurezza & Account"]) == [
        "Sicurezza & Account",
        "Lavoro e carriera",
    ]


def test_outlier_rule_uses_sender_domain_not_display_name():
    account = Settings(_env_file=None).accounts[0]
    subdomain = Email("m1", 0, sender="updates@mail.outlier.ai", subject="Project update")
    imitation = Email("m2", 0, sender="Outlier AI <noreply@example.com>")
    assert filter_labels(account, subdomain, []) == ["Lavoro e carriera"]
    assert filter_labels(account, imitation, []) == []


def test_outlier_rule_applies_to_university_account_without_relabeling_other_jobs():
    account = Settings(_env_file=None).accounts[1]
    outlier = Email("m1", 0, sender="Outlier AI <no-reply@outlier.ai>")
    other_job = Email("m2", 0, sender="Recruiter <jobs@example.com>", subject="Job opening")
    assert filter_labels(account, outlier, []) == ["Lavoro e carriera"]
    assert filter_labels(account, other_job, ["Lavoro e carriera"]) == []


def test_access_security_notice_detection():
    email = Email("m1", 0, subject="New sign-in to your account")
    result = Classification(
        message_id="m1",
        labels=["Sicurezza & Account"],
        action_required=False,
        keep=True,
        promotional=False,
        promotional_confidence=0,
        protected_content=True,
        summary="Sign-in",
        reasoning_summary="Access notice",
    )
    assert is_access_security_notice(email, result)
