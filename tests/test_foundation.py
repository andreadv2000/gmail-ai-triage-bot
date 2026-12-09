import pytest
from pydantic import ValidationError

from app.config import Settings
from app.database import Database


def test_safe_defaults_and_account_validation():
    settings = Settings(_env_file=None)
    assert settings.dry_run
    assert len(settings.accounts) == 2
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gmail_account_b=settings.gmail_account_a)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, promotional_trash_threshold=0.5)


def test_database_restart(tmp_path):
    path = tmp_path / "test.db"
    account = Settings(_env_file=None).accounts[0]
    db = Database(path)
    assert db.ensure_account(account, 100) == 100
    assert db.discover(account.id, "m1")
    assert not db.discover(account.id, "m1")
    db.update_message(account.id, "m1", labels_applied=1)
    db.close()
    db = Database(path)
    assert db.ensure_account(account, 200) == 100
    assert db.pending(account.id)[0]["labels_applied"] == 1
    db.checkpoint(account.id, 50)
    assert db.ensure_account(account, 300) == 100
    db.close()
