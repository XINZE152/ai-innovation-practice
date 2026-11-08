"""二/7 推荐 / 定制简历 / 批量下载请求 Schema（D4-01）。

Pydantic 优先；依赖缺失时 dataclass 回退。本层只声明类型与结构，
数值范围 / 长度 / 数量 / 格式一律由 recommendation_service._validate_* 统一
校验（2.1.1 第 124 行 + 2.4 第 4 条避免规则分叉）。若在此处加 ge/le/max_length，
FastAPI 会先于业务层返回原生 {"detail":...} 422，破坏契约承诺的统一 E_* 错误信封。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class RecommendQueryRequest(BaseModel):
        job_id: str = Field(..., description="岗位 ID（格式由业务层校验）")
        min_match_score: Optional[float] = Field(
            default=None, description="最低匹配度 0-1（范围由业务层校验）"
        )
        require_period_match: bool = Field(
            default=False, description="是否按时间区间淘汰（Q8 临时口径）"
        )
        limit: int = Field(default=20, description="返回上限 1-50（业务层校验）")
        student_ids: Optional[List[str]] = Field(
            default=None, description="可选限定候选学生 ID 列表（≤50 由业务层校验）"
        )

    class CustomResumeRequest(BaseModel):
        job_id: str = Field(..., description="岗位 ID")
        student_id: str = Field(..., description="学生用户 ID")

    class BatchDownloadRequest(BaseModel):
        job_id: str = Field(..., description="岗位 ID")
        student_ids: List[str] = Field(
            ..., description="待下载学生 ID 列表（非空、去重后 ≤50 由业务层校验）"
        )

else:

    @dataclass
    class RecommendQueryRequest:  # type: ignore[no-redef]
        job_id: str
        min_match_score: Optional[float] = None
        require_period_match: bool = False
        limit: int = 20
        student_ids: Optional[List[Any]] = None

    @dataclass
    class CustomResumeRequest:  # type: ignore[no-redef]
        job_id: str
        student_id: str

    @dataclass
    class BatchDownloadRequest:  # type: ignore[no-redef]
        job_id: str
        student_ids: List[Any] = field(default_factory=list)
