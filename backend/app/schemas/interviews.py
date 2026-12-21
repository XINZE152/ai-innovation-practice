"""二/6 模拟面试请求 Schema（D3-01）。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:
    from pydantic import BaseModel, Field

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False


if _HAS_PYDANTIC:

    class InterviewCreateRequest(BaseModel):
        resume_id: Optional[str] = Field(default=None,
                                         description="可选：关联简历 ID")
        mode: Optional[str] = Field(default="voice",
                                    description="可选：面试模式 voice(电话语音) / video(轻视频)")

    class AnswerRequest(BaseModel):
        question_id: str = Field(..., min_length=1, max_length=64,
                                 description="问题 ID")
        answer_text: str = Field(..., min_length=2, max_length=4000,
                                 description="作答文本")

else:

    @dataclass
    class InterviewCreateRequest:  # type: ignore[no-redef]
        resume_id: Optional[str] = None
        mode: Optional[str] = "voice"

    @dataclass
    class AnswerRequest:  # type: ignore[no-redef]
        question_id: str
        answer_text: str
