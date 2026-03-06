from datetime import datetime
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import logging
import os
 

from dotenv import load_dotenv
import httpx
from sqlmodel import Session

from . import crud
from .db import engine, get_session, init_db
from .parsers import parse_linkedin_job
from .schemas import (
    JobPostingCreate,
    JobPostingListItem,
    JobPostingPreviewRequest,
    JobPostingUpdateRequest,
)
from .services import (
    analyze_ats,
    append_ats_to_notion,
    create_notion_page,
    extract_notion_page_id,
    fetch_notion_page_text,
    parse_job_fields,
    update_notion_page,
)
from .utils import extract_job_id

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("careerweb-backend")
logger.info("[config] NOTION_DATABASE_ID=%s", os.getenv("NOTION_DATABASE_ID"))

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


@app.post("/api/job-postings")
def submit_job_posting(
    payload: JobPostingCreate,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    logger.info("POST /api/job-postings called")
    if not payload.url:
        raise HTTPException(status_code=400, detail="url is required")

    job_id = extract_job_id(payload.url)
    if not job_id:
        raise HTTPException(status_code=400, detail="jobId not found in url")
    logger.info("Extracted job_id=%s", job_id)

    duplicate = crud.find_duplicate_by_job_id(session=session, job_id=job_id)
    if duplicate:
        logger.info("Duplicate found id=%s", duplicate.id)
        return {"status": "duplicate", "existingId": duplicate.id}

    job = crud.create_job_posting(
        session=session,
        title=payload.title,
        body=payload.body,
        url=payload.url,
        job_id=job_id,
        company_name=payload.companyName,
        posted_at=payload.postedAt,
    )
    logger.info("Queued job id=%s", job.id)
    background_tasks.add_task(
        process_job_posting,
        job_id=job.id,
        title=payload.title,
        body=payload.body,
        url=payload.url,
        posted_at_hint=payload.postedAt,
        company_name_hint=payload.companyName,
    )
    return {
        "status": "queued",
        "jobId": job.id,
        "companyName": job.company_name,
        "postedAt": job.posted_at,
    }


@app.post("/api/job-postings/preview")
def preview_job_posting(payload: JobPostingPreviewRequest):
    url = payload.url
    if not url:
        raise HTTPException(status_code=400, detail="url is required")
    if "linkedin.com" not in url:
        logger.info("Preview unsupported domain url=%s", url)
        return {"fallback": "manual", "reason": "unsupported_domain", "url": url}

    def fetch_html(headers: dict = None):
        response = httpx.get(
            url,
            headers=headers,
            timeout=15.0,
            follow_redirects=True,
        )
        response.raise_for_status()
        return response

    try:
        response = fetch_html(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/123.0.0.0 Safari/537.36"
                )
            }
        )
        logger.info(
            "Preview fetched url=%s status=%s bytes=%s",
            url,
            response.status_code,
            len(response.text),
        )
    except Exception:
        logger.warning("Preview fetch failed url=%s", url)
        return {"fallback": "manual", "reason": "fetch_failed", "url": url}

    parsed = parse_linkedin_job(response.text)
    if parsed.get("fallback"):
        logger.info(
            "Preview parse fallback url=%s reason=%s retry_without_headers",
            url,
            parsed.get("reason"),
        )
        try:
            response = fetch_html(None)
            logger.info(
                "Preview fetched (no headers) url=%s status=%s bytes=%s",
                url,
                response.status_code,
                len(response.text),
            )
            parsed = parse_linkedin_job(response.text)
        except Exception:
            pass
        if parsed.get("fallback"):
            logger.info(
                "Preview parse fallback url=%s reason=%s",
                url,
                parsed.get("reason"),
            )
            return {
                "fallback": "manual",
                "reason": parsed.get("reason"),
                "url": url,
            }

    logger.info("Preview parse success url=%s title=%s", url, parsed.get("title"))
    return {
        "title": parsed.get("title"),
        "body": parsed.get("body"),
        "companyName": parsed.get("companyName"),
        "postedAt": parsed.get("postedAt"),
        "url": url,
    }


