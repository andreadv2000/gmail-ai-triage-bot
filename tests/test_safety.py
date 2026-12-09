import pytest

from app.models import Classification, Email
from app.safety import evaluate_trash


def promo(**changes):
    raw = dict(
        message_id="m1",
        labels=["Promozioni"],
        action_required=False,
        keep=False,
        promotional=True,
        promotional_confidence=0.99,
        protected_content=False,
        summary="Sale",
        reasoning_summary="Sale",
    )
    raw.update(changes)
    return Classification(**raw)


@pytest.mark.parametrize(
    "subject",
    [
        "Invoice 202700516 Fachhochschule Salzburg GmbH",
        "Recruiting Day Engineering – 22 settembre 2026",
        "New device login detected",
        "Train booking confirmation",
        "Dormitory payment reminder",
        "Erasmus Learning Agreement",
        "Your employment contract",
        "Your university exam registration",
    ],
)
def test_promotional_label_takes_precedence_over_topic_protection(subject):
    email = Email("m1", 0, subject=subject, body="Special offer", bulk=True)
    assert evaluate_trash(email, promo(protected_content=True), set()).allowed


@pytest.mark.parametrize(
    "subject",
    [
        "50% OFF TODAY ONLY",
        "Summer sale – shop now",
        "Exclusive discount coupon",
        "New products this week – buy now",
    ],
)
def test_commercial_examples_can_be_trashed(subject):
    email = Email("m1", 0, subject=subject, body="Shop our sale now", bulk=True)
    assert evaluate_trash(email, promo(), set()).allowed


@pytest.mark.parametrize(
    "changes",
    [
        {"action_required": True},
        {"keep": True},
        {"promotional": False},
        {"promotional_confidence": 0.94},
    ],
)
def test_classification_veto(changes):
    assert not evaluate_trash(
        Email("m1", 0, body="Sale", bulk=True), promo(**changes), set()
    ).allowed


@pytest.mark.parametrize("label", ["Finanze", "Viaggi", "Sicurezza & Account"])
def test_semantic_labels_do_not_block_promotional_trash(label):
    result = promo(labels=["Promozioni", label], protected_content=True)
    email = Email("m1", 0, body="Sale", bulk=True)
    assert evaluate_trash(email, result, {label}).allowed


@pytest.mark.parametrize(
    "changes",
    [
        {"has_attachments": True},
        {"truncated": True},
        {"bulk": False},
        {"label_ids": ["IMPORTANT"]},
        {"body": ""},
    ],
)
def test_incomplete_or_personal_content_veto(changes):
    email = Email("m1", 0, body="Sale", bulk=True)
    for key, value in changes.items():
        setattr(email, key, value)
    assert not evaluate_trash(email, promo(), set()).allowed


def test_existing_keep_label_veto():
    assert not evaluate_trash(
        Email("m1", 0, body="Sale", bulk=True), promo(), {"📌 Da conservare"}
    ).allowed
