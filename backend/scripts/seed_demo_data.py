#!/usr/bin/env python
"""演示种子数据注入（CODE-REVIEW-01 / 批次 1 #1）——现场答辩防白板。

用途：在**独立的演示数据目录**里造出「教师 + 学生 + 校友 + 企业需求 + 技能自评 +
简历 + 已完成面试」，让老师打开页面就有内容可看，不依赖真人取证数据。

设计约束（务必先读）：
- **严格走 service 层**：只调用 `build_runtime(settings)` 返回的各 service 方法，
  不手写任何 JSON、不猜测存储文件结构、不绕过业务校验；`build_runtime()` 全进程
  **只调用一次**（`UsageEventStore` / `JsonKVStore` 单实例约束）。
- **强制 --data-dir**：缺省即拒绝运行；且拒绝写入真实取证根目录 `backend/.data`。
  演示数据与你未来 D8/D9 真人取证的 `backend/.data/*.json` **物理隔离**。
- **不是 Q5 证据**：演示账号一律 `demo_` 前缀；脚本会连带写 register /
  resume_created / interview_completed 三条 usage_event（业务埋点自动行为），
  这些事件只落在演示目录，**不得导入五/3 取证、不得用 verify_q5_evidence.py
  对演示目录的结果冒充真人证据**。目录内会写 `DEMO_SEED_MARKER.json` 显式标记。
- **不改业务代码**：本脚本是新增文件，不新增 HTTP 路由、不改契约、不改 Schema。

退出码：0 成功 / 1 运行失败 / 2 参数或安全校验拒绝。

示例（PowerShell 5.1）：
  python backend/scripts/seed_demo_data.py --data-dir backend/.data/demo
  python backend/scripts/seed_demo_data.py --data-dir backend/.data/demo --check
  python backend/scripts/seed_demo_data.py --data-dir backend/.data/demo --reset
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import load_settings  # noqa: E402
from app.services.runtime import build_runtime  # noqa: E402

# 真实取证数据根目录：禁止直接写入
REAL_DATA_ROOT = (REPO_ROOT / "backend" / ".data").resolve()
MARKER_NAME = "DEMO_SEED_MARKER.json"

# 7 个数据路径（与 E2E 测试同款环境变量），全部指向演示目录
ENV_PATHS: Dict[str, str] = {
    "USERS_FILE": "users.json",
    "JOBS_FILE": "jobs.json",
    "PROFILE_FILE": "profile.json",
    "RESUMES_FILE": "resumes.json",
    "INTERVIEWS_FILE": "interviews.json",
    "USAGE_EVENTS_FILE": "usage_events.json",
    "AUDIO_TEMP_DIR": "audio_tmp",
}
JSON_FILES = tuple(
    name for key, name in ENV_PATHS.items() if name.endswith(".json")
)

DEMO_PASSWORD = "Demo2026pass"  # ≥8 位、含字母与数字；仅用于本机演示
# ≥30 字且含「结果 / 数据 / 倍」标记 → 不触发追问，6 次作答走完一面 + 二面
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
        "jd_text": "参与内部管理系统的接口开发与单元测试，要求熟悉 REST 接口设计、JSON 数据持久化、"
                   "Git 协作流程，具备排查线上问题的耐心与文档习惯。",
        "internship_period": "2027-01-15 至 2027-04-15",
    },
]

PROFILES = {
    "stu1": ["Python", "FastAPI", "提示词工程", "需求分析"],
    "stu2": ["Python", "PyTorch", "图像处理", "Linux"],
    "stu3": ["Python", "Git", "单元测试", "文档写作"],
}


def _fail(message: str, code: int = 2) -> int:
    print(f"[拒绝] {message}", file=sys.stderr)
    return code


def _resolve_data_dir(raw: str) -> Optional[Path]:
    """校验数据目录：必须显式、不得是真实取证根目录、不得是仓库或其祖先。"""
    path = Path(raw).expanduser().resolve()
    if path == REAL_DATA_ROOT:
        print(
            f"[拒绝] --data-dir 不能是真实取证根目录：{REAL_DATA_ROOT}\n"
            "       请换一个独立子目录，例如 backend/.data/demo",
            file=sys.stderr,
        )
        return None
    if path == REPO_ROOT or path in REPO_ROOT.parents:
        print(f"[拒绝] --data-dir 不能是仓库根目录或其上级：{path}", file=sys.stderr)
        return None
    return path


def _marker_payload(data_dir: Path) -> Dict[str, Any]:
    return {
        "purpose": "DEMO_ONLY_NOT_Q5_EVIDENCE",
        "warning": "本目录为演示种子数据，不是真人取证数据；不得计入五/3，不得冒充同意书/使用记录。",
        "created_at": int(time.time()),
        "data_dir": str(data_dir),
        "script": "backend/scripts/seed_demo_data.py",
    }


def _powershell_env_block(data_dir: Path) -> str:
    """给出 PowerShell 5.1 可用的启动命令（只覆盖数据路径，凭证仍由本地 .env 提供）。"""
    lines = [
        "# 1) 设置演示数据目录（PowerShell 5.1，逐行粘贴）",
    ]
    for key, name in ENV_PATHS.items():
        lines.append(f'$env:{key} = "{data_dir / name}"')
    lines += [
        "# 2) 启动服务（工作目录：项目根）",
        'python -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000',
        "# 3) 浏览器打开 http://127.0.0.1:8000/ ，用 demo_teacher / Demo2026pass 或 demo_stu_01 登录",
        "# 4) 演示结束：关闭服务后，关掉本终端即自动丢弃这些环境变量（未写入系统）",
    ]
    return "\n".join(lines)


def _check(data_dir: Path) -> int:
    """只读体检：不创建目录、不调用任何写方法。"""
    marker = data_dir / MARKER_NAME
    print(f"演示数据目录：{data_dir}")
    print(f"演示标记文件：{'存在' if marker.is_file() else '缺失（不是脚本生成的演示目录）'}")
    found = 0
    for name in JSON_FILES:
        path = data_dir / name
        if not path.is_file():
            print(f"  {name:<24} 不存在")
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"  {name:<24} 无法解析：{exc}")
            continue
        count = 0
        if isinstance(raw, dict):
            for value in raw.values():
                if isinstance(value, dict):
                    count += len(value)
        print(f"  {name:<24} {count} 条")
        found += count
    ok = marker.is_file() and found > 0
    print("结论：" + ("演示数据已就绪" if ok else "演示数据未就绪，请先运行不带 --check 的注入命令"))
    print("提醒：本目录数据仅为演示，不是五/3 真人取证证据。")
    return 0 if ok else 1


def _reset(data_dir: Path) -> Optional[int]:
    """只删除脚本自己生成的 6 个 JSON 数据文件 + 标记文件，绝不递归删除目录。"""
    marker = data_dir / MARKER_NAME
    if not marker.is_file():
        return _fail(
            f"目录里没有 {MARKER_NAME}，无法确认这是演示数据目录，拒绝 --reset。\n"
            "       请换一个新的 --data-dir（例如 backend/.data/demo2）。"
        )
    for name in JSON_FILES:
        path = data_dir / name
        if path.is_file():
            path.unlink()
    marker.unlink()
    print("已清空上一轮演示数据文件（6 个 JSON + 标记文件）。")
    return None


def _seed(data_dir: Path) -> int:
    # 1) 明确的环境：只覆盖数据路径，其余走 config 默认值（不读 .env，避免凭证耦合）
    env: Dict[str, str] = {
        "SESSION_SECRET": secrets.token_hex(32),
        "LLM_API_KEY": "demo-placeholder-not-a-real-key",
        "LLM_PROVIDER": "mock",
        "VOICE_PROVIDER": "mock",
        "PDF_ENGINE": "playwright",
        "ALLOW_PUBLIC_TEACHER_REGISTRATION": "true",
        "APP_ENV": "demo",
    }
    for key, name in ENV_PATHS.items():
        env[key] = str(data_dir / name)
    settings = load_settings(env=env)

    # 2) 单实例：全脚本只 build_runtime 一次
    rt = build_runtime(settings)

    # 3) 账号 → 登录 → 由令牌还原 Principal（与 HTTP 层同一校验路径）
    principals: Dict[str, Any] = {}
    user_ids: Dict[str, str] = {}
    for item in USERS:
        registered = rt.auth.register(
            {
                "account": item["account"],
                "password": DEMO_PASSWORD,
                "display_name": item["display_name"],
                "role": item["role"],
            }
        )
        user_id = registered["user"]["user_id"]
        user_ids[item["key"]] = user_id
        login = rt.auth.login(
            {"account": item["account"], "password": DEMO_PASSWORD}
        )
        principals[item["key"]] = rt.tokens.verify(login["access_token"])
        print(f"  账号 {item['account']:<16} role={item['role']:<8} user_id={user_id}")

    # 4) 企业需求（教师 2 条 + 校友 1 条，用于演示二/2 三类角色）
    for job in JOBS:
        created = rt.jobs.create(job, principals[job["owner"]])
        print(f"  岗位 {created['job']['job_id']}  {job['company_name']} · {job['position_name']}")

    # 5) 技能自评 + 简历 + 完整面试（每名学生一份）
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
        resume = rt.resumes.create(
            {
                "title": f"{next(u['display_name'] for u in USERS if u['key'] == key)} - AI 应用实习生",
                "summary": "人工智能专业本科生，参与过 FastAPI 后端与大模型应用课程项目，注重接口契约与测试覆盖。",
                "skills": skills,
                "projects": [
                    {
                        "title": "AI 赋能职业发展平台",
                        "description": "参与后端接口与契约设计，完成简历 A4 单页 PDF 导出与 106 项自动化测试。",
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
                {
                    "question_id": next_question["question_id"],
                    "answer_text": LONG_ANSWER,
                },
                principal,
            )
            state = result["interview"]["state"]
            next_question = result.get("next_question")
            answers += 1
        if state != "completed":
            raise RuntimeError(f"面试未到达 completed：{interview_id} state={state}")
        print(f"  {USERS[[u['key'] for u in USERS].index(key)]['account']:<16} 简历 {resume_id} 面试 {interview_id} 作答 {answers} 次 → completed")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="演示种子数据注入（严格走 service 层，强制独立数据目录）"
    )
    parser.add_argument(
        "--data-dir",
        required=True,
        help="演示数据目录，必填；不可为 backend/.data 本身，例如 backend/.data/demo",
    )
    parser.add_argument("--check", action="store_true", help="只读体检，不写任何文件")
    parser.add_argument("--reset", action="store_true", help="清空本脚本生成的演示数据后重建")
    args = parser.parse_args(argv)

    data_dir = _resolve_data_dir(args.data_dir)
    if data_dir is None:
        return 2

    if args.check:
        return _check(data_dir)

    existing = [name for name in JSON_FILES if (data_dir / name).is_file()]
    if existing and not args.reset:
        return _fail(
            "目录里已有数据文件（" + ", ".join(existing) + "）。\n"
            "       为防误覆盖，请加 --reset 重建，或换一个新的 --data-dir。"
        )
    if args.reset and existing:
        refused = _reset(data_dir)
        if refused is not None:
            return refused

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / MARKER_NAME).write_text(
        json.dumps(_marker_payload(data_dir), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("== 演示种子数据注入 ==")
    print(f"数据目录：{data_dir}")
    print("隔离声明：本目录与真实取证 backend/.data 物理隔离，演示账号不计入五/3。\n")
    try:
        _seed(data_dir)
    except Exception as exc:  # noqa: BLE001 - 脚本入口统一给出可读错误
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    # 回读核对（只读取本目录，不触碰真实数据）
    print("\n== 落盘核对 ==")
    _check(data_dir)
    print("\n== 启动方式（PowerShell 5.1）==")
    print(_powershell_env_block(data_dir))
    print("\n⚠️ 再次提醒：demo_* 是自动化演示账号，不是真人用户；本目录的 usage_events.json "
          "不构成 Q5 证据三件套，不得用于五/3 验收取证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
