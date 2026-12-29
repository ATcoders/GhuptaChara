from app.intelligence import analyze, summarize_articles

def test_topic_and_evidence():
    item = analyze("Diplomatic summit and peace agreement", "Leaders discuss a treaty", "https://example.org/a")
    assert "geopolitics" in item.topics
    assert item.sentiment == "positive"
    assert "treaty" in item.evidence_terms
    assert item.source_url == "https://example.org/a"

def test_neutral_and_source_counts():
    items = [
        analyze("Daily update", "", "https://one.example/a"),
        analyze("Military attack", "", "https://two.example/b"),
    ]
    report = summarize_articles(items)
    assert report["article_count"] == 2
    assert report["distinct_source_domains"] == 2
    assert report["article_tone_counts"]["negative"] == 1
    assert "not public opinion" in report["method"]

def test_invalid_url():
    import pytest
    with pytest.raises(ValueError):
        analyze("hello", "", "file:///etc/passwd")
