from datetime import date, datetime, timezone
from sqlalchemy import text, event, inspect, JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Session, Mapped, mapped_column, relationship
from app.db import Base

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (CheckConstraint("interval_seconds >= 300 AND interval_seconds <= 86400", name="ck_sources_interval").ddl_if(dialect="postgresql"),
                      CheckConstraint("failure_count >= 0", name="ck_sources_failures").ddl_if(dialect="postgresql"),
                      Index("ix_sources_due", "schedule_enabled", "enabled", "next_run_at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False)
    publisher: Mapped[str | None] = mapped_column(String(200))
    source_kind: Mapped[str | None] = mapped_column(String(32))
    permission_url: Mapped[str | None] = mapped_column(String(2048))
    permission_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_status: Mapped[str] = mapped_column(String(32), default="unreviewed", server_default="unreviewed")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=1800, server_default="1800", nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    etag: Mapped[str | None] = mapped_column(String(1024))
    last_modified: Mapped[str | None] = mapped_column(String(128))
    validator_url: Mapped[str | None] = mapped_column(String(2048))
    articles: Mapped[list["Article"]] = relationship(back_populates="source")


class HostThrottle(Base):
    """Cross-process request reservation and server-advised cooldown."""
    __tablename__ = "host_throttles"
    host: Mapped[str] = mapped_column(String(253), primary_key=True)
    next_request_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

class Article(Base):
    __tablename__ = "articles"
    __table_args__ = (UniqueConstraint("canonical_url", name="uq_articles_canonical_url"),
                      Index("ix_articles_source_collected", "source_id", "collected_at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    original_url: Mapped[str | None] = mapped_column(String(2048))
    matching_key: Mapped[str | None] = mapped_column(String(64), index=True)
    analysis_version: Mapped[str | None] = mapped_column(String(32))
    tone: Mapped[str | None] = mapped_column(String(16))
    positive_hits: Mapped[int | None] = mapped_column(Integer)
    negative_hits: Mapped[int | None] = mapped_column(Integer)
    matched_terms: Mapped[list | None] = mapped_column(JSON)
    source: Mapped[Source] = relationship(back_populates="articles")
    topic_links: Mapped[list["ArticleTopic"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    mention_links: Mapped[list["ArticleMention"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class ArticleTopic(Base):
    __tablename__ = "article_topics"
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    value: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)


class ArticleMention(Base):
    __tablename__ = "article_mentions"
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    value: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)


@event.listens_for(Session, "before_flush")
def persist_article_analysis(session, _context, _instances):
    from app.coverage import mentions
    from app.intelligence import ANALYSIS_VERSION, analyze
    from app.matching import matching_key

    for row in session.new.union(session.dirty):
        if not isinstance(row, Article):
            continue
        state = inspect(row)
        if row not in session.new and not any(state.attrs[k].history.has_changes()
                                               for k in ("title", "summary", "canonical_url")):
            continue
        analysis = analyze(row.title, row.summary or "", row.canonical_url)
        row.matching_key = matching_key(row.canonical_url, row.title)
        row.analysis_version = ANALYSIS_VERSION
        row.tone = analysis.sentiment
        row.positive_hits, row.negative_hits = analysis.positive_hits, analysis.negative_hits
        row.matched_terms = list(analysis.evidence_terms)
        for name, cls, values in (("topic_links", ArticleTopic, analysis.topics),
                                  ("mention_links", ArticleMention, mentions(row.title, row.summary or ""))):
            old = {link.value: link for link in getattr(row, name)}
            setattr(row, name, [old[v] if v in old else cls(value=v) for v in values])


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"), index=True)
    error_kind: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    found_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    inserted_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int | None] = mapped_column(Integer)
    lease_token: Mapped[str | None] = mapped_column(String(36), index=True)
    trigger: Mapped[str | None] = mapped_column(String(16))
    http_status: Mapped[int | None] = mapped_column(Integer)
    retry_after_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchCase(Base):
    __tablename__ = "research_cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    query: Mapped[str] = mapped_column(String(200), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    judgment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), default="unassessed", nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    gaps: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ResearchEvidence(Base):
    __tablename__ = "research_evidence"
    __table_args__ = (UniqueConstraint("case_id", "article_id", name="uq_case_article"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("research_cases.id"), index=True, nullable=False)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False)
    assessment: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    captured_article: Mapped[dict] = mapped_column(JSON, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ResearchSnapshot(Base):
    __tablename__ = "research_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("research_cases.id"), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
