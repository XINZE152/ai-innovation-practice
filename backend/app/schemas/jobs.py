"""R-02 请求 Schema（D2-01）。

Pydantic 优先；依赖缺失时 dataclass 回退。业务校验统一复用
app.services.job_service.validate_job_payload，避免规则分叉（2.4 第 4 条）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class JobCreateRequest(BaseModel):
        company_name: str = Field(
            ..., min_length=2, max_length=100, description="企业名称"
        )
        position_name: str = Field(
            ..., min_length=2, max_length=100, description="岗位名称"
        )
        jd_text: str = Field(
            ..., min_length=30, max_length=20000, description="岗位描述原文"
        )
        internship_period: Optional[str] = Field(
            default=None,
            max_length=100,
            description="可实习时间段（二/7「时间要求」临时口径，依赖 T-02 Q8 确认）",
        )

else:

    @dataclass
    class JobCreateRequest:  # type: ignore[no-redef]
        company_name: str
        position_name: str
        jd_text: str
        internship_period: Optional[str] = None
