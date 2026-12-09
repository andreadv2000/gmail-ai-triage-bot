import argparse
import sys

from app.auth import service_for
from app.classifier import Classifier
from app.config import Settings
from app.database import Database
from app.gmail_client import GmailClient
from app.pipeline import Pipeline
from app.scheduler import serve
from app.telegram_bot import TelegramBot, status_text
from app.utils import configure_logging, configure_stdio


def parser():
    root = argparse.ArgumentParser(description="Two-account Gmail AI automation")
    commands = root.add_subparsers(dest="command", required=True)
    once = commands.add_parser("run-once", help="Process both accounts once")
    once.add_argument("--dry-run", action="store_true", help="Override DRY_RUN with true")
    backfill = commands.add_parser("backfill", help="Explicitly discover historical mail")
    backfill.add_argument("--account", required=True, choices=["account_a", "account_b"])
    backfill.add_argument("--days", type=int, required=True)
    backfill.add_argument("--dry-run", action="store_true")
    commands.add_parser("serve", help="Run scheduled checks and Telegram commands")
    commands.add_parser("status", help="Show local status without external API calls")
    commands.add_parser("last", help="Print the latest saved recap")
    approval = commands.add_parser(
        "approve-live", help="Record your review of a successful dry run"
    )
    approval.add_argument("--run-id", required=True)
    approval.add_argument("--reviewed", action="store_true", required=True)
    return root


def approve_live(db, run_id: str):
    if db.get_setting("successful_dry_run") != run_id:
        raise ValueError("Run ID must match the latest successful two-account dry run")
    row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row or row["status"] != "success" or not row["report_sent"] or not row["dry_run"]:
        raise ValueError("A successful, delivered dry run is required")
    db.set_setting("live_approved", {"reviewed_run": run_id})


def main():
    configure_stdio()
    args = parser().parse_args()
    db = classifier = bot = None
    try:
        settings = Settings()
        configure_logging(settings.log_level)
        db = Database(settings.database_path)
        if args.command == "approve-live":
            approve_live(db, args.run_id)
            print("Dry-run review recorded. Live mode is permitted when DRY_RUN=false.")
            return
        if args.command == "status":
            print(status_text(db, settings))
            return
        if args.command == "last":
            row = db.latest_run()
            print(row["recap"] if row and row["recap"] else "No recap yet.")
            return
        if args.command == "backfill" and not 1 <= args.days <= 3650:
            raise ValueError("Backfill days must be between 1 and 3650")
        settings.require_services()
        classifier, bot = Classifier(settings), TelegramBot(settings)
        pipeline = Pipeline(
            settings,
            db,
            lambda account: GmailClient(service_for(account), settings.max_email_chars),
            classifier,
            bot,
        )
        if args.command == "serve":
            serve(settings, db, pipeline, bot)
        else:
            print(
                pipeline.run(
                    dry_run=True if args.dry_run else None,
                    account_id=args.account if args.command == "backfill" else None,
                    backfill_days=args.days if args.command == "backfill" else None,
                )
            )
            if db.latest_run()["status"] != "success":
                sys.exit(1)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        # Provider exceptions can carry credentials/body data. Never dump their text/traceback.
        print(
            f"Command failed ({type(error).__name__}). Check setup, credentials, "
            "and dry-run review requirements in README.md.",
            file=sys.stderr,
        )
        sys.exit(1)
    finally:
        if classifier:
            classifier.close()
        if bot:
            bot.close()
        if db:
            db.close()


if __name__ == "__main__":
    main()
