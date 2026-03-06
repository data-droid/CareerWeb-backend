import json
import re
from typing import Optional

from bs4 import BeautifulSoup


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def _is_login_wall(text: str) -> bool:
    lowered = text.lower()
    return "sign in" in lowered or "join now" in lowered


def _extract_title(soup: BeautifulSoup) -> Optional[str]:
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        return h1.get_text(strip=True)
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        return og_title["content"]
    title_tag = soup.find("title")
    if title_tag and title_tag.get_text(strip=True):
        return title_tag.get_text(strip=True)
    return None


def _extract_page_title(soup: BeautifulSoup) -> Optional[str]:
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        return og_title["content"]
    title_tag = soup.find("title")
    if title_tag and title_tag.get_text(strip=True):
        return title_tag.get_text(strip=True)
    return None


def _extract_company_from_title_text(title_text: Optional[str]) -> Optional[str]:
    if not title_text:
        return None
    hiring_match = re.match(r"^(.*?)\s+hiring\b", title_text, flags=re.IGNORECASE)
    if hiring_match:
        return _clean_text(hiring_match.group(1))
    parts = [part.strip() for part in title_text.split("|") if part.strip()]
    if len(parts) < 3:
        return None
    # Typical: "Role | Company | LinkedIn" -> use middle
    if parts[-1].lower() == "linkedin":
        return parts[1]
    return parts[-2]


def _extract_about_section(soup: BeautifulSoup) -> Optional[str]:
    headings = soup.find_all(["h2", "h3"])
    target = None
    for heading in headings:
        if heading.get_text(strip=True).lower() == "about the job":
            target = heading
            break
    if not target:
        return None

    texts = []
    for sibling in target.find_all_next():
        if sibling.name in ["h2", "h3"]:
            break
        if sibling.name in ["script", "style"]:
            continue
        snippet = sibling.get_text(" ", strip=True)
        if snippet:
            texts.append(snippet)
    combined = _clean_text(" ".join(texts))
    return combined or None


def _extract_show_more_markup(soup: BeautifulSoup) -> Optional[str]:
    nodes = soup.find_all(
        class_=lambda value: value and "show-more-less-html__markup" in value
    )
    texts = []
    for node in nodes:
        snippet = node.get_text(" ", strip=True)
        if snippet:
            texts.append(snippet)
    combined = _clean_text(" ".join(texts))
    return combined or None


def _extract_json_ld_description(soup: BeautifulSoup) -> Optional[str]:
    script_tags = soup.find_all("script", type="application/ld+json")
    for tag in script_tags:
        try:
            data = json.loads(tag.string or "")
        except Exception:
            continue
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("description"):
                    return _clean_text(item["description"])
        if isinstance(data, dict) and data.get("description"):
            return _clean_text(data["description"])
    return None


def _extract_json_ld_company(soup: BeautifulSoup) -> Optional[str]:
    script_tags = soup.find_all("script", type="application/ld+json")
    for tag in script_tags:
        try:
            data = json.loads(tag.string or "")
        except Exception:
            continue
        candidates = data if isinstance(data, list) else [data]
        for item in candidates:
            if not isinstance(item, dict):
                continue
            org = item.get("hiringOrganization") or item.get("organization")
            if isinstance(org, dict) and org.get("name"):
                return _clean_text(org.get("name"))
    return None


def _extract_company_from_og_description(soup: BeautifulSoup) -> Optional[str]:
    og_desc = soup.find("meta", property="og:description")
    if not og_desc or not og_desc.get("content"):
        return None
    content = _clean_text(og_desc["content"])
    match = re.match(r"^(.*?)\s+hiring\s+", content, flags=re.IGNORECASE)
    if match:
        return _clean_text(match.group(1))
    return None


def _extract_company_from_html_raw(html: str) -> Optional[str]:
    patterns = [
        r'"hiringOrganization"\s*:\s*\{[^}]*"name"\s*:\s*"([^"]+)"',
        r'"companyName"\s*:\s*"([^"]+)"',
        r'"company"\s*:\s*"([^"]+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if match:
            return _clean_text(match.group(1))
    return None


def _extract_company_from_about_section(soup: BeautifulSoup) -> Optional[str]:
    headings = soup.find_all(["h2", "h3"])
    target = None
    for heading in headings:
        if heading.get_text(strip=True).lower() == "about the company":
            target = heading
            break
    if not target:
        return None

    for sibling in target.find_all_next():
        if sibling.name in ["h2", "h3"]:
            break
        if sibling.name in ["script", "style"]:
            continue
        text = _clean_text(sibling.get_text(" ", strip=True))
        if text:
            return text.split("·")[0].strip()
    return None


def _extract_json_ld_posted_at(soup: BeautifulSoup) -> Optional[str]:
    script_tags = soup.find_all("script", type="application/ld+json")
    for tag in script_tags:
        try:
            data = json.loads(tag.string or "")
        except Exception:
            continue
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("datePosted"):
                    return _clean_text(item["datePosted"])
        if isinstance(data, dict) and data.get("datePosted"):
            return _clean_text(data["datePosted"])
    return None


def _extract_posted_at(text_blob: str) -> Optional[str]:
    head = text_blob[:2000]
    patterns = [
        r"\b(\d+\s+days?\s+ago)\b",
        r"\b(\d+\s+weeks?\s+ago)\b",
        r"\b(\d+\s+months?\s+ago)\b",
        r"\b(\d+\s+hours?\s+ago)\b",
        r"\b(\d+\s+minutes?\s+ago)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, head, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def parse_linkedin_job(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    text_blob = _clean_text(soup.get_text(" ", strip=True))
    title = _extract_title(soup)
    page_title = _extract_page_title(soup)
    company_name = _extract_company_from_title_text(page_title)
    if not company_name:
        company_name = _extract_json_ld_company(soup)
    if not company_name:
        company_name = _extract_company_from_og_description(soup)
    if not company_name:
        company_name = _extract_company_from_about_section(soup)
    if not company_name:
        company_name = _extract_company_from_html_raw(html)
    body = _extract_about_section(soup)
    if not body:
        body = _extract_show_more_markup(soup)
    if not body:
        og_desc = soup.find("meta", property="og:description")
        if og_desc and og_desc.get("content"):
            body = _clean_text(og_desc["content"])
    if not body:
        body = _extract_json_ld_description(soup)

    if not title or not body:
        if _is_login_wall(text_blob):
            return {"fallback": "manual", "reason": "login_required"}
        return {"fallback": "manual", "reason": "parse_failed"}

    posted_at = _extract_json_ld_posted_at(soup) or _extract_posted_at(text_blob)

    return {
        "title": title,
        "body": body,
        "companyName": company_name,
        "postedAt": posted_at,
    }
