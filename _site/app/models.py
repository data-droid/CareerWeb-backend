from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class JobPosting(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: Optional[str] = Field(default=None, index=True)
    company_name: Optional[str] = None
    title: str
    url: Optional[str] = None
    body: str
    posted_at: Optional[datetime] = None
    salary_range: Optional[str] = None
    work_type: Optional[str] = None
    hybrid_days_onsite: Optional[str] = None
    position: Optional[str] = None
    required_skills: Optional[str] = None
    preferred_skills: Optional[str] = None
    required_experience: Optional[str] = None
    notion_url: Optional[str] = None
    ats_score: Optional[int] = None
    ats_feedback: Optional[str] = None
    ats_updated_at: Optional[datetime] = None
    status: str = "queued"
    hiring_status: str = "채용중"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    content_updated_at: Optional[datetime] = None
