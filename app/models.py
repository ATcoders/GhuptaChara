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
    connector_kind: Mapped[str] = mapped_column(String(16), default="rss", server_default="rss", nullable=False)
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
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_sha256: Mapped[str | None] = mapped_column(String(64))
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


class DiscoveryRecord(Base):
    """Undated discovery lead, separate from verified publication-date analytics."""
    __tablename__ = "discovery_records"
    __table_args__ = (UniqueConstraint("source_id", "canonical_url", name="uq_discovery_source_url"),
                      Index("ix_discovery_source_seen", "source_id", "collected_at"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    original_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[Source] = relationship()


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
    from app.provenance import content_hash
    from app.coverage import mentions
    from app.intelligence import ANALYSIS_VERSION, analyze
    from app.matching import matching_key

    for row in session.new.union(session.dirty):
        if not isinstance(row, Article):
            continue
        state = inspect(row)
        is_new = row in session.new
        if is_new:
            row.collected_at = row.collected_at or utc_now()
            row.first_seen_at = row.collected_at
        elif state.attrs.first_seen_at.history.has_changes() or state.attrs.collected_at.history.has_changes():
            raise ValueError("Collection and first-seen timestamps cannot be changed")
        if is_new or any(state.attrs[k].history.has_changes() for k in
                         ("title", "summary", "canonical_url", "original_url", "published_at")):
            row.content_sha256 = content_hash(row.title, row.summary, row.canonical_url, row.original_url, row.published_at)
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
    page_fingerprint: Mapped[str | None] = mapped_column(String(64))
    page_changed: Mapped[bool | None] = mapped_column(Boolean)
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


class Story(Base):
    __tablename__ = "stories"
    __table_args__ = (Index("ix_stories_event", "date_basis", "anchor_event_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    anchor_article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), unique=True, nullable=False)
    anchor_title: Mapped[str] = mapped_column(String(1000), nullable=False)
    anchor_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    date_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    anchor_tokens: Mapped[list] = mapped_column(JSON, nullable=False)
    anchor_topics: Mapped[list] = mapped_column(JSON, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    latest_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)


class StoryToken(Base):
    __tablename__ = "story_tokens"
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), primary_key=True)
    token: Mapped[str] = mapped_column(String(80), primary_key=True, index=True)


class StoryArticle(Base):
    __tablename__ = "story_articles"
    __table_args__ = (Index("ix_story_articles_copy", "story_id", "copy_key"),
                      Index("ix_story_articles_headline", "story_id", "headline_key"))
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), index=True, nullable=False)
    similarity_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    copy_key: Mapped[str | None] = mapped_column(String(64))
    headline_key: Mapped[str] = mapped_column(String(64), nullable=False)
    similar_article_id: Mapped[int | None] = mapped_column(ForeignKey("articles.id"))
    copy_reason: Mapped[str | None] = mapped_column(String(48))
    candidate_limited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)


class Watchlist(Base):
    __tablename__ = "watchlists"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    rules: Mapped[dict] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assessment: Mapped[dict | None] = mapped_column(JSON)
    burst_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    last_burst_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_watchlist_created", "watchlist_id", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    watchlist_id: Mapped[int] = mapped_column(ForeignKey("watchlists.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rule_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)


class AlertEvidence(Base):
    __tablename__ = "alert_evidence"
    __table_args__ = (Index("ix_alert_evidence_period", "alert_id", "period"),)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"), primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), primary_key=True)
    period: Mapped[str] = mapped_column(String(16), nullable=False)
    bucket: Mapped[int | None] = mapped_column(Integer)
    included: Mapped[bool] = mapped_column(Boolean, nullable=False)
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("articles.id"))
    exclusion: Mapped[str | None] = mapped_column(String(48))
    publisher_group: Mapped[str | None] = mapped_column(String(200))
    captured_article: Mapped[dict] = mapped_column(JSON, nullable=False)


class AnalysisState(Base):
    """Singleton transaction lock; does not block collection network I/O."""
    __tablename__ = "analysis_state"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AuthThrottle(Base):
    __tablename__ = "auth_throttles"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    window: Mapped[int] = mapped_column(Integer, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    entity: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)


class SourceGrade(Base):
    __tablename__ = "source_grades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True, nullable=False)
    grade: Mapped[str] = mapped_column(String(1), nullable=False)
    captured_source: Mapped[dict] = mapped_column(JSON, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class InformationGrade(Base):
    __tablename__ = "information_grades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), index=True, nullable=False)
    grade: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    captured_article: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class Claim(Base):
    __tablename__ = "claims"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("research_cases.id"), index=True, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ClaimAssessment(Base):
    __tablename__ = "claim_assessments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list] = mapped_column(JSON, nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class CaseNote(Base):
    __tablename__ = "case_notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("research_cases.id"), index=True, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ReportSubmission(Base):
    __tablename__ = "report_submissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("research_cases.id"), index=True, nullable=False)
    submitted_by: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ReportDecision(Base):
    __tablename__ = "report_decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("report_submissions.id"), unique=True, nullable=False)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


# Register append-only application audit hooks after the mapped classes exist.
from app import audit  # noqa: F401


class LocationAssessment(Base):
    """Append-only analyst judgment on a coarse, cited story-location candidate."""
    __tablename__ = "location_assessments"
    __table_args__ = (Index("ix_location_story_region", "story_id", "region", "id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), nullable=False)
    region: Mapped[str] = mapped_column(String(80), nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    citations: Mapped[list] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ImageInspection(Base):
    """Image-derived clues, not raw images or unredacted private metadata."""
    __tablename__ = "image_inspections"
    __table_args__ = (UniqueConstraint("article_id", "sha256", name="uq_image_article_sha"),
                      Index("ix_image_inspections_sha", "sha256"),
                      Index("ix_image_inspections_pixels", "pixel_sha256"),
                      Index("ix_image_inspections_article", "article_id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False)
    analyst_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    captured_article: Mapped[dict] = mapped_column(JSON, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pixel_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    visual_hash: Mapped[str | None] = mapped_column(String(16))
    format: Mapped[str] = mapped_column(String(8), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_clues: Mapped[dict] = mapped_column(JSON, nullable=False)
    method_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
