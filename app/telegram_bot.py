import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from filelock import Timeout

from app.reporting import fit_message

log = logging.getLogger(__name__)
COMMANDS = [
    {"command": "check", "description": "Check Gmail now"},
    {"command": "run", "description": "Alias for /check"},
    {"command": "status", "description": "Show service status"},
    {"command": "last", "description": "Show latest report"},
    {"command": "help", "description": "Show command help"},
]
HELP = (
    "I classify new Gmail messages in both accounts, conservatively trash promotions, "
    "mark unread mail as read, and send one combined recap on the configured schedule.\n"
    "/status — service health and schedule\n/check — check Gmail now\n/run — alias for /check\n"
    "/last — latest recap\n/help — commands\n"
    "Dry-run mode previews changes until explicitly reviewed and enabled locally."
)


class TelegramError(RuntimeError):
    """Sanitized Telegram transport/API failure."""


class TelegramBot:
    def __init__(self, settings, client=None):
        self.chat_id = settings.telegram_chat_id
        self.token = settings.telegram_bot_token.get_secret_value()
        self.client = client or httpx.Client(timeout=40)

    def request(self, method: str, payload: dict):
        for attempt in range(4):
            try:
                response = self.client.post(
                    f"https://api.telegram.org/bot{self.token}/{method}",
                    json=payload,
                )
                data = response.json()
                code = data.get("error_code", response.status_code)
                if response.is_success and data.get("ok"):
                    return data["result"]
                if code not in {429, 500, 502, 503, 504}:
                    raise TelegramError(f"Telegram rejected {method} (HTTP {code})")
                delay = min(30, data.get("parameters", {}).get("retry_after", 2**attempt))
            except (httpx.TransportError, ValueError):
                delay = 2**attempt
            if attempt < 3:
                time.sleep(delay)
        raise TelegramError(f"Telegram {method} failed after retries")

    def send(self, text: str):
        return self.request(
            "sendMessage",
            {
                "chat_id": self.chat_id,
                "text": fit_message(text),
                "link_preview_options": {"is_disabled": True},
            },
        )

    def configure_commands(self):
        """Publish the command menu shown by Telegram when the user types '/'."""
        return self.request("setMyCommands", {"commands": COMMANDS})

    def updates(self, offset: int):
        return self.request(
            "getUpdates",
            {
                "offset": offset,
                "timeout": 20,
                "allowed_updates": ["message"],
            },
        )

    def close(self):
        self.client.close()


def status_text(db, settings) -> str:
    zone = ZoneInfo(settings.timezone)

    def timestamp(value):
        return (
            datetime.fromtimestamp(value, zone).strftime("%Y-%m-%d %H:%M:%S %Z")
            if value
            else "none"
        )

    latest = db.latest_run()
    success = db.execute(
        "SELECT ended_at FROM runs WHERE status='success' ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    return (
        f"Service is responding. Mode: {'DRY RUN' if settings.dry_run else 'LIVE'}\n"
        f"Latest run: {latest['status'] if latest else 'none'}\n"
        f"Last successful run: {timestamp(success[0] if success else None)}\n"
        f"Next scheduled run: {timestamp(db.get_setting('next_run'))}"
    )


def handle_update(update: dict, bot, pipeline, db, settings):
    message = update.get("message", {})
    if str(message.get("chat", {}).get("id", "")) != settings.telegram_chat_id:
        return
    # Private chats are safest; if a group is configured, every member can issue commands.
    text = message.get("text", "").strip()
    if not text.startswith("/"):
        return
    command = text.split()[0].split("@")[0].lower()
    if command in {"/start", "/help"}:
        bot.send(HELP)
    elif command == "/status":
        bot.send(status_text(db, settings))
    elif command == "/last":
        row = db.latest_run()
        bot.send(row["recap"] if row and row["recap"] else "No completed recap yet.")
    elif command in {"/check", "/run"}:
        try:
            pipeline.run()
        except Timeout:
            bot.send("A run is already in progress. Please wait for its recap.")
        except Exception as error:
            log.error("stage=telegram_command error=%s", type(error).__name__)
            bot.send("Run could not start. Check the local configuration and service logs.")
