"""Incremental, fixed-anchor public-news story candidates; not verified event identity."""
from datetime import timedelta
from hashlib import sha256
import re

from sqlalchemy import case, func, select
from sqlalchemy.orm import joinedload

from app.models import Article, Story, StoryArticle, StoryToken
from app.scheduling import aware

STORY_HOURS = 72
CANDIDATE_LIMIT = 200
TOKEN_LIMIT = 80
STOP = {"a", "an", "the", "in", "on", "of", "and", "to", "for", "as", "at", "by", "with", "from", "after", "over", "says", "said", "is", "are", "was", "were", "will", "would", "has", "have", "had", "new", "latest", "update", "updates", "news", "report", "reports", "amid", "about", "this", "that", "their", "what", "how", "why", "it", "its", "be", "been", "more", "some", "into", "up", "down"}


def words(text):
    return re.findall(r"[a-z0-9]+", (text or "").casefold())


def normalized(text):
    return " ".join(words(text))


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def title_tokens(title):
    return set(sorted({w for w in words(title) if w not in STOP and 1 < len(w) <= 80})[:TOKEN_LIMIT])


def copy_keys(title, excerpt):
    tokens = words(excerpt)
    return digest(normalized(title) or title.casefold()), digest(" ".join(tokens)) if len(tokens) >= 12 else None


def similarity(left, right, shared_topics):
    overlap = left & right
    if len(overlap) < 4 and not (len(overlap) >= 3 and shared_topics):
        return 0
    # Disjoint explicit numerals are a conservative contradictory-title signal.
    nums_left, nums_right = {x for x in left if x.isdigit()}, {x for x in right if x.isdigit()}
    if nums_left and nums_right and not nums_left & nums_right:
        return 0
    score = len(overlap) / len(left | right)
    return round(score * 10000) if score >= 0.65 else 0


def cluster_batch(session, limit=500):
    """Caller holds analysis transaction lock; no ID high-water mark can miss late commits."""
    pending = session.scalars(select(Article).options(joinedload(Article.source)).where(
        ~select(StoryArticle.article_id).where(StoryArticle.article_id == Article.id).exists())
        .order_by(Article.id).limit(limit)).all()
    created = linked = candidates_limited = 0
    for article in pending:
        tokens = title_tokens(article.title)
        topics = {x.value for x in article.topic_links}
        event_at = aware(article.published_at or article.collected_at)
        basis = "publication" if article.published_at else "collection"
        seen = aware(article.collected_at)
        best, best_score, limited = None, 0, False
        if len(tokens) >= 3:
            candidates = session.execute(select(StoryToken.story_id, func.count().label("shared"))
                .join(Story, Story.id == StoryToken.story_id)
                .where(StoryToken.token.in_(tokens), Story.date_basis == basis,
                       Story.anchor_event_at >= event_at - timedelta(hours=STORY_HOURS),
                       Story.anchor_event_at <= event_at + timedelta(hours=STORY_HOURS))
                .group_by(StoryToken.story_id).having(func.count() >= 3)
                .order_by(func.count().desc(), StoryToken.story_id).limit(CANDIDATE_LIMIT + 1)).all()
            limited = len(candidates) > CANDIDATE_LIMIT
            candidate_ids = [x.story_id for x in candidates[:CANDIDATE_LIMIT]]
            if candidate_ids:
                anchors = session.scalars(select(Story).where(Story.id.in_(candidate_ids))).all()
                for anchor in anchors:
                    score = similarity(tokens, set(anchor.anchor_tokens), bool(topics & set(anchor.anchor_topics)))
                    if score and (score > best_score or (score == best_score and (best is None or anchor.id < best.id))):
                        best, best_score = anchor, score
        headline_key, copy_key = copy_keys(article.title, article.summary or "")
        copy_of, reason = None, None
        if best is None:
            best = Story(anchor_article_id=article.id, anchor_title=article.title,
                         anchor_event_at=event_at, date_basis=basis, anchor_tokens=sorted(tokens),
                         anchor_topics=sorted(topics), first_seen_at=seen, latest_seen_at=seen)
            session.add(best)
            session.flush()
            session.add_all([StoryToken(story_id=best.id, token=w) for w in sorted(tokens)])
            best_score = 10000
            created += 1
        else:
            linked += 1
            best.first_seen_at = min(aware(best.first_seen_at), seen)
            best.latest_seen_at = max(aware(best.latest_seen_at), seen)
            if copy_key:
                copy_of = session.scalar(select(StoryArticle.article_id).where(
                    StoryArticle.story_id == best.id, StoryArticle.copy_key == copy_key)
                    .order_by(StoryArticle.article_id).limit(1))
                if copy_of is not None:
                    reason = "identical_excerpt_candidate"
            if copy_of is None:
                copy_of = session.scalar(select(StoryArticle.article_id).where(
                    StoryArticle.story_id == best.id, StoryArticle.headline_key == headline_key)
                    .order_by(StoryArticle.article_id).limit(1))
                if copy_of is not None:
                    reason = "identical_headline_candidate"
        candidates_limited += int(limited)
        session.add(StoryArticle(article_id=article.id, story_id=best.id, similarity_bp=best_score,
                                 copy_key=copy_key, headline_key=headline_key, similar_article_id=copy_of,
                                 copy_reason=reason, candidate_limited=limited))
        session.flush()
    remaining = session.scalar(select(func.count(Article.id)).where(
        ~select(StoryArticle.article_id).where(StoryArticle.article_id == Article.id).exists()))
    return {"processed": len(pending), "stories_created": created, "stories_linked": linked,
            "candidate_limited": candidates_limited, "remaining": remaining}


def story_list(session, *, offset=0, limit=30, min_reports=2, q=""):
    from sqlalchemy import desc
    filters = []
    if q:
        filters.append(Story.anchor_title.icontains(q, autoescape=True))
    counts = select(StoryArticle.story_id, func.count().label("reports"),
                    func.sum(case((StoryArticle.copy_reason.is_not(None), 1), else_=0)).label("copies")
                    ).group_by(StoryArticle.story_id).having(func.count() >= min_reports).subquery()
    base = select(Story, counts.c.reports, counts.c.copies).join(counts, counts.c.story_id == Story.id).where(*filters)
    total = session.scalar(select(func.count()).select_from(base.subquery()))
    output = []
    for story, reports, copies in session.execute(base.order_by(desc(Story.latest_seen_at), Story.id.desc()).limit(limit).offset(offset)):
        from app.models import Source
        publishers = session.execute(select(Source.id, Source.name, Source.publisher, Source.review_status)
            .select_from(StoryArticle).join(Article, Article.id == StoryArticle.article_id)
            .join(Source, Source.id == Article.source_id).where(StoryArticle.story_id == story.id).distinct()
            .order_by(Source.id)).all()
        output.append({"id": story.id, "title": story.anchor_title, "first_seen_at": aware(story.first_seen_at).isoformat(),
                       "latest_seen_at": aware(story.latest_seen_at).isoformat(), "anchor_event_at": aware(story.anchor_event_at).isoformat(),
                       "date_basis": story.date_basis, "reports": reports, "copy_candidates": copies,
                       "feeds": [{"id": x.id, "name": x.name, "publisher": x.publisher, "review_status": x.review_status} for x in publishers],
                       "publisher_groups": sorted({" ".join((x.publisher or "").casefold().split()) for x in publishers if (x.publisher or "").strip()}),
                       "evidence_url": f"/api/v1/stories/{story.id}/articles"})
    return {"total": total, "offset": offset, "limit": limit, "stories": output,
            "method": "Fixed-anchor lexical candidate clusters, not confirmed event identity or source independence."}
