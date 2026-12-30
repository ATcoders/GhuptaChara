from datetime import date
import pytest
from app.trends import compare_windows

DATA = [
    {"timestamp": "2026-12-21T10:00:00Z", "topics": ["security"]},
    {"timestamp": "2026-12-28T10:00:00Z", "topics": ["security", "economy"]},
    {"timestamp": "2026-12-29T10:00:00Z", "topics": ["security"]},
]

def test_window_comparison():
    result = compare_windows(DATA, date(2026, 12, 29), 7)
    assert result["topics"]["security"]["previous"] == 1
    assert result["topics"]["security"]["current"] == 2
    assert result["topics"]["security"]["percent_change"] == 100.0
    assert result["topics"]["economy"]["percent_change"] is None

def test_naive_time_rejected():
    with pytest.raises(ValueError):
        compare_windows([{"timestamp": "2026-12-29T10:00:00", "topics": ["security"]}], date(2026, 12, 29))
