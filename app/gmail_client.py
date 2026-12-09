import base64
import re
from email.message import Message

from bs4 import BeautifulSoup
from googleapiclient.errors import HttpError

from app.models import Email
from app.utils import execute


def parse_email(raw: dict, max_chars: int) -> Email:
    payload = raw.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    plain, html = [], []
    attachments = False
    incomplete = False

    def walk(part):
        nonlocal attachments, incomplete
        mime = part.get("mimeType", "")
        part_headers = {h["name"].lower(): h["value"] for h in part.get("headers", [])}
        disposition = part_headers.get("content-disposition", "").lower()
        if part.get("filename") or disposition.startswith("attachment"):
            attachments = True
            return
        if mime == "message/rfc822":
            attachments = True
            return
        for child in part.get("parts", []):
            walk(child)
        if mime not in ("text/plain", "text/html"):
            if not part.get("parts") and part.get("body"):
                # Non-text content cannot be inspected safely without reading attachments.
                attachments = True
            return
        body = part.get("body", {})
        if body.get("attachmentId"):
            incomplete = True
            return
        data = body.get("data", "")
        meta = Message()
        meta["content-type"] = part_headers.get("content-type", mime)
        charset = meta.get_content_charset() or "utf-8"
        try:
            decoded = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
            value = decoded.decode(charset, errors="replace")
        except (ValueError, LookupError):
            incomplete = True
            return
        (plain if mime == "text/plain" else html).append(value)

    walk(payload)
    if plain:
        body = "\n".join(plain)
    else:
        soup = BeautifulSoup("\n".join(html), "html.parser")
        for element in soup(["script", "style", "head", "noscript"]):
            element.decompose()
        body = soup.get_text("\n", strip=True)
    # Omitted text makes automatic trash ineligible, even if classification is confident.
    trimmed = re.split(
        r"(?im)^\s*(?:On .+ wrote:|Il .+ ha scritto:|>+|-----Original Message)", body
    )[0]
    truncated = (
        incomplete
        or trimmed != body
        or len(trimmed) > max_chars
        or "\ufffd" in body
        or len(headers.get("subject", "")) > 1000
        or len(headers.get("from", "")) > 500
        or len(headers.get("to", "")) > 500
    )
    return Email(
        id=raw["id"],
        internal_date=int(raw.get("internalDate", 0)),
        sender=headers.get("from", "")[:500],
        recipient=headers.get("to", "")[:500],
        subject=headers.get("subject", "")[:1000],
        body=trimmed[:max_chars],
        label_ids=raw.get("labelIds", []),
        has_attachments=attachments,
        truncated=truncated,
        bulk=bool(
            headers.get("list-unsubscribe")
            or headers.get("list-id")
            or headers.get("precedence", "").lower() in {"bulk", "list"}
        ),
    )


class GmailClient:
    def __init__(self, service, max_chars=12000):
        self.service = service
        self.max_chars = max_chars
        self._labels = None

    def list_ids(self, query: str, include_spam_trash: bool = False) -> list[str]:
        ids = []
        token = None
        while True:
            result = execute(
                self.service.users()
                .messages()
                .list(
                    userId="me",
                    q=query,
                    maxResults=500,
                    pageToken=token,
                    includeSpamTrash=include_spam_trash,
                )
            )
            ids.extend(m["id"] for m in result.get("messages", []))
            token = result.get("nextPageToken")
            if not token:
                return list(dict.fromkeys(ids))

    def get(self, message_id: str) -> Email:
        return parse_email(
            execute(
                self.service.users()
                .messages()
                .get(
                    userId="me",
                    id=message_id,
                    format="full",
                )
            ),
            self.max_chars,
        )

    def labels(self, refresh=False) -> dict[str, str]:
        if self._labels is None or refresh:
            result = execute(self.service.users().labels().list(userId="me"))
            self._labels = {label["name"]: label["id"] for label in result.get("labels", [])}
        return self._labels

    def ensure_label(self, name: str) -> str:
        if name in self.labels():
            return self.labels()[name]
        try:
            result = execute(
                self.service.users()
                .labels()
                .create(
                    userId="me",
                    body={
                        "name": name,
                        "labelListVisibility": "labelShow",
                        "messageListVisibility": "show",
                    },
                )
            )
            self._labels[name] = result["id"]
        except HttpError:
            # Also handles an ambiguous successful creation followed by a network retry.
            if name not in self.labels(refresh=True):
                raise
        return self._labels[name]

    def apply_labels(self, message_id: str, names: list[str]):
        ids = [self.ensure_label(name) for name in names]
        if ids:
            execute(
                self.service.users()
                .messages()
                .modify(
                    userId="me",
                    id=message_id,
                    body={"addLabelIds": ids},
                )
            )

    def trash(self, message_id: str):
        execute(self.service.users().messages().trash(userId="me", id=message_id))

    def archive(self, message_id: str):
        execute(
            self.service.users()
            .messages()
            .modify(userId="me", id=message_id, body={"removeLabelIds": ["INBOX"]})
        )

    def unread_ids(self, before: float | None = None, inbox_only: bool = False):
        # Snapshot every page BEFORE mutation so changing UNREAD cannot skip pages.
        query = "is:unread" + (" in:inbox" if inbox_only else "")
        if before is not None:
            query += f" before:{int(before)}"
        return self.list_ids(query, include_spam_trash=not inbox_only)

    def mark_read(self, ids: list[str]):
        if not ids or len(ids) > 1000:
            raise ValueError("mark_read requires 1–1000 message IDs")
        execute(
            self.service.users()
            .messages()
            .batchModify(
                userId="me",
                body={"ids": ids, "removeLabelIds": ["UNREAD"]},
            )
        )

    def close(self):
        self.service.close()
