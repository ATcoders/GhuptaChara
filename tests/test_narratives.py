from app.narratives import headline_coverage_groups


def test_related_articles_group_with_sources():
    items = [{"id": i, "title": title, "source_id": i, "topics": ["geopolitics"],
              "url": f"https://example.org/{i}", "source_name": str(i), "published_at": "2024-01-01"}
             for i, title in enumerate(["Diplomatic summit peace treaty", "Diplomatic summit peace treaty signed",
                                        "Technology chip shortage"])]
    groups = headline_coverage_groups(items, items[:1])["groups"]
    assert len(groups) == 1
    assert groups[0]["current_article_count"] == 2
    assert groups[0]["evidence"][1]["url"] == items[1]["url"]
    assert groups[0]["prior_evidence"][0]["id"] == 0
