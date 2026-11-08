"""二/4 技能自评请求 Schema（D3-01 / D4-01）。

D4：新增两个向后兼容的可选字段（契约见 docs/api/recommendations.md §5）：
- export_authorized：允许向企业导出本人简历，默认 false（批量下载逐份校验）。
- available_period：学生可实习时间段，供二/7「时间要求」区间筛选（Q8 临时口径）。
旧请求体不带这两个字段时行为完全不变。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class SkillItem(BaseModel):
        skill_name: str = Field(..., min_length=1, max_length=64,
                                description="技能标签")
        level: int = Field(..., ge=0, le=4, description="熟练度 0-4 级")
        source: str = Field(default="self_assessment",
                            description="数据来源：本期仅 self_assessment")
        note: Optional[str] = Field(default=None, max_length=200,
                                    description="备注")

    class ProfileUpdateRequest(BaseModel):
        skills: List[SkillItem] = Field(..., max_length=50,
                                        description="技能自评列表（整表替换）")
        # D4：导出授权（默认 false；企业类型下载前逐份校验）
        export_authorized: bool = Field(
            default=False,
            description="是否允许向企业导出本人简历，默认 false（依赖 T-02 Q6/Q8 确认）",
        )
        # D4：可实习时间段（Q8 临时口径，长度与 jobs.internship_period 一致）
        available_period: Optional[str] = Field(
            default=None,
            max_length=100,
            description="可实习时间段（二/7「时间要求」临时口径，依赖 T-02 Q8 确认）",
        )

else:

    @dataclass
    class SkillItem:  # type: ignore[no-redef]
        skill_name: str
        level: int
        source: str = "self_assessment"
        note: Optional[str] = None

    @dataclass
    class ProfileUpdateRequest:  # type: ignore[no-redef]
        skills: List[Any]
        export_authorized: bool = False
        available_period: Optional[str] = None
