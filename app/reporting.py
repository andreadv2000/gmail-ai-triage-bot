from datetime import datetime
from zoneinfo import ZoneInfo

from app.models import AccountStats


def clean(value: str, limit: int = 100) -> str:
    return (
        " ".join(value.split())
        .encode("utf-16-le")[: limit * 2]
        .decode("utf-16-le", errors="ignore")
    )


def telegram_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def fit_message(value: str, limit: int = 3900) -> str:
    if telegram_length(value) <= limit:
        return value
    return (
        value.encode("utf-16-le")[: (limit - 20) * 2].decode("utf-16-le", errors="ignore")
        + "\n… report shortened"
    )


def format_report(
    stats: list[AccountStats],
    started: float,
    ended: float,
    dry_run: bool,
    timezone: str,
    run_id: str,
    undelivered: int = 0,
) -> str:
    zone = ZoneInfo(timezone)
    start = datetime.fromtimestamp(started, zone).strftime("%d %b %H:%M")
    end = datetime.fromtimestamp(ended, zone).strftime("%H:%M")
    lines = ["📬 Gmail Report" + (" — DRY RUN" if dry_run else ""), f"{start}–{end}"]
    if dry_run:
        lines.append("Labels, trash and read counts below are planned; Gmail was not changed.")
    if undelivered:
        lines.append(f"Previous reports not confirmed delivered: {undelivered} (saved locally).")
    if not any(s.new for s in stats):
        lines.append("No new emails discovered; pending messages may have been retried.")
    for stat in stats:
        lines += [
            "",
            f"📧 {stat.account}",
            f"New emails: {stat.new}",
            f"🏷 Classified: {stat.classified}",
            f"🔴 Action required: {stat.action}",
            f"📌 Keep: {stat.keep}",
            f"🗑 Promotions trashed: {stat.trashed}",
            f"✅ Marked as read: {stat.marked_read}",
            f"🗑 Security notices trashed: {stat.security_trashed}",
            f"Errors: {stat.errors}",
        ]
        important = sorted(stat.important, key=lambda m: (not m["action"], not m["keep"]))
        if important:
            lines.append(f"Important: {len(important)}")
            # Bound each account so the combined report fits one Telegram message.
            shown = important[:5]
            for item in shown:
                lines.append(f"• {clean(item['sender'], 40)} — {clean(item['subject'], 75)}")
                labels = " · ".join(item["labels"]) or "nessuna"
                lines.append("  Automatiche: " + clean(labels, 90))
            if len(important) > len(shown):
                lines.append(f"+{len(important) - len(shown)} more")
    lines += [
        "",
        f"Processed: {sum(s.classified for s in stats)}",
        f"Errors: {sum(s.errors for s in stats)}",
        f"Run: {run_id}",
    ]
    return fit_message("\n".join(lines))
