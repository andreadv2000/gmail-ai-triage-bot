from unittest.mock import MagicMock

import httpx
import pytest

from app.config import Settings
from app.database import Database
from app.telegram_bot import TelegramBot, TelegramError, handle_update


@pytest.mark.parametrize("command", ["/check", "/run", "/last", "/status", "/help", "/start"])
def test_unauthorized_chat_ignored(command):
    settings = Settings(_env_file=None, telegram_chat_id="123")
    bot, pipeline, db = MagicMock(), MagicMock(), MagicMock()
    handle_update({"message": {"chat": {"id": 456}, "text": command}}, bot, pipeline, db, settings)
    assert not bot.mock_calls and not pipeline.mock_calls and not db.mock_calls


def test_authorized_run_and_saved_recap(tmp_path):
    settings = Settings(_env_file=None, telegram_chat_id="123")
    bot, pipeline = MagicMock(), MagicMock()
    db = Database(tmp_path / "test.db")
    update = {"message": {"chat": {"id": 123}, "text": "/run"}}
    handle_update(update, bot, pipeline, db, settings)
    pipeline.run.assert_called_once()
    update["message"]["text"] = "/last"
    handle_update(update, bot, pipeline, db, settings)
    bot.send.assert_called_once_with("No completed recap yet.")
    db.close()


def test_authorized_check_runs_pipeline(tmp_path):
    settings = Settings(_env_file=None, telegram_chat_id="123")
    bot, pipeline = MagicMock(), MagicMock()
    db = Database(tmp_path / "test.db")
    handle_update({"message": {"chat": {"id": 123}, "text": "/check"}}, bot, pipeline, db, settings)
    pipeline.run.assert_called_once_with()
    db.close()


def test_transport_does_not_expose_bot_token():
    settings = Settings(_env_file=None, telegram_chat_id="123", telegram_bot_token="private-value")
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            401,
            json={"ok": False, "error_code": 401, "description": "private-value"},
        )
    )
    with httpx.Client(transport=transport) as client:
        with pytest.raises(TelegramError) as caught:
            TelegramBot(settings, client).send("Hello")
    assert "private-value" not in str(caught.value)


def test_send_uses_plain_text():
    captured = []

    def respond(request):
        import json

        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        TelegramBot(Settings(_env_file=None, telegram_chat_id="123"), client).send("<b>Subject</b>")
    assert "parse_mode" not in captured[0]


def test_configure_commands_publishes_menu():
    captured = []

    def respond(request):
        import json

        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": True})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        TelegramBot(Settings(_env_file=None, telegram_chat_id="123"), client).configure_commands()
    assert [item["command"] for item in captured[0]["commands"]] == [
        "check",
        "run",
        "status",
        "last",
        "help",
    ]
