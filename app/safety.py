"""Vetoes and precedence rules for model-proposed promotional cleanup."""

from dataclasses import dataclass

from app.config import ACTION_LABEL, KEEP_LABEL, LABELS_B
from app.models import Classification, Email

PROTECTED_LABELS = {
    "Salzburg",
    "Viaggi",
    "Finanze",
    "Sicurezza & Account",
    "Lavoro e carriera",
    *LABELS_B,
    ACTION_LABEL,
    KEEP_LABEL,
}
OPERATIONAL_LABELS = {ACTION_LABEL, KEEP_LABEL}


@dataclass(frozen=True)
class TrashDecision:
    allowed: bool
    reason: str


def evaluate_trash(
    email: Email, result: Classification, existing_labels: set[str], threshold: float = 0.95
) -> TrashDecision:
    if not result.promotional or result.promotional_confidence < max(0.95, threshold):
        return TrashDecision(False, "not_high_confidence_promotion")
    if result.action_required or result.keep:
        return TrashDecision(False, "protected_classification")
    # Semantic labels can coexist with a high-confidence promotion. Only the
    # two operational labels remain a user veto when already present in Gmail.
    if existing_labels & OPERATIONAL_LABELS:
        return TrashDecision(False, "protected_label")
    if email.has_attachments or email.truncated or not email.body.strip():
        return TrashDecision(False, "incomplete_content_or_attachment")
    if set(email.label_ids) & {"STARRED", "IMPORTANT", "SENT", "DRAFT", "TRASH", "SPAM"}:
        return TrashDecision(False, "protected_gmail_state")
    # Require bulk metadata in addition to semantic confidence to protect personal messages.
    if not email.bulk:
        return TrashDecision(False, "not_identified_as_bulk_mail")
    return TrashDecision(True, "exclusively_promotional")


def is_important(result: Classification) -> bool:
    return bool(
        result.action_required
        or result.keep
        or result.protected_content
        or set(result.labels) & PROTECTED_LABELS
    )
