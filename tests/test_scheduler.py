from app.scheduler import next_due


def test_missed_intervals_coalesce_without_drift():
    assert next_due(100, 100, 60) == 160
    assert next_due(100, 285, 60) == 340
    assert next_due(100, 160, 60) == 220