@app.put("/api/job-postings/{job_id}", response_model=JobPostingListItem)
def update_job_posting(
    job_id: int,
    payload: JobPostingUpdateRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    job = crud.get_job_posting(session=session, job_id=job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")

    should_recompute_ats = has_body_changed(job.body, payload.body)

    job_id_from_url = extract_job_id(payload.url)
    if job_id_from_url and job_id_from_url != job.job_id:
        duplicate = crud.find_duplicate_by_job_id(session=session, job_id=job_id_from_url)
        if duplicate and duplicate.id != job.id:
            raise HTTPException(status_code=409, detail="duplicate job posting")
        job.job_id = job_id_from_url

    parsed = parse_job_fields(title=payload.title, body=payload.body)
    if payload.postedAt:
        parsed["postedAt"] = payload.postedAt
    if payload.companyName:
        parsed["companyName"] = payload.companyName

    crud.update_job_posting(
        session=session,
        job=job,
        job_id=job.job_id,
        title=payload.title,
        body=payload.body,
        url=payload.url,
        company_name=parsed.get("companyName"),
        posted_at=parsed.get("postedAt"),
        salary_range=parsed.get("salaryRange"),
        work_type=parsed.get("workType"),
        hybrid_days_onsite=parsed.get("hybridDaysOnsite"),
        position=parsed.get("position"),
        required_skills=parsed.get("requiredSkills"),
        preferred_skills=parsed.get("preferredSkills"),
        required_experience=parsed.get("requiredExperience"),
        status="completed",
        content_updated_at=datetime.utcnow(),
    )

    notion_token = os.getenv("NOTION_TOKEN")
    notion_database_id = os.getenv("NOTION_DATABASE_ID")
    if notion_token and job.notion_url:
        notion_page_id = extract_notion_page_id(job.notion_url)
        if notion_page_id:
            try:
                from notion_client import Client as NotionClient

                notion = NotionClient(auth=notion_token)
                update_notion_page(
                    notion=notion,
                    page_id=notion_page_id,
                    title=payload.title,
                    url=payload.url,
                    body=payload.body,
                    parsed=parsed,
                )
            except Exception as exc:
                logger.warning("Notion update failed: %s", exc)
    elif notion_token and notion_database_id:
        notion_url = create_notion_page(
            title=payload.title, url=payload.url, body=payload.body, parsed=parsed
        )
        if notion_url:
            crud.update_job_posting(session=session, job=job, notion_url=notion_url)

    if should_recompute_ats:
        background_tasks.add_task(process_ats_update, job_id=job.id)

    return JobPostingListItem(
        id=job.id,
        companyName=job.company_name,
        title=job.title,
        postedAt=job.posted_at,
        url=job.url,
        notionUrl=job.notion_url,
        createdAt=job.created_at,
        contentUpdatedAt=job.content_updated_at,
        salaryRange=job.salary_range,
        workType=job.work_type,
        hybridDaysOnsite=job.hybrid_days_onsite,
        position=job.position,
        requiredSkills=job.required_skills,
        preferredSkills=job.preferred_skills,
        requiredExperience=job.required_experience,
        hiringStatus=job.hiring_status,
        atsScore=job.ats_score,
        atsFeedback=job.ats_feedback,
        atsUpdatedAt=job.ats_updated_at,
    )


def has_body_changed(existing_body: str, incoming_body: str) -> bool:
    def normalize(text: str) -> str:
        return " ".join((text or "").split())

    return normalize(existing_body) != normalize(incoming_body)


def process_ats_update(*, job_id: int) -> None:
    with Session(engine) as session:
        job = crud.get_job_posting(session=session, job_id=job_id)
        if not job:
            logger.warning("ATS update skipped: job id=%s not found", job_id)
            return
        resume_url = os.getenv("RESUME_NOTION_URL")
        notion_token = os.getenv("NOTION_TOKEN")
        if not resume_url or not notion_token:
            logger.info("ATS update skipped: resume/notion not configured")
            return
        job_page_id = extract_notion_page_id(job.notion_url or "")
        resume_page_id = extract_notion_page_id(resume_url)
        if not job_page_id or not resume_page_id:
            logger.info("ATS update skipped: notion page id missing")
            return

        try:
            from notion_client import Client as NotionClient

            notion = NotionClient(auth=notion_token)
            resume_text = fetch_notion_page_text(notion, resume_page_id)
            ats = analyze_ats(title=job.title, body=job.body, resume_text=resume_text)
            append_ats_to_notion(notion=notion, page_id=job_page_id, ats=ats)
        except Exception as exc:
            logger.warning("ATS update failed: %s", exc)
            return

        crud.update_job_posting(
            session=session,
            job=job,
            ats_score=ats.get("score"),
            ats_feedback="\n".join([str(item) for item in (ats.get("gaps") or [])]),
            ats_updated_at=datetime.utcnow(),
        )


@app.get("/api/job-postings", response_model=list[JobPostingListItem])
def list_job_postings(session: Session = Depends(get_session)):
    logger.info("GET /api/job-postings called")
    rows = crud.list_job_postings(session=session)
    return [
        JobPostingListItem(
            id=row.id,
            companyName=row.company_name,
            title=row.title,
            postedAt=row.posted_at,
            url=row.url,
            notionUrl=row.notion_url,
            createdAt=row.created_at,
            contentUpdatedAt=row.content_updated_at,
            salaryRange=row.salary_range,
            workType=row.work_type,
            hybridDaysOnsite=row.hybrid_days_onsite,
            position=row.position,
            requiredSkills=row.required_skills,
            preferredSkills=row.preferred_skills,
            requiredExperience=row.required_experience,
            hiringStatus=row.hiring_status,
            atsScore=row.ats_score,
            atsFeedback=row.ats_feedback,
            atsUpdatedAt=row.ats_updated_at,
        )
        for row in rows
    ]


@app.post("/api/job-postings/{job_id}/close")
def close_job_posting(job_id: int, session: Session = Depends(get_session)):
    job = crud.get_job_posting(session=session, job_id=job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    crud.update_job_posting(session=session, job=job, hiring_status="종료")
    return {"status": "closed", "jobId": job_id}


@app.post("/api/job-postings/{job_id}/ats")
def recompute_ats(job_id: int, session: Session = Depends(get_session)):
    job = crud.get_job_posting(session=session, job_id=job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")

    resume_url = os.getenv("RESUME_NOTION_URL")
    if not resume_url:
        raise HTTPException(status_code=400, detail="resume url not configured")
    if not os.getenv("NOTION_TOKEN"):
        raise HTTPException(status_code=400, detail="notion token not configured")

    job_page_id = extract_notion_page_id(job.notion_url or "")
    resume_page_id = extract_notion_page_id(resume_url)
    if not job_page_id or not resume_page_id:
        raise HTTPException(status_code=400, detail="notion page id not found")

    try:
        from notion_client import Client as NotionClient

        notion = NotionClient(auth=os.getenv("NOTION_TOKEN"))
        resume_text = fetch_notion_page_text(notion, resume_page_id)
        ats = analyze_ats(title=job.title, body=job.body, resume_text=resume_text)
        append_ats_to_notion(notion=notion, page_id=job_page_id, ats=ats)
    except Exception as exc:
        logger.warning("ATS analysis failed: %s", exc)
        raise HTTPException(status_code=500, detail="ats analysis failed")

    crud.update_job_posting(
        session=session,
        job=job,
        ats_score=ats.get("score"),
        ats_feedback="\n".join([str(item) for item in (ats.get("gaps") or [])]),
        ats_updated_at=datetime.utcnow(),
    )
    return {"status": "completed", "jobId": job_id}


def process_job_posting(
    *,
    job_id: int,
    title: str,
    body: str,
    url: str,
    posted_at_hint: Optional[datetime],
    company_name_hint: Optional[str] = None,
) -> None:
    logger.info("Processing job id=%s", job_id)
    with Session(engine) as session:
        job = crud.get_job_posting(session=session, job_id=job_id)
        if not job:
            logger.warning("Job id=%s not found", job_id)
            return

        parsed = parse_job_fields(title=title, body=body)
        if posted_at_hint:
            parsed["postedAt"] = posted_at_hint
        if company_name_hint:
            parsed["companyName"] = company_name_hint
        logger.info("Parsed fields for job id=%s", job_id)
        notion_url = create_notion_page(
            title=title, url=url, body=body, parsed=parsed
        )

        if not notion_url:
            logger.warning("Notion failed for job id=%s, deleting", job_id)
            crud.delete_job_posting(session=session, job=job)
            return

        resume_url = os.getenv("RESUME_NOTION_URL")
        ats_score = None
        ats_feedback = None
        if resume_url:
            notion = None
            resume_page_id = extract_notion_page_id(resume_url)
            job_page_id = extract_notion_page_id(notion_url)
            if resume_page_id and job_page_id:
                from notion_client import Client as NotionClient

                notion = NotionClient(auth=os.getenv("NOTION_TOKEN"))
                resume_text = fetch_notion_page_text(notion, resume_page_id)
                try:
                    ats = analyze_ats(title=title, body=body, resume_text=resume_text)
                    ats_score = ats.get("score")
                    ats_feedback = "\n".join(
                        [str(item) for item in (ats.get("gaps") or [])]
                    )
                    append_ats_to_notion(notion=notion, page_id=job_page_id, ats=ats)
                except Exception as exc:
                    logger.warning("ATS analysis failed: %s", exc)

        logger.info("Notion saved for job id=%s url=%s", job_id, notion_url)
        crud.update_job_posting(
            session=session,
            job=job,
            company_name=parsed.get("companyName"),
            posted_at=parsed.get("postedAt"),
            salary_range=parsed.get("salaryRange"),
            work_type=parsed.get("workType"),
            hybrid_days_onsite=parsed.get("hybridDaysOnsite"),
            position=parsed.get("position"),
            required_skills=parsed.get("requiredSkills"),
            preferred_skills=parsed.get("preferredSkills"),
            required_experience=parsed.get("requiredExperience"),
            notion_url=notion_url,
            ats_score=ats_score,
            ats_feedback=ats_feedback,
            ats_updated_at=datetime.utcnow() if ats_score is not None else None,
            status="completed",
        )


