import pytest

from app.database import Database
from app.main import approve_live, parser


def test_explicit_backfill_and_dry_run_flags():
    args = parser().parse_args(["backfill", "--account", "account_a", "--days", "7", "--dry-run"])
    assert args.dry_run and args.days == 7


def test_live_approval_requires_delivered_successful_dry_run(tmp_path):
    db = Database(tmp_path / "test.db")
    with pytest.raises(ValueError):
        approve_live(db, "abc")
    db.execute(
        "INSERT INTO runs(id,started_at,dry_run,status,report_sent) "
        "VALUES ('abc',100,1,'success',1)"
    )
    db.set_setting("successful_dry_run", "abc")
    approve_live(db, "abc")
    assert db.get_setting("live_approved") == {"reviewed_run": "abc"}
    db.close()
