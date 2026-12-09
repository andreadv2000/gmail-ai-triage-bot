"""Single-threaded, persistent schedule; missed intervals coalesce into one run."""

import logging
import signal
import time
from threading import Event

from filelock import FileLock, Timeout

from app.telegram_bot import handle_update

log = logging.getLogger(__name__)


def next_due(previous: float, now: float, interval: float) -> float:
    return previous + (max(0, int((now - previous) // interval)) + 1) * interval


def serve(settings, db, pipeline, bot):
    stop = Event()
    previous_handlers = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[sig] = signal.signal(sig, lambda *_: stop.set())
    service_lock = FileLock(str(settings.database_path.resolve()) + ".service.lock", timeout=0)
    try:
        with service_lock:
            try:
                bot.configure_commands()
            except Exception as error:
                log.warning(
                    "stage=telegram_commands status=unavailable error=%s", type(error).__name__
                )
            interval = settings.run_interval_minutes * 60
            due = db.get_setting("next_run", time.time())
            db.set_setting("next_run", due)
            log.info("stage=scheduler status=started dry_run=%s", settings.dry_run)
            while not stop.is_set():
                if time.time() >= due:
                    try:
                        pipeline.run()
                    except Timeout:
                        log.info("stage=scheduler status=another_run_active")
                    except Exception as error:
                        log.error("stage=scheduler error=%s", type(error).__name__)
                    due = next_due(due, time.time(), interval)
                    db.set_setting("next_run", due)
                if stop.is_set():
                    break
                try:
                    updates = bot.updates(db.get_setting("telegram_offset", 0))
                    for update in updates:
                        # Persist before dispatch to prevent replay of /run after a crash.
                        db.set_setting("telegram_offset", update["update_id"] + 1)
                        handle_update(update, bot, pipeline, db, settings)
                except Exception as error:
                    log.error("stage=telegram_poll error=%s", type(error).__name__)
                    stop.wait(5)
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
