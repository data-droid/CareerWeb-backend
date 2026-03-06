from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class JobPostingCreate(BaseModel):
    url: Optional[str] = None
    title: str
    body: str
    postedAt: Optional[datetime] = None
    companyName: Optional[str] = None


class JobPostingPreviewRequest(BaseModel):
    url: str


class JobPostingUpdateRequest(BaseModel):
    url: str
    title: str
    body: str
    postedAt: Optional[datetime] = None
    companyName: Optional[str] = None


class JobPostingListItem(BaseModel):
    id: int
    companyName: Optional[str] = None
    title: str
    postedAt: Optional[datetime] = None
    url: Optional[str] = None
    notionUrl: Optional[str] = None
    createdAt: Optional[datetime] = None
    contentUpdatedAt: Optional[datetime] = None
    salaryRange: Optional[str] = None
    workType: Optional[str] = None
    hybridDaysOnsite: Optional[str] = None
    position: Optional[str] = None
    requiredSkills: Optional[str] = None
    preferredSkills: Optional[str] = None
    requiredExperience: Optional[str] = None
    hiringStatus: Optional[str] = None
    atsScore: Optional[int] = None
    atsFeedback: Optional[str] = None
    atsUpdatedAt: Optional[datetime] = None
