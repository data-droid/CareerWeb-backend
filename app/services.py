import json
import logging
import os
from datetime import datetime
from typing import Optional

import httpx
from google import genai
from notion_client import Client as NotionClient

logger = logging.getLogger("careerweb-backend")

def normalize_to_text(value: Optional[object]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, list):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    text = str(value).strip()
    return text or None


def format_work_type(work_type: Optional[str], hybrid_days: Optional[str]) -> Optional[str]:
    if not work_type:
        return None
    if work_type.lower() == "hybrid" and hybrid_days:
        return f"Hybrid ({hybrid_days} days onsite)"
    return work_type


def extract_notion_page_id(notion_url: str) -> Optional[str]:
    if not notion_url:
        return None
    parts = notion_url.split("-")
    if not parts:
        return None
    candidate = parts[-1].split("?")[0]
    if len(candidate) == 32:
        return candidate
    return None


def collect_rich_text(block: dict) -> str:
    rich_text = block.get("rich_text") or []
    return " ".join(item.get("plain_text", "") for item in rich_text).strip()


def fetch_notion_page_text(notion: NotionClient, page_id: str) -> str:
    lines = []
    cursor = None
    while True:
        response = notion.blocks.children.list(block_id=page_id, start_cursor=cursor)
        for block in response.get("results", []):
            block_type = block.get("type")
            content = block.get(block_type, {})
            text = collect_rich_text(content)
            if text:
                lines.append(text)
        if not response.get("has_more"):
            break
        cursor = response.get("next_cursor")
    return "\n".join(lines).strip()


def call_gemini(prompt: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY missing")
    model_id = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_id,
        contents=prompt,
        config={
            "temperature": 0.2,
            "max_output_tokens": 1024,
        },
    )
    text = getattr(response, "text", "") or ""
    if not text:
        raise ValueError("Empty Gemini response")
    return text


def format_job_body(title: str, body: str) -> str:
    prompt = (
        "You are a helpful editor. Rewrite the job posting body into a clear, "
        "well-structured summary in Korean. Use short sections with headings and "
        "bullet points. Organize using these headings where possible: 역할, 자격요건, "
        "우대사항, 배네핏. Preserve all factual details and do not add new info. "
        "Output plain text only in Korean.\n\n"
        f"Job Title: {title}\n\nJob Posting:\n{body}\n"
    )
    try:
        formatted = call_gemini(prompt)
        return formatted.strip() or body
    except Exception:
        return body


def analyze_ats(*, title: str, body: str, resume_text: str) -> dict:
    prompt = (
        "You are an ATS reviewer. Return JSON with fields: "
        "score (0-100 integer), gaps (array of short strings), suggestions (array). "
        "Use only information from the resume and job posting.\n\n"
        f"Job Title: {title}\n\nJob Posting:\n{body}\n\nResume:\n{resume_text}\n"
    )
    text = call_gemini(prompt)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        json_start = text.find("{")
        json_end = text.rfind("}")
        if json_start == -1 or json_end == -1:
            raise ValueError("Invalid ATS response")
        parsed = json.loads(text[json_start : json_end + 1])
    return parsed

def parse_job_fields(title: str, body: str) -> dict:
    """
    Best-effort parsing. Uses Gemini if configured, otherwise returns empty fields.
    """
    company_hint = extract_company_from_title(title)
    prompt = (
        "Extract the following fields from the job posting in JSON: "
        "salaryRange, workType (Remote, Onsite, Hybrid), "
        "hybridDaysOnsite (number of onsite days if Hybrid), "
        "postedAt, position, requiredSkills, preferredSkills, requiredExperience. "
        "If unknown, use null.\n\n"
        f"Title: {title}\n\nBody:\n{body}\n"
    )

    try:
        text = call_gemini(prompt)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            json_start = text.find("{")
            json_end = text.rfind("}")
            if json_start == -1 or json_end == -1:
                raise ValueError("Invalid LLM response")
            parsed = json.loads(text[json_start : json_end + 1])
    except Exception as exc:
        logger.warning("LLM parse failed: %s", exc)
        return {
            "companyName": None,
            "salaryRange": None,
            "workType": None,
            "hybridDaysOnsite": None,
            "postedAt": None,
            "position": None,
            "requiredSkills": None,
            "preferredSkills": None,
            "requiredExperience": None,
        }

    parsed["companyName"] = normalize_to_text(company_hint)
    parsed["salaryRange"] = normalize_to_text(parsed.get("salaryRange"))
    parsed["workType"] = normalize_to_text(parsed.get("workType"))
    parsed["hybridDaysOnsite"] = normalize_to_text(parsed.get("hybridDaysOnsite"))
    parsed["position"] = normalize_to_text(parsed.get("position"))
    parsed["requiredSkills"] = normalize_to_text(parsed.get("requiredSkills"))
    parsed["preferredSkills"] = normalize_to_text(parsed.get("preferredSkills"))
    parsed["requiredExperience"] = normalize_to_text(parsed.get("requiredExperience"))

    posted_at = parsed.get("postedAt")
    try:
        if posted_at:
            parsed["postedAt"] = datetime.fromisoformat(posted_at)
    except Exception:
        parsed["postedAt"] = None

    return parsed


