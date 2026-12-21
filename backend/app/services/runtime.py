"""运行时容器（D2-01 / D3-01 / D4-01 / D5-01 / D6-01）：把各业务服务与令牌服务组合成单一依赖入口。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.services.auth_service import AuthService, TokenService
from app.services.interview_service import InterviewService
from app.services.job_service import JobService
from app.services.llm_provider import SkillAnalyzer
from app.services.profile_service import ProfileService
from app.services.recommendation_service import RecommendationService
from app.services.resume_service import ResumeService
from app.services.usage_events import UsageEventStore
from app.services.usage_service import UsageExportService


@dataclass
class Runtime:
    settings: Settings
    auth: AuthService
    jobs: JobService
    skills: SkillAnalyzer
    profile: ProfileService
    resumes: ResumeService
    interviews: InterviewService
    recommendations: RecommendationService
    usage_export: UsageExportService

    @property
    def tokens(self) -> TokenService:
        return self.auth.tokens


def build_runtime(settings: Settings) -> Runtime:
    """先构造**唯一**的 UsageEventStore，再注入五个使用方。

    D5：usage 导出与二/7 下载留痕共用同一实例。
    D6-01：register / resume_created / interview_completed 三事件埋点也写同一实例
    ——同一个 JSON 文件若被多个 JsonKVStore 实例持有，各自的内存缓存会互相覆盖，
    导致事件丢失；因此这里显式创建一次并向下注入，服务自身不再各自 new。
    四个只读依赖注入推荐服务，避免循环引用。
    """
    events = UsageEventStore(settings.usage_events_file)
    auth = AuthService(settings, events=events)
    jobs = JobService(settings)
    skills = SkillAnalyzer(settings, job_service=jobs)
    profile = ProfileService(settings)
    resumes = ResumeService(settings, events=events)
    recommendations = RecommendationService(
        settings, auth, jobs, profile, resumes, events=events, skills=skills
    )
    usage_export = UsageExportService(settings, events)
    return Runtime(
        settings=settings,
        auth=auth,
        jobs=jobs,
        skills=skills,
        profile=profile,
        resumes=resumes,
        interviews=InterviewService(settings, events=events, resumes=resumes),
        recommendations=recommendations,
        usage_export=usage_export,
    )


def make_principal_from_token(runtime: Runtime, authorization: Any):
    """供 handler 层测试复用：与 HTTP 层相同的令牌校验路径。"""
    from app.core.security import Permission, require

    dependency = require(Permission.USER_READ_SELF, runtime.tokens)
    return dependency(authorization)
