"""Create a blinded JSONL annotation sample from operator-approved public articles."""
import argparse
import json
import random

from sqlalchemy import select
from app.db import SessionLocal
from app.models import Article, Source
from app.brief import utc_stamp


def sample(session, limit, seed):
    if not 1 <= limit <= 500:
        raise ValueError("Sample size must be 1–500")
    # Deliberately bounded and reproducible on an unchanged approved corpus.
    rows = session.execute(select(Article.id, Article.title, Article.summary, Article.canonical_url,
                                  Article.published_at, Source.name).join(Source)
                           .where(Source.review_status == "approved")
                           .order_by(Article.id.desc()).limit(5000)).all()
    chosen = random.Random(seed).sample(rows, min(limit, len(rows)))
    return [{"id": str(r.id), "title": r.title, "excerpt": r.summary or "",
             "source_url": r.canonical_url, "source_name": r.name,
             "published_at": utc_stamp(r.published_at).isoformat() if r.published_at else None,
             "labels": None, "annotator": None} for r in chosen]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    with SessionLocal() as session:
        records = sample(session, args.limit, args.seed)
    for row in records:
        print(json.dumps(row, ensure_ascii=True))


if __name__ == "__main__":
    main()
