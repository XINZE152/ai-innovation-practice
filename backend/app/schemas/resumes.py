"""二/5 简历请求 Schema（D3-01；RESUME-UI-01 / RESUME-UI-02 扩展结构化与魔方定制字段）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


THEME_OPTIONS = ("blue", "teal", "purple", "amber", "rose", "gray")
BASIC_LAYOUT_OPTIONS = ("left", "center", "right")
DEFAULT_SECTION_ORDER = ("intro", "edu", "intern", "project", "skill", "review")


if _HAS_PYDANTIC:

    class ProjectItem(BaseModel):
        title: str = Field(..., min_length=1, max_length=80, description="项目名称")
        description: str = Field(default="", max_length=2000, description="项目描述")
        period: str = Field(default="", max_length=60, description="项目时间（可选）")

    class EducationItem(BaseModel):
        school: str = Field(..., min_length=1, max_length=80, description="学校名称")
        degree: str = Field(default="", max_length=40, description="学历，如 本科")
        major: str = Field(default="", max_length=60, description="专业")
        period: str = Field(default="", max_length=60, description="起止时间")
        description: str = Field(default="", max_length=600, description="学校简介/主干课程")

    class InternshipItem(BaseModel):
        company: str = Field(..., min_length=1, max_length=80, description="公司名称")
        role: str = Field(default="", max_length=60, description="岗位名称")
        period: str = Field(default="", max_length=60, description="起止时间")
        description: str = Field(default="", max_length=2000, description="实习描述")

    class CustomFieldItem(BaseModel):
        label: str = Field(default="", max_length=32, description="自定义字段名")
        value: str = Field(default="", max_length=160, description="自定义字段值")
        show_label: bool = Field(default=True, description="是否显示字段名标签")
        visible: bool = Field(default=True, description="是否显示该字段")

    class CustomSectionItem(BaseModel):
        title: str = Field(default="", max_length=80, description="条目标题")
        subtitle: str = Field(default="", max_length=60, description="副标题/角色")
        period: str = Field(default="", max_length=60, description="起止时间")
        description: str = Field(default="", max_length=400, description="条目描述")

    class CustomSection(BaseModel):
        id: str = Field(..., min_length=1, max_length=40, description="自定义模块唯一 ID")
        title: str = Field(..., min_length=1, max_length=40, description="自定义模块名称")
        visible: bool = Field(default=True, description="是否显示该模块")
        items: List[CustomSectionItem] = Field(default_factory=list, max_length=8,
                                               description="自定义模块条目列表")

    class ResumeCreateRequest(BaseModel):
        title: str = Field(..., min_length=1, max_length=80, description="简历标题")
        summary: str = Field(..., min_length=1, max_length=1000, description="个人简介")
        skills: List[str] = Field(..., max_length=30, description="技能列表")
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
        self_review: str = Field(default="", max_length=1500, description="自我评价")
        # RESUME-UI-02：模块可见性/排序、头部布局、自定义字段与自定义模块（全部可选）
        basic_layout: str = Field(default="right", max_length=16, description="头部布局 left/center/right")
        hide_photo: bool = Field(default=False, description="是否隐藏头像")
        hidden_fields: List[str] = Field(default_factory=list, max_length=10,
                                         description="隐藏的基础字段名")
        custom_fields: List[CustomFieldItem] = Field(default_factory=list, max_length=8,
                                                     description="自定义基础字段")
        hidden_sections: List[str] = Field(default_factory=list, max_length=20,
                                           description="隐藏的模块 key")
        section_order: List[str] = Field(default_factory=list, max_length=20,
                                         description="模块渲染顺序")
        custom_sections: List[CustomSection] = Field(default_factory=list, max_length=5,
                                                     description="自定义模块列表")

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
    class CustomFieldItem:  # type: ignore[no-redef]
        label: str = ""
        value: str = ""
        show_label: bool = True
        visible: bool = True

    @dataclass
    class CustomSectionItem:  # type: ignore[no-redef]
        title: str = ""
        subtitle: str = ""
        period: str = ""
        description: str = ""

    @dataclass
    class CustomSection:  # type: ignore[no-redef]
        id: str = ""
        title: str = ""
        visible: bool = True
        items: List[Dict[str, Any]] = field(default_factory=list)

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
        basic_layout: str = "right"
        hide_photo: bool = False
        hidden_fields: List[str] = field(default_factory=list)
        custom_fields: List[Dict[str, Any]] = field(default_factory=list)
        hidden_sections: List[str] = field(default_factory=list)
        section_order: List[str] = field(default_factory=list)
        custom_sections: List[Dict[str, Any]] = field(default_factory=list)
