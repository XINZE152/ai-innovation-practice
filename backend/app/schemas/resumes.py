"""二/5 简历请求 Schema（D3-01；RESUME-UI-01 扩展结构化字段）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


THEME_OPTIONS = ("blue", "teal", "purple", "amber", "rose", "gray")


if _HAS_PYDANTIC:

    class ProjectItem(BaseModel):
        title: str = Field(..., min_length=1, max_length=80, description="项目名称")
        description: str = Field(default="", max_length=300, description="项目描述")
        period: str = Field(default="", max_length=60, description="项目时间（可选）")

    class EducationItem(BaseModel):
        school: str = Field(..., min_length=1, max_length=80, description="学校名称")
        degree: str = Field(default="", max_length=40, description="学历，如 本科")
        major: str = Field(default="", max_length=60, description="专业")
        period: str = Field(default="", max_length=60, description="起止时间")
        description: str = Field(default="", max_length=300, description="学校简介/主干课程")

    class InternshipItem(BaseModel):
        company: str = Field(..., min_length=1, max_length=80, description="公司名称")
        role: str = Field(default="", max_length=60, description="岗位名称")
        period: str = Field(default="", max_length=60, description="起止时间")
        description: str = Field(default="", max_length=600, description="实习描述")

    class ResumeCreateRequest(BaseModel):
        title: str = Field(..., min_length=1, max_length=80, description="简历标题")
        summary: str = Field(..., min_length=1, max_length=400, description="个人简介")
        skills: List[str] = Field(..., max_length=20, description="技能列表")
        projects: List[ProjectItem] = Field(default_factory=list, max_length=8,
                                            description="项目经历")
        education: str = Field(default="", max_length=120, description="教育经历（旧字段，兼容）")
        # RESUME-UI-01：魔方风格结构化字段，全部可选，向后兼容
        name: str = Field(default="", max_length=40, description="姓名")
        phone: str = Field(default="", max_length=40, description="联系电话")
        email: str = Field(default="", max_length=120, description="邮箱")
        github: str = Field(default="", max_length=200, description="GitHub / 个人主页")
        photo: str = Field(default="", max_length=4_000_000,
                           description="头像 data URL（image/png|jpeg|webp，解码后 ≤2MB）")
        theme: str = Field(default="blue", max_length=16, description="主题色枚举")
        education_items: List[EducationItem] = Field(default_factory=list, max_length=6,
                                                      description="结构化教育经历")
        internships: List[InternshipItem] = Field(default_factory=list, max_length=8,
                                                  description="实习经历")
        self_review: str = Field(default="", max_length=600, description="自我评价")

else:

    @dataclass
    class ProjectItem:  # type: ignore[no-redef]
        title: str
        description: str = ""
        period: str = ""

    @dataclass
    class EducationItem:  # type: ignore[no-redef]
        school: str
        degree: str = ""
        major: str = ""
        period: str = ""
        description: str = ""

    @dataclass
    class InternshipItem:  # type: ignore[no-redef]
        company: str
        role: str = ""
        period: str = ""
        description: str = ""

    @dataclass
    class ResumeCreateRequest:  # type: ignore[no-redef]
        title: str
        summary: str
        skills: List[str]
        projects: List[Dict[str, Any]] = field(default_factory=list)
        education: str = ""
        name: str = ""
        phone: str = ""
        email: str = ""
        github: str = ""
        photo: str = ""
        theme: str = "blue"
        education_items: List[Dict[str, Any]] = field(default_factory=list)
        internships: List[Dict[str, Any]] = field(default_factory=list)
        self_review: str = ""
