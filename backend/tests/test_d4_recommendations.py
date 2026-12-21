"""二/7 推荐 / 定制简历 / 批量下载业务层测试（D4-01）。

覆盖任务要求的 7 类场景：正常推荐、空结果、无权限 403、批量下载留痕、
超 50 人 422、未授权学生被排除、未登录 401；附加：定制简历复用二/5 模板、
时间区间筛选（Q8 临时口径）、zip 内容、持久化重启、非法参数、契约标注。
"""
from __future__ import annotations

import base64
import io
import json
import secrets
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.jobs import create_job_handler
from app.api.profile import put_profile_handler
from app.api.recommendations import (
    custom_resume_handler,
    download_handler,
    query_handler,
)
from app.core.errors import ErrorCode, SUCCESS_CODE
from app.core.security import ANONYMOUS_PRINCIPAL
from app.services.runtime import build_runtime
from tests.helpers import TempDataMixin

VALID_JOB = {
    "company_name": "某科技有限公司",
    "position_name": "AI 算法实习生",
    "jd_text": (
        "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，"
        "了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力，"
        "参与算法设计与服务部署，并撰写相关技术文档。"
    ),
    "internship_period": "2027-03-01 至 2027-06-30",
}


class D4RecommendationTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    # --- 夹具 ---

    def _principal(self, role: str = "student"):
        account = "u" + secrets.token_hex(4)
        status, _ = dispatch(
            register_handler,
            {"account": account, "password": "Test2024pass",
             "display_name": f"{role}用户", "role": role},
            self.runtime.auth,
        )
        self.assertEqual(status, 201)
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        return self.runtime.tokens.verify(body["data"]["access_token"])

    def _teacher(self):
        return self._principal("teacher")

    def _download_events(self) -> int:
        """只统计下载留痕事件（D6-01 起 register 等也会写入同一 store）。"""
        return len([
            item for item in self.runtime.recommendations.events.events()
            if item.get("event_type") == "resume_batch_download"
        ])

    def _student(self, skills, authorized: bool = False, period=None):
        """注册一个 student 并写入自评（含 D4 新字段），返回其 user_id。"""
        principal = self._principal("student")
        payload = {
            "skills": skills,
            "export_authorized": authorized,
        }
        if period is not None:
            payload["available_period"] = period
        status, _ = dispatch(
            put_profile_handler, payload, principal, self.runtime.profile
        )
        self.assertEqual(status, 200)
        return principal.user_id

    def _job(self, teacher=None, **overrides) -> str:
        teacher = teacher or self._teacher()
        payload = dict(VALID_JOB, **overrides)
        status, body = dispatch(
            create_job_handler, payload, teacher, self.runtime.jobs
        )
        self.assertEqual(status, 201)
        return body["data"]["job"]["job_id"]

    # 1. 正常推荐：按匹配度降序 + 缺项清单 + 匹配明细
    def test_01_query_sorted_with_missing_skills(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        high = self._student(
            [{"skill_name": "Python", "level": 4},
             {"skill_name": "PyTorch", "level": 4},
             {"skill_name": "SQL", "level": 3}],
            authorized=True,
        )
        low = self._student([{"skill_name": "Python", "level": 1}])

        status, body = dispatch(
            query_handler, {"job_id": job_id}, teacher, self.runtime.recommendations
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], SUCCESS_CODE)
        data = body["data"]
        self.assertEqual(data["returned"], 2)
        self.assertEqual(data["total"], 2)
        self.assertGreater(len(data["required_skills"]), 0)
        self.assertLessEqual(len(data["required_skills"]), 8)
        # 高匹配学生排在前面，且分数严格更大
        self.assertEqual(data["items"][0]["user_id"], high)
        self.assertGreater(
            data["items"][0]["match_score"], data["items"][1]["match_score"]
        )
        top = data["items"][0]
        self.assertEqual(top["role"], "student")
        self.assertTrue(top["export_authorized"])
        self.assertTrue(any(m["name"] == "Python" for m in top["matched_skills"]))
        self.assertTrue(top["missing_skills"])  # 高匹配也有缺项（岗位 8 技能）
        self.assertEqual(data["algorithm"]["name"],
                         "skill_intersection_plus_level_v1")
        self.assertTrue(data["algorithm"]["q8_pending"])
        # 低匹配学生也在列表（便于展示缺项），不是被过滤掉
        self.assertEqual(data["items"][1]["user_id"], low)
        self.assertFalse(data["items"][1]["export_authorized"])
        # 不泄露账号属性
        self.assertNotIn("password_hash", top)
        self.assertNotIn("email", top)
        self.assertNotIn("account", top)

    # 2. 空结果：无任何学生账号
    def test_02_query_empty_result(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        status, body = dispatch(
            query_handler, {"job_id": job_id}, teacher, self.runtime.recommendations
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["items"], [])
        self.assertEqual(body["data"]["total"], 0)
        self.assertEqual(body["data"]["returned"], 0)
        self.assertGreater(len(body["data"]["required_skills"]), 0)

    # 3. 无权限 403：student 角色不允许推荐/下载
    def test_03_role_not_allowed_returns_403(self) -> None:
        student = self._principal("student")
        job_id = self._job()
        for handler, payload in (
            (query_handler, {"job_id": job_id}),
            (custom_resume_handler, {"job_id": job_id, "student_id": student.user_id}),
            (download_handler, {"job_id": job_id, "student_ids": [student.user_id]}),
        ):
            status, body = dispatch(
                handler, payload, student, self.runtime.recommendations
            )
            self.assertEqual(status, 403, str(payload)[:50])
            self.assertEqual(body["code"], ErrorCode.FORBIDDEN.value)

    # 4. 未登录 401（匿名 / None 均被业务层纵深防御拒绝）
    def test_04_unauthenticated_returns_401(self) -> None:
        job_id = self._job()
        for principal in (None, ANONYMOUS_PRINCIPAL):
            for handler, payload in (
                (query_handler, {"job_id": job_id}),
                (download_handler, {"job_id": job_id,
                                    "student_ids": ["usr_" + "0" * 16]}),
            ):
                status, body = dispatch(
                    handler, payload, principal, self.runtime.recommendations
                )
                self.assertEqual(status, 401)
                self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)

    # 5. 批量下载留痕：usage_event 字段齐全 + 重启可读回
    def test_05_download_writes_usage_event_and_persists(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        uid = self._student(
            [{"skill_name": "Python", "level": 3}], authorized=True
        )
        status, body = dispatch(
            download_handler,
            {"job_id": job_id, "student_ids": [uid]},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 200, body["data"].get("message", ""))
        data = body["data"]
        self.assertEqual(data["included_count"], 1)
        self.assertEqual(data["included_student_ids"], [uid])
        self.assertEqual(data["excluded_student_ids"], [])
        self.assertTrue(data["filename"].endswith(".zip"))
        self.assertGreater(data["bytes"], 0)

        event = data["usage_event"]
        self.assertEqual(event["event_type"], "resume_batch_download")
        self.assertEqual(event["actor_user_id"], teacher.user_id)
        self.assertEqual(event["actor_role"], "teacher")
        self.assertEqual(event["job_id"], job_id)
        self.assertEqual(event["student_ids"], [uid])
        self.assertEqual(event["count"], 1)
        self.assertGreater(event["created_at"], 0)

        # zip 内容：manifest.json + 推荐汇总表.csv + 定制简历 HTML（及可选 PDF）
        raw = base64.b64decode(data["content_base64"])
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            self.assertIn("manifest.json", names)
            self.assertIn("推荐汇总表.csv", names)
            self.assertIn(f"resume_{uid}.html", names)
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["count"], 1)
            self.assertEqual(manifest["included_student_ids"], [uid])
            self.assertIn("size: A4", archive.read(f"resume_{uid}.html").decode("utf-8"))
            csv_text = archive.read("推荐汇总表.csv").decode("utf-8-sig")
            self.assertIn("姓名,用户ID,匹配度", csv_text)
            self.assertIn(uid, csv_text)

        # 留痕事件持久化（模拟进程重启）
        # D6-01：register 也会写事件，因此按 event_type 过滤出下载留痕再断言
        restarted = build_runtime(self.runtime.settings)
        events = [
            item for item in restarted.recommendations.events.events()
            if item.get("event_type") == "resume_batch_download"
        ]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_id"], event["event_id"])
        self.assertEqual(events[0]["student_ids"], [uid])

    # 6. 超 50 人 422 E_TOO_MANY_STUDENTS，且不写留痕
    def test_06_over_50_students_returns_422(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        ids = [f"usr_{i:016x}" for i in range(51)]
        status, body = dispatch(
            download_handler,
            {"job_id": job_id, "student_ids": ids},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.TOO_MANY_STUDENTS.value)
        self.assertEqual(self._download_events(), 0)

    # 7. 未授权学生被排除（混合名单），未授权者不进包、不计份数
    def test_07_unauthorized_students_are_excluded(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        ok = self._student(
            [{"skill_name": "SQL", "level": 2}], authorized=True
        )
        denied = self._student(
            [{"skill_name": "Python", "level": 4}], authorized=False
        )
        ghost = "usr_" + "f" * 16  # 不存在的学生
        status, body = dispatch(
            download_handler,
            {"job_id": job_id, "student_ids": [ok, denied, ghost]},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 200)
        data = body["data"]
        self.assertEqual(data["included_count"], 1)
        self.assertEqual(data["included_student_ids"], [ok])
        self.assertIn(denied, data["excluded_student_ids"])
        self.assertIn(ghost, data["excluded_student_ids"])
        self.assertEqual(data["usage_event"]["count"], 1)
        self.assertIn(denied, data["usage_event"]["excluded_student_ids"])
        # zip 内不含未授权学生的文件
        self.assertFalse(any(denied in name for name in data["files"]))

    # 8. 全部未授权 → 422 E_NO_AUTHORIZED_STUDENT，不写留痕
    def test_08_all_unauthorized_returns_422(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        denied = self._student([{"skill_name": "Python", "level": 2}])
        status, body = dispatch(
            download_handler,
            {"job_id": job_id, "student_ids": [denied]},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.NO_AUTHORIZED_STUDENT.value)
        self.assertEqual(self._download_events(), 0)

    # 9. 定制简历：复用二/5 固定 A4 模板 + 匹配明细 + 不编造经历
    def test_09_custom_resume_reuses_a4_template(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        uid = self._student(
            [{"skill_name": "Python", "level": 3},
             {"skill_name": "PyTorch", "level": 2}],
            authorized=True,
        )
        status, body = dispatch(
            custom_resume_handler,
            {"job_id": job_id, "student_id": uid},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 200)
        data = body["data"]
        self.assertEqual(data["template"], "fixed_a4_single_page_v1")
        self.assertIn("size: A4", data["html"])
        self.assertLessEqual(data["estimated_pages"], 1.5)
        self.assertIn("AI 算法实习生", data["resume"]["title"])
        self.assertIn("某科技有限公司", data["resume"]["title"])
        self.assertEqual(data["source"]["skills_from"], "profile")
        self.assertEqual(data["source"]["projects_from"], "none")
        self.assertEqual(data["resume"]["projects"], [])  # 无简历不编造项目
        self.assertTrue(any(m["name"] == "Python" for m in data["match"]["matched_skills"]))
        self.assertTrue(data["match"]["export_authorized"])
        # 匹配岗位要求的技能排在前面
        self.assertEqual(data["resume"]["skills"][0], "Python")

    # 10. 时间区间筛选（Q8 临时口径）：重叠 true / 不重叠 false / 不可解析 null
    def test_10_period_overlap_and_filter(self) -> None:
        from app.services.recommendation_service import periods_overlap

        self.assertTrue(periods_overlap(
            "2027-03-01 至 2027-06-30", "2027-05-01 至 2027-08-31"))
        self.assertFalse(periods_overlap(
            "2027-03-01 至 2027-06-30", "2028-01-01 至 2028-06-30"))
        self.assertIsNone(periods_overlap("随时到岗", "2027-05-01 至 2027-08-31"))

        teacher = self._teacher()
        job_id = self._job(teacher)
        overlap = self._student([{"skill_name": "Python", "level": 2}],
                                authorized=True,
                                period="2027-04-01 至 2027-07-31")
        non_overlap = self._student([{"skill_name": "Python", "level": 2}],
                                    authorized=True,
                                    period="2028-01-01 至 2028-06-30")
        # 默认不淘汰
        _, all_body = dispatch(
            query_handler, {"job_id": job_id}, teacher, self.runtime.recommendations
        )
        self.assertEqual(all_body["data"]["total"], 2)
        # require_period_match=true 只保留重叠者
        _, filtered = dispatch(
            query_handler,
            {"job_id": job_id, "require_period_match": True},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(filtered["data"]["total"], 1)
        self.assertEqual(filtered["data"]["items"][0]["user_id"], overlap)
        self.assertTrue(filtered["data"]["algorithm"]["period_filter_applied"])
        self.assertNotIn(non_overlap, [i["user_id"] for i in filtered["data"]["items"]])

    # 11. 非法参数 422 与岗位不存在 404
    def test_11_invalid_params_and_job_not_found(self) -> None:
        teacher = self._teacher()
        job_id = self._job(teacher)
        bad_queries = (
            {"job_id": "bad"},
            {"job_id": job_id, "limit": 51},
            {"job_id": job_id, "limit": 0},
            {"job_id": job_id, "min_match_score": 1.5},
            {"job_id": job_id, "min_match_score": "high"},
            {"job_id": job_id, "require_period_match": "true"},
            "not-a-dict",
        )
        for payload in bad_queries:
            status, _ = dispatch(
                query_handler, payload, teacher, self.runtime.recommendations
            )
            self.assertEqual(status, 422, str(payload)[:50])
        status, body = dispatch(
            query_handler,
            {"job_id": "job_" + "0" * 16},
            teacher, self.runtime.recommendations,
        )
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], ErrorCode.JOB_NOT_FOUND.value)
        # download 空名单 / 非数组
        for payload in (
            {"job_id": job_id, "student_ids": []},
            {"job_id": job_id, "student_ids": "all"},
        ):
            status, _ = dispatch(
                download_handler, payload, teacher, self.runtime.recommendations
            )
            self.assertEqual(status, 422)

    # 12. 契约标注与自评新字段向后兼容
    def test_12_contract_marks_pending_and_profile_backward_compatible(self) -> None:
        # 旧请求体不带新字段 → 默认 false / None，不影响 D3 语义
        student = self._principal("student")
        status, body = dispatch(
            put_profile_handler,
            {"skills": [{"skill_name": "Git", "level": 2}]},
            student, self.runtime.profile,
        )
        self.assertEqual(status, 200)
        self.assertFalse(body["data"]["export_authorized"])
        self.assertIsNone(body["data"]["available_period"])
        self.assertEqual(body["data"]["total"], 1)

        contract = (
            Path(__file__).resolve().parents[2] / "docs" / "api" / "recommendations.md"
        ).read_text(encoding="utf-8")
        for marker in (
            "依赖 T-02（Q8）确认", "企业独立账号", "export_authorized",
            "E_TOO_MANY_STUDENTS", "E_NO_AUTHORIZED_STUDENT",
            "recommend:read", "recommend:download", "usage_event",
        ):
            self.assertIn(marker, contract)


if __name__ == "__main__":
    unittest.main(verbosity=2)
