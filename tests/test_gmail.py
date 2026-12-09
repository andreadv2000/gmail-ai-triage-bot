import base64
from unittest.mock import MagicMock

from app.gmail_client import GmailClient, parse_email


def test_attachment_contents_excluded_and_html_cleaned():
    def part(mime, text, filename=""):
        return {
            "mimeType": mime,
            "filename": filename,
            "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()},
        }

    email = parse_email(
        {
            "id": "m1",
            "payload": {
                "parts": [
                    part("text/html", "<style>bad</style><p>Hello</p>"),
                    part("text/plain", "secret attachment", "document.txt"),
                ]
            },
        },
        12000,
    )
    assert email.body == "Hello"
    assert email.has_attachments


def test_pagination_and_mark_read_preserves_labels():
    service = MagicMock()
    messages = service.users.return_value.messages.return_value
    messages.list.return_value.execute.side_effect = [
        {"messages": [{"id": "1"}], "nextPageToken": "next"},
        {"messages": [{"id": "2"}]},
    ]
    client = GmailClient(service)
    ids = client.unread_ids()
    assert ids == ["1", "2"]
    client.mark_read(ids)
    assert messages.batchModify.call_args.kwargs["body"] == {
        "ids": ids,
        "removeLabelIds": ["UNREAD"],
    }
    assert messages.list.call_args.kwargs["includeSpamTrash"]


def test_unread_ids_can_limit_to_messages_before_cutoff():
    service = MagicMock()
    messages = service.users.return_value.messages.return_value
    messages.list.return_value.execute.return_value = {"messages": [{"id": "old"}]}
    client = GmailClient(service)

    assert client.unread_ids(before=1234.9) == ["old"]
    assert messages.list.call_args.kwargs["q"] == "is:unread before:1234"
    assert messages.list.call_args.kwargs["includeSpamTrash"]


def test_unread_ids_inbox_only_uses_inbox_query_and_excludes_spam_trash():
    service = MagicMock()
    messages = service.users.return_value.messages.return_value
    messages.list.return_value.execute.return_value = {"messages": [{"id": "inbox"}]}
    client = GmailClient(service)

    assert client.unread_ids(before=1234.9, inbox_only=True) == ["inbox"]
    assert messages.list.call_args.kwargs["q"] == "is:unread in:inbox before:1234"
    assert not messages.list.call_args.kwargs["includeSpamTrash"]


def test_add_labels_does_not_remove_inbox_or_existing_labels():
    service = MagicMock()
    labels = service.users.return_value.labels.return_value
    labels.list.return_value.execute.return_value = {"labels": [{"name": "Viaggi", "id": "L1"}]}
    client = GmailClient(service)
    client.apply_labels("m1", ["Viaggi"])
    body = service.users.return_value.messages.return_value.modify.call_args.kwargs["body"]
    assert body == {"addLabelIds": ["L1"]}
    labels.create.assert_not_called()


def test_archive_removes_only_inbox():
    service = MagicMock()
    client = GmailClient(service)
    client.archive("m1")
    assert service.users.return_value.messages.return_value.modify.call_args.kwargs["body"] == {
        "removeLabelIds": ["INBOX"]
    }


def test_inline_nontext_content_is_protected():
    email = parse_email(
        {"id": "m1", "payload": {"mimeType": "image/png", "body": {"attachmentId": "abc"}}}, 12000
    )
    assert email.has_attachments


def test_quoted_history_and_oversize_body_disable_trash():
    value = "Hello\nOn Tuesday Alice wrote:\nprivate old history"
    email = parse_email(
        {
            "id": "m1",
            "payload": {
                "mimeType": "text/plain",
                "body": {"data": base64.urlsafe_b64encode(value.encode()).decode()},
            },
        },
        12000,
    )
    assert email.body == "Hello\n"
    assert email.truncated
