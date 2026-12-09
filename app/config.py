from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ACTION_LABEL = "🔴 Azione richiesta"
KEEP_LABEL = "📌 Da conservare"
LABELS_A = (
    "Salzburg",
    "Viaggi",
    "Finanze",
    "Sicurezza & Account",
    "Lavoro e carriera",
    "Sport e fitness",
    "Acquisti",
    "Letture",
    "Promozioni",
    "Università",
    "GitHub",
)
LABELS_B = (
    "Sicurezza & Account",
    "Università",
    "Corsi e didattica",
    "Esami e carriera",
    "Erasmus",
    "Servizi universitari",
    "Opportunità",
    "Lavoro e carriera",
    "Comunicazioni generali",
)


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    token_file: Path
    labels: tuple[str, ...]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    openai_api_key: SecretStr = SecretStr("")
    openai_model: str = "gpt-5.4-mini"
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    google_client_secret_file: Path = Path("credentials/client_secret.json")
    gmail_account_a: str = "account-a@example.com"
    gmail_account_a_token: Path = Path("credentials/account_a_token.json")
    gmail_account_b: str = "account-b@example.com"
    gmail_account_b_token: Path = Path("credentials/account_b_token.json")
    database_url: str = "sqlite:///data/gmail_bot.db"
    run_interval_minutes: int = Field(default=480, ge=1)
    promotional_trash_threshold: float = Field(default=0.95, ge=0.95, le=1)
    max_email_chars: int = Field(default=12000, ge=1000, le=100000)
    openai_batch_size: int = Field(default=10, ge=1, le=20)
    dry_run: bool = True
    enable_promotional_trash: bool = True
    mark_read_inbox_only: bool = True
    log_level: str = "INFO"
    timezone: str = "Europe/Rome"

    @model_validator(mode="after")
    def validate_settings(self):
        if self.gmail_account_a.casefold() == self.gmail_account_b.casefold():
            raise ValueError("Gmail accounts must be different")
        if self.gmail_account_a_token.resolve() == self.gmail_account_b_token.resolve():
            raise ValueError("Gmail token files must be different")
        if not self.database_url.startswith("sqlite:///"):
            raise ValueError("DATABASE_URL must start with sqlite:///")
        ZoneInfo(self.timezone)
        if self.log_level.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("Invalid LOG_LEVEL")
        return self

    @property
    def database_path(self) -> Path:
        return Path(self.database_url.removeprefix("sqlite:///"))

    @property
    def accounts(self) -> tuple[Account, ...]:
        return (
            Account("account_a", self.gmail_account_a, self.gmail_account_a_token, LABELS_A),
            Account("account_b", self.gmail_account_b, self.gmail_account_b_token, LABELS_B),
        )

    def require_services(self) -> None:
        if not all(
            (
                self.openai_api_key.get_secret_value(),
                self.telegram_bot_token.get_secret_value(),
                self.telegram_chat_id,
            )
        ):
            raise ValueError("Configure OPENAI_API_KEY, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
        if not self.telegram_chat_id.lstrip("-").isdigit():
            raise ValueError("TELEGRAM_CHAT_ID must be a numeric chat ID")
