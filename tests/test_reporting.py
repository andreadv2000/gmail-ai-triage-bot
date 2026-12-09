from app.models import AccountStats
from app.reporting import format_report, telegram_length


def test_large_report_bounded_without_bodies():
    stats = [AccountStats("a@example.com"), AccountStats("b@example.com")]
    for stat in stats:
        stat.important = [
            dict(
                sender="😀" * 100,
                subject="😀" * 200,
                labels=["Università"] * 10,
                manual_labels=["🔴 Azione richiesta", "📌 Da conservare"],
                action=True,
                keep=True,
            )
        ] * 100
    report = format_report(stats, 100, 200, True, "Europe/Rome", "abc")
    assert telegram_length(report) < 4096
    assert "DRY RUN" in report
    assert "a@example.com" in report and "b@example.com" in report
    assert "Automatiche:" in report
    assert "Manuali suggerite:" not in report


def test_empty_report():
    report = format_report([AccountStats("a"), AccountStats("b")], 100, 200, False, "UTC", "abc")
    assert "No new emails" in report
    assert "Errors: 0" in report
