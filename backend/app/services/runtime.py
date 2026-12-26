"""运行时容器（MYSQL-MIGRATION-01）：构造共享 MySQLDatabase 与全部业务服务。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.services.auth_service import AuthService, TokenService
from app.services.db import MySQLDatabase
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
    db: MySQLDatabase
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
    """先构造共享 MySQLDatabase 与 UsageEventStore，再注入各业务服务。"""
    db = MySQLDatabase(settings)
    events = UsageEventStore(db)
    auth = AuthService(settings, events=events, db=db)
    jobs = JobService(settings, db=db)
    skills = SkillAnalyzer(settings, job_service=jobs)
    profile = ProfileService(settings, db=db)
    resumes = ResumeService(settings, events=events, db=db)
    recommendations = RecommendationService(
        settings, auth, jobs, profile, resumes, events=events, skills=skills
    )
    usage_export = UsageExportService(settings, events, db=db)
    return Runtime(
        settings=settings,
        db=db,
        auth=auth,
        jobs=jobs,
        skills=skills,
        profile=profile,
        resumes=resumes,
        interviews=InterviewService(settings, events=events, resumes=resumes, db=db),
        recommendations=recommendations,
        usage_export=usage_export,
    )


def make_principal_from_token(runtime: Runtime, authorization: Any):
    """供 handler 层测试复用：与 HTTP 层相同的令牌校验路径。"""
    from app.core.security import Permission, require

    dependency = require(Permission.USER_READ_SELF, runtime.tokens)
    return dependency(authorization)
