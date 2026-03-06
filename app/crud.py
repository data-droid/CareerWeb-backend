from datetime import datetime
from typing import Optional

from sqlmodel import Session, select

from .models import JobPosting


def find_duplicate_by_job_id(
    session: Session, job_id: str
) -> Optional[JobPosting]:
    statement = select(JobPosting).where(JobPosting.job_id == job_id)
    return session.exec(statement).first()


def create_job_posting(
    session: Session,
    title: str,
    body: str,
    url: Optional[str],
    job_id: str,
    hiring_status: Optional[str] = None,
    company_name: Optional[str] = None,
    posted_at: Optional[datetime] = None,
) -> JobPosting:
    created_at = datetime.utcnow()
    job = JobPosting(
        title=title,
        body=body,
        url=url,
        job_id=job_id,
        status="queued",
        hiring_status=hiring_status or "채용중",
        company_name=company_name,
        posted_at=posted_at,
        created_at=created_at,
        updated_at=created_at,
        content_updated_at=created_at,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def list_job_postings(session: Session) -> list[JobPosting]:
    statement = select(JobPosting).order_by(JobPosting.created_at.desc())
    return list(session.exec(statement).all())




def update_job_posting(
    session: Session,
    job: JobPosting,
    *,
    job_id: Optional[str] = None,
    title: Optional[str] = None,
    body: Optional[str] = None,
    url: Optional[str] = None,
    company_name: Optional[str] = None,
    posted_at: Optional[datetime] = None,
    salary_range: Optional[str] = None,
    work_type: Optional[str] = None,
    hybrid_days_onsite: Optional[str] = None,
    position: Optional[str] = None,
    required_skills: Optional[str] = None,
    preferred_skills: Optional[str] = None,
    required_experience: Optional[str] = None,
    notion_url: Optional[str] = None,
    status: Optional[str] = None,
    hiring_status: Optional[str] = None,
    ats_score: Optional[int] = None,
    ats_feedback: Optional[str] = None,
    ats_updated_at: Optional[datetime] = None,
    content_updated_at: Optional[datetime] = None,
) -> JobPosting:
    if job_id is not None:
        job.job_id = job_id
    if title is not None:
        job.title = title
    if body is not None:
        job.body = body
    if url is not None:
        job.url = url
    if company_name is not None:
        job.company_name = company_name
    if posted_at is not None:
        job.posted_at = posted_at
    if salary_range is not None:
        job.salary_range = salary_range
    if work_type is not None:
        job.work_type = work_type
    if hybrid_days_onsite is not None:
        job.hybrid_days_onsite = hybrid_days_onsite
    if position is not None:
        job.position = position
    if required_skills is not None:
        job.required_skills = required_skills
    if preferred_skills is not None:
        job.preferred_skills = preferred_skills
    if required_experience is not None:
        job.required_experience = required_experience
    if notion_url is not None:
        job.notion_url = notion_url
    if status is not None:
        job.status = status
    if hiring_status is not None:
        job.hiring_status = hiring_status
    if ats_score is not None:
        job.ats_score = ats_score
    if ats_feedback is not None:
        job.ats_feedback = ats_feedback
    if ats_updated_at is not None:
        job.ats_updated_at = ats_updated_at
    if content_updated_at is not None:
        job.content_updated_at = content_updated_at
    job.updated_at = datetime.utcnow()
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def get_job_posting(session: Session, job_id: int) -> Optional[JobPosting]:
    statement = select(JobPosting).where(JobPosting.id == job_id)
    return session.exec(statement).first()


def delete_job_posting(session: Session, job: JobPosting) -> None:
    session.delete(job)
    session.commit()
