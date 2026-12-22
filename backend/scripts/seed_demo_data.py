#!/usr/bin/env python
"""演示种子数据注入（MySQL 版，MYSQL-MIGRATION-01）—— 现场答辩防白板。

用途：在独立的演示 MySQL 库（默认 `ai_career_demo`）中造出教师 + 学生 + 校友 +
企业需求 + 技能自评 + 简历 + 已完成面试，与正式取证库物理隔离。

示例（PowerShell 5.1）：
  python backend/scripts/seed_demo_data.py --database ai_career_demo
  python backend/scripts/seed_demo_data.py --database ai_career_demo --check
  python backend/scripts/seed_demo_data.py --database ai_career_demo --reset
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import Settings, read_dotenv  # noqa: E402
from app.services.db import (  # noqa: E402
    REQUIRED_TABLES,
    MySQLDatabase,
    StorageError,
    ensure_database_and_tables,
)
from app.services.runtime import build_runtime  # noqa: E402

DEMO_PASSWORD = "Demo2026pass"
LONG_ANSWER = (
    "我在课程项目里负责后端接口，用 FastAPI 实现了 19 条路径，"
    "压测结果显示平均响应 80 毫秒，比改造前快了 3 倍。"
)

USERS = [
    {"key": "teacher", "account": "demo_teacher", "display_name": "演示教师", "role": "teacher"},
    {"key": "stu1", "account": "demo_stu_01", "display_name": "演示同学·林可", "role": "student"},
    {"key": "stu2", "account": "demo_stu_02", "display_name": "演示同学·周舟", "role": "student"},
    {"key": "stu3", "account": "demo_stu_03", "display_name": "演示同学·陈默", "role": "student"},
    {"key": "alum", "account": "demo_alum_01", "display_name": "演示校友·许珩", "role": "alumnus"},
]

JOBS = [
    {
        "owner": "teacher",
        "company_name": "中国电信江西公司",
        "position_name": "AI 解决方案实习生",
        "jd_text": "负责大模型应用场景的需求梳理与方案编写，要求熟悉 Python、FastAPI 与提示词工程，"
                   "具备良好的沟通表达和文档能力，能配合完成项目交付与现场演示。",
        "internship_period": "2027-03-01 至 2027-06-30",
    },
    {
        "owner": "teacher",
        "company_name": "杭州云栖智能科技",
        "position_name": "多模态算法实习生",
        "jd_text": "参与视觉语言模型的评测与数据清洗工作，要求掌握 Python、PyTorch、图像处理基础，"
                   "有课程项目或竞赛经历者优先，需能阅读英文论文并复现实验。",
        "internship_period": "2027-07-01 至 2027-09-30",
    },
    {
        "owner": "alum",
        "company_name": "校友企业·星桥数据",
        "position_name": "后端开发实习生",
        "jd_text": "参与内部管理系统的接口开发与单元测试，要求熟悉 REST 接口设计、MySQL 数据持久化、"
                   "Git 协作流程，具备排查线上问题的耐心与文档习惯。",
        "internship_period": "2027-01-15 至 2027-04-15",
    },
]

PROFILES = {
    "stu1": ["Python", "FastAPI", "提示词工程", "需求分析"],
    "stu2": ["Python", "PyTorch", "图像处理", "Linux"],
    "stu3": ["Python", "Git", "单元测试", "文档写作"],
}


def _build_settings(database: str, invite_code: str) -> Settings:
    merged = read_dotenv()
    for key in ("MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD"):
        if key in os.environ and os.environ[key].strip():
            merged[key] = os.environ[key].strip()
    user = (merged.get("MYSQL_USER") or "").strip()
    password = (merged.get("MYSQL_PASSWORD") or "").strip()
    if not user or user.startswith("YOUR_") or not password or password.startswith("YOUR_"):
        raise StorageError("缺少有效的 MYSQL_USER / MYSQL_PASSWORD 配置")
    return Settings(
        session_secret=secrets.token_hex(32),
        llm_api_key="demo-seed-placeholder",
        mysql_host=(merged.get("MYSQL_HOST") or "127.0.0.1").strip(),
        mysql_port=int((merged.get("MYSQL_PORT") or "3306").strip()),
        mysql_user=user,
        mysql_password=password,
        mysql_database=database,
        pbkdf2_iterations=1_000,
        teacher_invite_code=invite_code,
    )


def _check(settings: Settings) -> int:
    db = MySQLDatabase(settings, verify_schema=True)
    print(f"演示库：{settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")
    total_users = 0
    with db.cursor() as cur:
        for table in REQUIRED_TABLES:
            cur.execute(f"SELECT COUNT(*) AS cnt FROM `{table}`")
            cnt = int(cur.fetchone()["cnt"])
            if table == "users":
                total_users = cnt
            print(f"  {table:<16} {cnt} 条")
    if total_users < len(USERS):
        print("结论：演示数据不完整（请执行注入或 --reset 重建）")
        return 1
    print("结论：演示数据已就绪")
    return 0


def _reset(settings: Settings) -> None:
    db = MySQLDatabase(settings, verify_schema=True)
    with db.cursor(commit=True) as cur:
        for table in REQUIRED_TABLES:
            cur.execute(f"TRUNCATE TABLE `{table}`")


def _seed(settings: Settings, invite_code: str) -> None:
    rt = build_runtime(settings)
    principals: Dict[str, Any] = {}
    for item in USERS:
        payload: Dict[str, Any] = {
            "account": item["account"],
            "password": DEMO_PASSWORD,
            "display_name": item["display_name"],
            "role": item["role"],
        }
        if item["role"] == "teacher":
            payload["invite_code"] = invite_code
        registered = rt.auth.register(payload)
        user_id = registered["user"]["user_id"]
        login = rt.auth.login({"account": item["account"], "password": DEMO_PASSWORD})
        principals[item["key"]] = rt.tokens.verify(login["access_token"])
        print(f"  账号 {item['account']:<16} role={item['role']:<8} user_id={user_id}")

    for job in JOBS:
        created = rt.jobs.create(job, principals[job["owner"]])
        print(f"  岗位 {created['job']['job_id']}  {job['company_name']} · {job['position_name']}")

    for key, skills in PROFILES.items():
        principal = principals[key]
        rt.profile.put(
            {
                "skills": [
                    {"skill_name": name, "level": 3, "source": "self_assessment"}
                    for name in skills
                ],
                "export_authorized": True,
                "available_period": "2027-03-01 至 2027-06-30",
            },
            principal,
        )
        display_name = next(u["display_name"] for u in USERS if u["key"] == key)
        resume = rt.resumes.create(
            {
                "title": f"{display_name} - AI 应用实习生",
                "summary": "人工智能专业本科生，参与过 FastAPI + MySQL 与大模型应用课程项目，注重接口契约与测试覆盖。",
                "skills": skills,
                "projects": [
                    {
                        "title": "AI 赋能职业发展平台",
                        "description": "参与后端接口与 MySQL 持久化设计，完成简历 A4 单页 PDF 导出与全量自动化测试。",
                    }
                ],
                "education": "中国计量大学 人工智能 本科 2023-2027",
            },
            principal,
        )
        resume_id = resume["resume"]["resume_id"]
        created = rt.interviews.create({"resume_id": resume_id}, principal)
        interview_id = created["interview"]["interview_id"]
        state = created["interview"]["state"]
        next_question = created.get("next_question")
        answers = 0
        while state != "completed" and next_question and answers < 20:
            result = rt.interviews.answer(
                interview_id,
                {"question_id": next_question["question_id"], "answer_text": LONG_ANSWER},
                principal,
            )
            state = result["interview"]["state"]
            next_question = result.get("next_question")
            answers += 1
        print(f"  {key:<16} 简历 {resume_id} 面试 {interview_id} 作答 {answers} 次 → {state}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="演示种子数据注入（MySQL 独立演示库）")
    parser.add_argument(
        "--database",
        default="ai_career_demo",
        help="演示 MySQL 库名（默认 ai_career_demo；禁止使用正式库 ai_career）",
    )
    parser.add_argument("--check", action="store_true", help="只读体检")
    parser.add_argument("--reset", action="store_true", help="清空演示库后重建")
    args = parser.parse_args(argv)

    if args.database.strip().lower() == "ai_career":
        print("[拒绝] 禁止向正式库 ai_career 写入演示数据，请使用 ai_career_demo。", file=sys.stderr)
        return 2

    try:
        invite_code = secrets.token_hex(12)
        settings = _build_settings(args.database.strip(), invite_code)
        ensure_database_and_tables(
            settings.mysql_host,
            settings.mysql_port,
            settings.mysql_user,
            settings.mysql_password,
            settings.mysql_database,
        )
        if args.check:
            return _check(settings)
        if args.reset:
            _reset(settings)
        _seed(settings, invite_code)
        print("\n== 落盘核对 ==")
        return _check(settings)
    except Exception as exc:  # noqa: BLE001
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
