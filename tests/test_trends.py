from datetime import date
import pytest
from app.trends import compare_windows, daily_topic_counts

DATA = [
    {"timestamp": "2026-12-21T10:00:00Z", "topics": ["security"]},
    {"timestamp": "2026-12-28T10:00:00Z", "topics": ["security", "economy"]},
    {"timestamp": "2026-12-29T10:00:00Z", "topics": ["security"]},
]

def test_daily_counts():
    result = daily_topic_counts(DATA)
    assert result["security"]["2026-12-29"] == 1

def test_window_comparison():
    result = compare_windows(DATA, date(2026, 12, 29), 7)
    assert result["topics"]["security"]["previous"] == 1
    assert result["topics"]["security"]["current"] == 2
    assert result["topics"]["security"]["percent_change"] == 100.0
    assert result["topics"]["economy"]["percent_change"] is None

def test_naive_time_rejected():
    with pytest.raises(ValueError):
        daily_topic_counts([{"timestamp": "2026-12-29T10:00:00", "topics": ["security"]}])
