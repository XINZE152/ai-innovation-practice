"""二/6 模拟面试测试（D3-01）：正常、边界、异常、未登录四类 + 3.2.1 音频合规。"""
from __future__ import annotations

import secrets
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth import dispatch, login_handler, register_handler
from app.api.interviews import (
    answer_handler, create_interview_handler, get_interview_handler,
    upload_audio_handler,
)
from app.core.errors import ErrorCode
from app.services.runtime import build_runtime
from tests.helpers import TempDataMixin


class D3InterviewTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.runtime = build_runtime(self.settings())

    def _principal(self):
        account = "u" + secrets.token_hex(4)
        dispatch(
            register_handler,
            {"account": account, "password": "Test2024pass",
             "display_name": "面试测试", "role": "student"},
            self.runtime.auth,
        )
        _, body = dispatch(
            login_handler,
            {"account": account, "password": "Test2024pass"},
            self.runtime.auth,
        )
        return self.runtime.tokens.verify(body["data"]["access_token"])

    def _create(self, principal=None):
        principal = principal or self._principal()
        status, body = dispatch(
            create_interview_handler, {"resume_id": None}, principal,
            self.runtime.interviews,
        )
        self.assertEqual(status, 201)
        return principal, body["data"]["interview"]

    @staticmethod
    def _rich_answer():
        return ("我在课程项目中负责后端与模型接入，用 Python 完成接口开发，"
                "最终把检索命中率从 60% 提升到 85%，并用 200 条样本验证了结论。")

    # 正常：一面 → 追问 → 二面 → 完成
    def test_01_state_machine_round_one_to_two_to_completed(self) -> None:
        principal, interview = self._create()
        interview_id = interview["interview_id"]
        self.assertEqual(interview["state"], "round_one")
        categories = {q["category"] for q in interview["questions"]}
        self.assertEqual(categories, {"professional", "non_professional"})

        guard = 0
        while guard < 40:
            guard += 1
            _, body = dispatch(
                get_interview_handler, interview_id, principal,
                self.runtime.interviews,
            )
            current = body["data"]["interview"]
            if current["state"] == "completed":
                break
            next_question = body["data"]["next_question"]
            self.assertIsNotNone(next_question)
            status, _ = dispatch(
                answer_handler, interview_id,
                {"question_id": next_question["question_id"],
                 "answer_text": self._rich_answer()},
                principal, self.runtime.interviews,
            )
            self.assertEqual(status, 200)
        self.assertEqual(current["state"], "completed")
        self.assertEqual(current["round"], 2)
        self.assertTrue(any(q["round"] == 2 and q["depth"] == "deep"
                            for q in current["questions"]))
        status, body = dispatch(
            answer_handler, interview_id,
            {"question_id": current["questions"][0]["question_id"],
             "answer_text": self._rich_answer()},
            principal, self.runtime.interviews,
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["code"], ErrorCode.INTERVIEW_INVALID_STATE.value)

    # 边界：短答案触发追问、resume_id 格式、生产门禁
    def test_02_short_answer_followup_and_gate(self) -> None:
        principal, interview = self._create()
        first = interview["questions"][0]
        _, body = dispatch(
            answer_handler, interview["interview_id"],
            {"question_id": first["question_id"], "answer_text": "做过项目"},
            principal, self.runtime.interviews,
        )
        self.assertIsNotNone(body["data"]["followup"])
        self.assertTrue(body["data"]["followup"]["is_followup"])

        _, body = dispatch(
            get_interview_handler, interview["interview_id"], principal,
            self.runtime.interviews,
        )
        self.assertFalse(body["data"]["production_gate"]["production_enabled"])
        self.assertEqual(body["data"]["production_gate"]["provider"], "mock")

        status, _ = dispatch(
            create_interview_handler, {"resume_id": "bad-id"}, principal,
            self.runtime.interviews,
        )
        self.assertEqual(status, 422)

    # 异常：不存在的面试 / 问题 / 他人 / 重复作答
    def test_03_invalid_not_found_forbidden_duplicate(self) -> None:
        principal, interview = self._create()
        interview_id = interview["interview_id"]
        status, body = dispatch(
            get_interview_handler, "itv_0000000000000000", principal,
            self.runtime.interviews,
        )
        self.assertEqual(status, 404)
        status, body = dispatch(
            answer_handler, interview_id,
            {"question_id": "q_missing", "answer_text": self._rich_answer()},
            principal, self.runtime.interviews,
        )
        self.assertEqual(status, 422)
        status, body = dispatch(
            answer_handler, interview_id,
            {"question_id": interview["questions"][0]["question_id"],
             "answer_text": ""},
            principal, self.runtime.interviews,
        )
        self.assertEqual(status, 422)
        dispatch(
            answer_handler, interview_id,
            {"question_id": interview["questions"][0]["question_id"],
             "answer_text": self._rich_answer()},
            principal, self.runtime.interviews,
        )
        status, body = dispatch(
            answer_handler, interview_id,
            {"question_id": interview["questions"][0]["question_id"],
             "answer_text": self._rich_answer()},
            principal, self.runtime.interviews,
        )
        self.assertEqual(status, 422)
        other = self._principal()
        status, body = dispatch(
            get_interview_handler, interview_id, other,
            self.runtime.interviews,
        )
        self.assertEqual(status, 403)

    # 未登录
    def test_04_unauthenticated(self) -> None:
        status, body = dispatch(
            create_interview_handler, {"resume_id": None}, None,
            self.runtime.interviews,
        )
        self.assertEqual(status, 401)
        self.assertEqual(body["code"], ErrorCode.UNAUTHORIZED.value)

    # 音频：录音前授权、元数据白名单、临时文件删除、不进持久化
    def test_05_audio_consent_and_metadata_only(self) -> None:
        principal, interview = self._create()
        interview_id = interview["interview_id"]
        audio = b"RIFF" + b"\x00" * 256

        status, body = dispatch(
            upload_audio_handler, interview_id, "answer.webm", "audio/webm",
            audio, False, principal, self.runtime.interviews,
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], ErrorCode.AUDIO_CONSENT_REQUIRED.value)

        status, body = dispatch(
            upload_audio_handler, interview_id, "note.txt", "text/plain",
            audio, True, principal, self.runtime.interviews,
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["code"], ErrorCode.AUDIO_INVALID.value)

        status, body = dispatch(
            upload_audio_handler, interview_id, "answer.webm", "audio/webm",
            audio, True, principal, self.runtime.interviews,
        )
        self.assertEqual(status, 200)
        data = body["data"]
        self.assertTrue(data["degraded"])
        self.assertTrue(data["temp_file_purged"])
        self.assertEqual(set(data["metadata"]), {
            "provider", "model", "duration_ms", "error_code", "bytes",
            "mime_type", "created_at",
        })
        for forbidden in ("audio", "url", "transcript", "key", "secret"):
            self.assertNotIn(forbidden, data["metadata"])
        # 公开视图不含音频元数据（音频不进审计/不进业务记录）
        _, view = dispatch(
            get_interview_handler, interview_id, principal,
            self.runtime.interviews,
        )
        self.assertNotIn("audit_metadata", view["data"]["interview"])
        self.assertNotIn("transcript", view["data"]["interview"])
        self.assertEqual(view["data"]["interview"]["answers"], [])

    # 临时音频目录为空（转写后立即删除）+ cleanup_expired
    def test_06_temp_audio_dir_clean(self) -> None:
        principal, interview = self._create()
        dispatch(
            upload_audio_handler, interview["interview_id"], "a.wav",
            "audio/wav", b"RIFFDATA", True, principal,
            self.runtime.interviews,
        )
        temp_dir = self.runtime.interviews.vault.directory
        self.assertTrue(temp_dir.is_dir())
        self.assertEqual(list(temp_dir.glob("audio_*")), [])
        self.assertEqual(self.runtime.interviews.cleanup_expired_audio(), 0)

    # 持久化重启
    def test_07_persists_across_restart(self) -> None:
        principal, interview = self._create()
        restarted = build_runtime(self.runtime.settings)
        _, body = dispatch(
            get_interview_handler, interview["interview_id"], principal,
            restarted.interviews,
        )
        self.assertEqual(body["data"]["interview"]["state"], "round_one")

    # FIX-ITV-01：连续短答不得触发追问死循环（每题最多追问 1 次）
    def test_08_short_answers_never_loop_infinitely(self) -> None:
        principal, interview = self._create()
        interview_id = interview["interview_id"]
        steps = 0
        current = interview
        while steps < 20:
            steps += 1
            _, body = dispatch(
                get_interview_handler, interview_id, principal,
                self.runtime.interviews,
            )
            current = body["data"]["interview"]
            if current["state"] == "completed":
                break
            next_q = body["data"]["next_question"]
            self.assertIsNotNone(next_q)
            status, ans_body = dispatch(
                answer_handler, interview_id,
                {"question_id": next_q["question_id"], "answer_text": "不会"},
                principal, self.runtime.interviews,
            )
            self.assertEqual(status, 200)
            if next_q.get("is_followup"):
                self.assertIsNone(ans_body["data"]["followup"])
        self.assertEqual(current["state"], "completed")
        # 一面 3 主 + 3 追问 + 二面 3 主 + 3 追问 = 12 题
        self.assertLessEqual(len(current["questions"]), 12)
        self.assertIsNotNone(current["report"])

    # FEAT-ITV-02：视频模式 + 读简历生成针对性问题 + 完成后产出复盘报告
    def test_09_resume_aware_video_mode_and_report(self) -> None:
        from app.api.resumes import create_resume_handler

        principal = self._principal()
        r_status, r_body = dispatch(
            create_resume_handler,
            {
                "title": "大模型应用实习生",
                "summary": "熟悉 Python 与 RAG 检索增强生成",
                "skills": ["Python", "RAG", "FastAPI"],
                "projects": [
                    {"title": "校园RAG问答助手", "description": "完成文档切片与向量检索，准确率提升20%"}
                ],
                "education": "人工智能本科",
            },
            principal,
            self.runtime.resumes,
        )
        self.assertEqual(r_status, 201)
        resume_id = r_body["data"]["resume"]["resume_id"]

        status, body = dispatch(
            create_interview_handler,
            {"resume_id": resume_id, "mode": "video"},
            principal,
            self.runtime.interviews,
        )
        self.assertEqual(status, 201)
        interview = body["data"]["interview"]
        self.assertEqual(interview["mode"], "video")
        q_texts = " ".join(q["text"] for q in interview["questions"])
        self.assertIn("校园RAG问答助手", q_texts)

        bad_status, _ = dispatch(
            create_interview_handler,
            {"resume_id": None, "mode": "invalid"},
            principal,
            self.runtime.interviews,
        )
        self.assertEqual(bad_status, 422)

        interview_id = interview["interview_id"]
        guard = 0
        current = interview
        while guard < 20:
            guard += 1
            _, g_body = dispatch(
                get_interview_handler, interview_id, principal,
                self.runtime.interviews,
            )
            current = g_body["data"]["interview"]
            if current["state"] == "completed":
                break
            next_q = g_body["data"]["next_question"]
            dispatch(
                answer_handler, interview_id,
                {"question_id": next_q["question_id"], "answer_text": self._rich_answer()},
                principal, self.runtime.interviews,
            )
        self.assertEqual(current["state"], "completed")
        report = current["report"]
        self.assertIsInstance(report, dict)
        self.assertIn("overall_score", report)
        self.assertIn("question_reviews", report)
        self.assertGreaterEqual(len(report["question_reviews"]), 6)
        self.assertIn("需人工核对", report["disclaimer"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
