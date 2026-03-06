from typing import Optional
from urllib.parse import urlparse


def extract_job_id(url: str) -> Optional[str]:
    if not url:
        return None
    parsed = urlparse(url)
    path_parts = [part for part in parsed.path.split("/") if part]
    if not path_parts:
        return None
    return path_parts[-1]
