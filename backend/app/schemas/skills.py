"""R-03 请求 Schema（D2-01）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class SkillAnalyzeRequest(BaseModel):
        jd_text: str = Field(
            ..., min_length=30, max_length=20000, description="待分析的岗位描述原文"
        )
        job_id: Optional[str] = Field(
            default=None, description="可选：关联 R-02 已创建的岗位 ID"
        )

else:

    @dataclass
    class SkillAnalyzeRequest:  # type: ignore[no-redef]
        jd_text: str
        job_id: Optional[str] = None
