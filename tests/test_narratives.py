from app.intelligence import analyze
from app.narratives import group_narratives

def test_related_articles_group_with_sources():
    items = [
        analyze("Diplomatic summit peace treaty", "", "https://a.example/story"),
        analyze("Diplomatic summit peace agreement", "", "https://b.example/story"),
        analyze("Technology chip shortage", "", "https://c.example/story"),
    ]
    groups = group_narratives(items)
    assert len(groups) == 2
    assert groups[0]["article_count"] == 2
    assert groups[0]["articles"][1]["url"] == "https://b.example/story"
    assert "not evidence of coordination" in groups[0]["method"]
