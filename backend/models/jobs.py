from sqlalchemy import Column, Index, JSON, String, Integer, Boolean, DateTime, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from database import Base

class JobListing(Base):
    __tablename__ = 'job_listings'

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    indeed_id = Column(String, unique=True, nullable=False)
    title = Column(String, nullable=False)
    company = Column(String)
    source_url = Column(String)
    location = Column(String)
    description = Column(String, nullable=False)
    salary_range = Column(String)
    job_type = Column(String)
    target_role = Column(String, nullable=False, index=True)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now())

class JDKeyword(Base):
    __tablename__ = 'jd_keywords'

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    target_role = Column(String, nullable=False)
    keyword = Column(String, nullable=False)
    frequency = Column(Integer, server_default=text("1"))
    is_technical = Column(Boolean, server_default=text("true"))
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint('target_role', 'keyword', name='uq_jd_keywords_role_keyword'),
    )


class JobMarketSample(Base):
    """One immutable search observation. Legacy JDKeyword counts have no provenance."""
    __tablename__ = "job_market_samples"

    id = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    target_role = Column(String, nullable=False)
    location = Column(String, nullable=False)
    checked_at = Column(DateTime(timezone=True), nullable=False)
    boards = Column(JSON, nullable=False)
    complete = Column(Boolean, nullable=False)
    posting_ids = Column(JSON, nullable=False)
    keywords = Column(JSON, nullable=False)

    __table_args__ = (Index("ix_job_market_samples_role_time", "target_role", "checked_at"),)
