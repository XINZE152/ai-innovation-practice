"""D2/D3 测试公共夹具：临时数据目录 + 动态生成的测试密钥。

所有测试都把 users/jobs/profile/resumes/interviews JSON 与临时音频目录指向
临时目录，避免污染工作区 backend/.data/；密钥用 secrets.token_hex() 动态生成，
不写入任何真实凭证（3.2）。
"""
from __future__ import annotations

import secrets
import tempfile
from pathlib import Path
from typing import Any

from app.config import Settings


class TempDataMixin:
    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)

    def settings(self, **overrides: Any) -> Settings:
        values = dict(
            session_secret=secrets.token_hex(32),
            llm_api_key=secrets.token_hex(16),
            pbkdf2_iterations=1_000,
            login_rate_limit=50,
            users_file=str(self.data_dir / "users.json"),
            jobs_file=str(self.data_dir / "jobs.json"),
            profile_file=str(self.data_dir / "profile.json"),
            resumes_file=str(self.data_dir / "resumes.json"),
            interviews_file=str(self.data_dir / "interviews.json"),
            audio_temp_dir=str(self.data_dir / "audio_tmp"),
            # D4：批量下载留痕事件文件（指向临时目录，不污染 .data/）
            usage_events_file=str(self.data_dir / "usage_events.json"),
            # 测试夹具默认放行公开教师注册，便于既有集成用例沿用；安全单测会显式覆写为 False
            allow_public_teacher_registration=True,
        )
        values.update(overrides)
        return Settings(**values)
