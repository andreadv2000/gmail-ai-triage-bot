from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from app.config import ACTION_LABEL, KEEP_LABEL


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    labels: list[str]
    action_required: bool
    keep: bool
    promotional: bool
    promotional_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    protected_content: bool
    summary: str = Field(max_length=300)
    reasoning_summary: str = Field(max_length=300)

    def validate_for(self, allowed: tuple[str, ...], message_id: str) -> "Classification":
        if self.message_id != message_id or not set(self.labels) <= set(allowed):
            raise ValueError("Classification contains an invalid message ID or label")
        if len(self.labels) != len(set(self.labels)):
            raise ValueError("Duplicate labels")
        return self

    @property
    def applied_labels(self) -> list[str]:
        """Labels the bot is allowed to add automatically in Gmail.

        Operational flags stay separate so the user can add those labels
        manually after reviewing the Telegram recap.
        """
        return list(self.labels)

    @property
    def manual_labels(self) -> list[str]:
        """Operational labels suggested for manual user review."""
        return ([ACTION_LABEL] if self.action_required else []) + (
            [KEEP_LABEL] if self.keep else []
        )


@dataclass
class Email:
    id: str
    internal_date: int
    sender: str = ""
    recipient: str = ""
    subject: str = ""
    body: str = ""
    label_ids: list[str] = field(default_factory=list)
    has_attachments: bool = False
    truncated: bool = False
    bulk: bool = False


@dataclass
class AccountStats:
    account: str
    new: int = 0
    classified: int = 0
    action: int = 0
    keep: int = 0
    trashed: int = 0
    marked_read: int = 0
    security_trashed: int = 0
    errors: int = 0
    important: list[dict] = field(default_factory=list)
