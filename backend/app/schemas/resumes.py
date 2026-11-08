"""二/5 简历请求 Schema（D3-01）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class ProjectItem(BaseModel):
        title: str = Field(..., min_length=1, max_length=80, description="项目名称")
        description: str = Field(default="", max_length=300, description="项目描述")

    class ResumeCreateRequest(BaseModel):
        title: str = Field(..., min_length=1, max_length=80, description="简历标题")
        summary: str = Field(..., min_length=1, max_length=400, description="个人简介")
        skills: List[str] = Field(..., max_length=20, description="技能列表")
        projects: List[ProjectItem] = Field(default_factory=list, max_length=8,
                                            description="项目经历")
        education: str = Field(default="", max_length=120, description="教育经历")

else:

    @dataclass
    class ProjectItem:  # type: ignore[no-redef]
        title: str
        description: str = ""

    @dataclass
    class ResumeCreateRequest:  # type: ignore[no-redef]
        title: str
        summary: str
        skills: List[str]
        projects: List[Dict[str, Any]] = field(default_factory=list)
        education: str = ""