def extract_company_from_title(title: str) -> Optional[str]:
    if not title:
        return None
    separators = [" | ", " - ", " — ", " – "]
    for sep in separators:
        if sep in title:
            parts = [part.strip() for part in title.split(sep) if part.strip()]
            if len(parts) >= 2:
                return parts[1]
    return None


def create_notion_page(
    *,
    title: str,
    url: Optional[str],
    body: str,
    parsed: dict,
) -> Optional[str]:
    token = os.getenv("NOTION_TOKEN")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not token or not database_id:
        logger.info("NOTION_TOKEN or NOTION_DATABASE_ID missing, skipping Notion")
        return None

    notion = NotionClient(auth=token)
    formatted_work_type = format_work_type(
        parsed.get("workType"), parsed.get("hybridDaysOnsite")
    )
    properties = build_notion_properties(
        title=title,
        url=url,
        parsed=parsed,
        formatted_work_type=formatted_work_type,
    )
    summary_lines = build_summary_lines(parsed, formatted_work_type)
    formatted_body = format_job_body(title=title, body=body)
    children = build_notion_children(
        formatted_body=formatted_body, raw_body=body, summary_lines=summary_lines
    )

    page = notion.pages.create(
        parent={"database_id": database_id},
        properties=properties,
    )
    page_id = page.get("id")
    if page_id:
        append_children_in_batches(notion, page_id, children)
    return page.get("url")


def build_notion_properties(
    *, title: str, url: Optional[str], parsed: dict, formatted_work_type: Optional[str]
) -> dict:
    properties = {
        "Name": {"title": [{"text": {"content": title}}]},
    }
    if url:
        properties["URL"] = {"url": url}
    if parsed.get("companyName"):
        properties["Company"] = {"rich_text": [{"text": {"content": parsed["companyName"]}}]}
    if parsed.get("salaryRange"):
        properties["SalaryRange"] = {"rich_text": [{"text": {"content": parsed["salaryRange"]}}]}
    if formatted_work_type:
        properties["WorkType"] = {"rich_text": [{"text": {"content": formatted_work_type}}]}
    if parsed.get("position"):
        properties["Position"] = {"rich_text": [{"text": {"content": parsed["position"]}}]}
    if parsed.get("requiredSkills"):
        properties["RequiredSkills"] = {"rich_text": [{"text": {"content": parsed["requiredSkills"]}}]}
    if parsed.get("preferredSkills"):
        properties["PreferredSkills"] = {"rich_text": [{"text": {"content": parsed["preferredSkills"]}}]}
    if parsed.get("requiredExperience"):
        properties["RequiredExperience"] = {"rich_text": [{"text": {"content": parsed["requiredExperience"]}}]}
    if parsed.get("postedAt"):
        try:
            properties["PostedAt"] = {"date": {"start": parsed["postedAt"].isoformat()}}
        except Exception:
            pass
    return properties


