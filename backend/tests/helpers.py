"""测试公共夹具（MYSQL-MIGRATION-01）：隔离 MySQL 测试库 + 临时音频目录 + 动态测试密钥。

每个测试用例 `setUp()` 首次调用 `self.settings()` 时清空隔离测试库（`ai_career_test`）的
6 张表；同一用例内后续再次调用 `self.settings()` 默认不清空，便于模拟进程重启后从 MySQL 读回数据。
"""
from __future__ import annotations

import secrets
import tempfile
from pathlib import Path
from typing import Any

from app.config import Settings
from tests.db_test_helper import make_test_settings

_LEGACY_FILE_KEYS = (
    "users_file",
    "jobs_file",
    "profile_file",
    "resumes_file",
    "interviews_file",
    "usage_events_file",
)


class TempDataMixin:
    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self._db_initialized_in_test = False

    def settings(self, **overrides: Any) -> Settings:
        for old_key in _LEGACY_FILE_KEYS:
            overrides.pop(old_key, None)
        explicit_reset = overrides.pop("reset", None)
        should_reset = (
            bool(explicit_reset)
            if explicit_reset is not None
            else (not self._db_initialized_in_test)
        )
        self._db_initialized_in_test = True
        values: dict[str, Any] = dict(
            session_secret=secrets.token_hex(32),
            llm_api_key=secrets.token_hex(16),
            pbkdf2_iterations=1_000,
            login_rate_limit=50,
            audio_temp_dir=str(self.data_dir / "audio_tmp"),
            allow_public_teacher_registration=True,
            log_to_file=False,
        )
        values.update(overrides)
        return make_test_settings(reset=should_reset, **values)