def build_summary_lines(parsed: dict, formatted_work_type: Optional[str]) -> list[str]:
    summary_lines = []
    if parsed.get("companyName"):
        summary_lines.append(f"Company: {parsed['companyName']}")
    if parsed.get("position"):
        summary_lines.append(f"Position: {parsed['position']}")
    if formatted_work_type:
        summary_lines.append(f"Work Type: {formatted_work_type}")
    if parsed.get("salaryRange"):
        summary_lines.append(f"Salary Range: {parsed['salaryRange']}")
    if parsed.get("requiredSkills"):
        summary_lines.append(f"Required Skills: {parsed['requiredSkills']}")
    if parsed.get("preferredSkills"):
        summary_lines.append(f"Preferred Skills: {parsed['preferredSkills']}")
    if parsed.get("requiredExperience"):
        summary_lines.append(f"Required Experience: {parsed['requiredExperience']}")
    if parsed.get("postedAt"):
        summary_lines.append(f"Posted At: {parsed['postedAt'].date().isoformat()}")
    if not summary_lines:
        summary_lines.append("Summary: extracted fields not available.")
    return summary_lines


def build_notion_children(
    *, formatted_body: str, raw_body: str, summary_lines: list[str]
) -> list[dict]:
    children = []
    for chunk in chunk_text(formatted_body):
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"text": {"content": chunk}}]},
            }
        )
    children.append(
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"text": {"content": "원문"}}]},
        }
    )
    for block in build_raw_body_blocks(raw_body):
        children.append(block)
    return children


def chunk_text(text: str, max_len: int = 1800) -> list[str]:
    normalized = (text or "").strip()
    if not normalized:
        return ["-"]
    return [normalized[i : i + max_len] for i in range(0, len(normalized), max_len)]


def build_raw_body_blocks(raw_body: str) -> list[dict]:
    blocks = []
    normalized = (raw_body or "").strip()
    if not normalized:
        return [
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"text": {"content": "-"}}]},
            }
        ]

    paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
    if not paragraphs:
        paragraphs = [normalized]

    for paragraph in paragraphs:
        for chunk in chunk_text(paragraph):
            blocks.append(
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"text": {"content": chunk}}]},
                }
            )
    return blocks


def append_children_in_batches(
    notion: NotionClient, page_id: str, children: list[dict], batch_size: int = 80
) -> None:
    if not children:
        return
    for start in range(0, len(children), batch_size):
        notion.blocks.children.append(
            block_id=page_id, children=children[start : start + batch_size]
        )


def update_notion_page(
    *,
    notion: NotionClient,
    page_id: str,
    title: str,
    url: Optional[str],
    body: str,
    parsed: dict,
) -> None:
    formatted_work_type = format_work_type(
        parsed.get("workType"), parsed.get("hybridDaysOnsite")
    )
    properties = build_notion_properties(
        title=title,
        url=url,
        parsed=parsed,
        formatted_work_type=formatted_work_type,
    )
    summary_lines = build_summary_lines(parsed, formatted_work_type)
    formatted_body = format_job_body(title=title, body=body)
    children = build_notion_children(
        formatted_body=formatted_body, raw_body=body, summary_lines=summary_lines
    )

    notion.pages.update(page_id=page_id, properties=properties)

    cursor = None
    while True:
        response = notion.blocks.children.list(block_id=page_id, start_cursor=cursor)
        for block in response.get("results", []):
            try:
                notion.blocks.delete(block_id=block["id"])
            except Exception:
                pass
        if not response.get("has_more"):
            break
        cursor = response.get("next_cursor")

    append_children_in_batches(notion, page_id, children)


def append_ats_to_notion(*, notion: NotionClient, page_id: str, ats: dict) -> None:
    score = ats.get("score")
    gaps = ats.get("gaps") or []
    suggestions = ats.get("suggestions") or []

    blocks = [
        {
            "object": "block",
            "type": "heading_3",
            "heading_3": {"rich_text": [{"text": {"content": "ATS Analysis"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {
                "rich_text": [
                    {"text": {"content": f"Score: {score}" if score is not None else "Score: N/A"}}
                ]
            },
        },
    ]

    if gaps:
        blocks.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"text": {"content": "Gaps"}}]},
            }
        )
        blocks.extend(
            {
                "object": "block",
                "type": "bulleted_list_item",
                "bulleted_list_item": {
                    "rich_text": [{"text": {"content": str(item)}}]
                },
            }
            for item in gaps
        )

    if suggestions:
        blocks.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"text": {"content": "Suggestions"}}]},
            }
        )
        blocks.extend(
            {
                "object": "block",
                "type": "bulleted_list_item",
                "bulleted_list_item": {
                    "rich_text": [{"text": {"content": str(item)}}]
                },
            }
            for item in suggestions
        )

    notion.blocks.children.append(block_id=page_id, children=blocks)
