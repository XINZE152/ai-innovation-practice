"""R-01 注册登录业务实现（只使用标准库）。

契约：docs/api/auth.md。设计要点：
- 密码：PBKDF2-HMAC-SHA256 + 随机盐，hmac.compare_digest 恒定时间比较，绝不存明文。
- 令牌：HMAC-SHA256 签名的紧凑令牌，载荷含 uid/role/iat/exp/jti。
- 存储：JSON 文件持久化（D2 由内存字典改造，不建数据库/ORM/迁移，
  理由见 docs/决策记录.md §6.5），RLock 保护、原子替换写入。
- 校验：长度/格式/枚举/业务规则集中在本模块，Schema 层复用，避免规则分叉（2.4 第 4 条）。
- 日志：只记录事件名与脱敏账号（3.2，第 224-231 行），不打印密码、哈希、令牌或密钥。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.core.errors import ApiError, ErrorCode
from app.core.security import Principal, Role
from app.services.db import MySQLDatabase
from app.services.storage import MySQLTableStore, StorageCorruptedError
from app.services.usage_events import record_event

logger = logging.getLogger("app.auth")

ACCOUNT_RE = re.compile(r"^[A-Za-z0-9._@-]{3,64}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PASSWORD_MIN = 8
PASSWORD_MAX = 128
DISPLAY_NAME_MAX = 32


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _mask(value: str) -> str:
    """仅保留前 2 位用于日志定位，其余脱敏。"""
    return (value[:2] + "***") if value else ""


ALLOWED_GRADES = ("大一", "大二", "大三", "大四", "研究生")


@dataclass(frozen=True)
class RegisterInput:
    account: str
    password: str
    display_name: str
    role: Role
    email: Optional[str]
    grade: Optional[str] = None
    invite_code: Optional[str] = None


def validate_register_payload(raw: Any) -> RegisterInput:
    """注册入参业务校验（3.1）。失败抛 ApiError(422)，信息不暴露内部细节。"""
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)

    account = str(raw.get("account") or "").strip()
    if not ACCOUNT_RE.match(account):
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "账号格式不合法：仅允许字母、数字、. _ @ -，长度 3-64",
            422,
        )

    password = raw.get("password")
    if not isinstance(password, str) or not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        raise ApiError(ErrorCode.INVALID_PARAM, "密码长度须为 8-128", 422)
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ApiError(ErrorCode.INVALID_PARAM, "密码须同时包含字母和数字", 422)

    display_name = str(raw.get("display_name") or "").strip()
    if not (1 <= len(display_name) <= DISPLAY_NAME_MAX):
        raise ApiError(ErrorCode.INVALID_PARAM, "姓名长度须为 1-32", 422)
    if any(ord(ch) < 32 for ch in display_name):
        raise ApiError(ErrorCode.INVALID_PARAM, "姓名不得包含控制字符", 422)

    role_raw = str(raw.get("role") or Role.STUDENT.value)
    try:
        role = Role(role_raw)
    except ValueError as exc:
        raise ApiError(
            ErrorCode.INVALID_PARAM,
            "角色不合法：仅支持 student / teacher / alumnus",
            422,
        ) from exc

    email_raw = raw.get("email")
    if email_raw is None or email_raw == "":
        email = None
    elif isinstance(email_raw, str) and EMAIL_RE.match(email_raw.strip()):
        email = email_raw.strip()
    else:
        raise ApiError(ErrorCode.INVALID_PARAM, "邮箱格式不合法", 422)

    grade_raw = raw.get("grade")
    if grade_raw is None or str(grade_raw).strip() == "":
        grade = None
    else:
        grade_text = str(grade_raw).strip()
        if grade_text not in ALLOWED_GRADES:
            raise ApiError(
                ErrorCode.INVALID_PARAM,
                "年级不合法：仅支持 大一 / 大二 / 大三 / 大四 / 研究生",
                422,
            )
        grade = grade_text

    invite_raw = raw.get("invite_code")
    invite_code = str(invite_raw).strip() if invite_raw is not None and str(invite_raw).strip() else None

    return RegisterInput(
        account=account.lower(),
        password=password,
        display_name=display_name,
        role=role,
        email=email,
        grade=grade,
        invite_code=invite_code,
    )


def validate_login_payload(raw: Any) -> tuple:
    if not isinstance(raw, dict):
        raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
    account = str(raw.get("account") or "").strip().lower()
    password = raw.get("password")
    if not account or not isinstance(password, str) or not password:
        raise ApiError(ErrorCode.INVALID_PARAM, "账号与密码均不能为空", 422)
    return account, password


def hash_password(password: str, iterations: int) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return f"pbkdf2_sha256${iterations}${_b64e(salt)}${_b64e(derived)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iter_raw, salt_raw, hash_raw = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        derived = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _b64d(salt_raw), int(iter_raw)
        )
        return hmac.compare_digest(derived, _b64d(hash_raw))
    except (ValueError, TypeError):
        return False


class TokenService:
    """HMAC-SHA256 签名会话令牌。签名与 exp 校验失败均抛统一 401。"""

    def __init__(self, secret: str, ttl_seconds: int) -> None:
        self._secret = secret.encode("utf-8")
        self._ttl = ttl_seconds

    def issue(self, user_id: str, role: Role, ttl_seconds: Optional[int] = None) -> str:
        now = int(time.time())
        payload = {
            "uid": user_id,
            "role": role.value,
            "iat": now,
            "exp": now + (self._ttl if ttl_seconds is None else ttl_seconds),
            "jti": secrets.token_hex(8),
        }
        body = _b64e(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        signature = _b64e(
            hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest()
        )
        return f"{body}.{signature}"

    def verify(self, token: str) -> Principal:
        if not isinstance(token, str) or token.count(".") != 1:
            raise ApiError(ErrorCode.TOKEN_INVALID, "令牌无效", 401)
        body, signature = token.split(".", 1)
        expected = _b64e(
            hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            raise ApiError(ErrorCode.TOKEN_INVALID, "令牌无效", 401)
        try:
            payload = json.loads(_b64d(body).decode("utf-8"))
            expires_at = int(payload["exp"])
            role = Role(payload["role"])
            user_id = str(payload["uid"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            raise ApiError(ErrorCode.TOKEN_INVALID, "令牌无效", 401) from exc
        if expires_at <= int(time.time()):
            raise ApiError(ErrorCode.TOKEN_EXPIRED, "令牌已过期", 401)
        return Principal(user_id=user_id, role=role, expires_at=expires_at)


class InMemoryRateLimiter:
    """按 key 的滑动窗口限流（内存，进程内有效）。"""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self._limit = limit
        self._window = window_seconds
        self._hits: Dict[str, list] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < self._window]
            if len(hits) >= self._limit:
                self._hits[key] = hits
                raise ApiError(ErrorCode.RATE_LIMITED, "请求过于频繁，请稍后重试", 429)
            hits.append(now)
            self._hits[key] = hits


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    account: str
    display_name: str
    role: Role
    email: Optional[str]
    password_hash: str
    created_at: int
    grade: Optional[str] = None

    def public(self) -> Dict[str, Any]:
        """公开视图：绝不包含 password_hash、盐值或密钥（3.2）。"""
        return {
            "user_id": self.user_id,
            "account": self.account,
            "display_name": self.display_name,
            "role": self.role.value,
            "email": self.email,
            "grade": self.grade,
            "created_at": self.created_at,
        }


class MySQLUserStore:
    """账号仓库：MySQL `users` 表持久化（MYSQL-MIGRATION-01）。"""

    COLLECTION = "users"

    def __init__(self, db: MySQLDatabase) -> None:
        self._kv = MySQLTableStore(db, self.COLLECTION)
        self.lock = self._kv.lock
        self._by_account: Dict[str, UserRecord] = {}
        self._by_id: Dict[str, UserRecord] = {}
        for _, raw in self._kv.items().items():
            record = self._decode(raw)
            self._by_account[record.account] = record
            self._by_id[record.user_id] = record

    @staticmethod
    def _encode(record: UserRecord) -> Dict[str, Any]:
        return {
            "user_id": record.user_id,
            "account": record.account,
            "display_name": record.display_name,
            "role": record.role.value,
            "email": record.email,
            "grade": record.grade,
            "password_hash": record.password_hash,
            "created_at": record.created_at,
        }

    @staticmethod
    def _decode(raw: Dict[str, Any]) -> UserRecord:
        try:
            return UserRecord(
                user_id=str(raw["user_id"]),
                account=str(raw["account"]),
                display_name=str(raw["display_name"]),
                role=Role(raw["role"]),
                email=raw.get("email"),
                password_hash=str(raw["password_hash"]),
                created_at=int(raw["created_at"]),
                grade=raw.get("grade"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise StorageCorruptedError("账号记录不合法，拒绝启动") from exc

    def get_by_account(self, account: str) -> Optional[UserRecord]:
        with self.lock:
            return self._by_account.get(account)

    def get_by_id(self, user_id: str) -> Optional[UserRecord]:
        with self.lock:
            return self._by_id.get(user_id)

    def all(self) -> List[UserRecord]:
        """D4：返回全部账号记录（供推荐服务遍历学生，调用方只用 public 视图）。"""
        with self.lock:
            return list(self._by_id.values())

    def insert(self, record: UserRecord) -> None:
        with self.lock:
            self._by_account[record.account] = record
            self._by_id[record.user_id] = record
            self._kv.put(record.user_id, self._encode(record))

    def update_password(self, user_id: str, new_password_hash: str) -> Optional[UserRecord]:
        with self.lock:
            existing = self._by_id.get(user_id)
            if existing is None:
                return None
            updated = UserRecord(
                user_id=existing.user_id,
                account=existing.account,
                display_name=existing.display_name,
                role=existing.role,
                email=existing.email,
                password_hash=new_password_hash,
                created_at=existing.created_at,
                grade=existing.grade,
            )
            self._by_account[updated.account] = updated
            self._by_id[updated.user_id] = updated
            self._kv.put(updated.user_id, self._encode(updated))
            return updated


class AuthService:
    def __init__(
        self,
        settings: Settings,
        events: Any = None,
        db: Optional[MySQLDatabase] = None,
    ) -> None:
        self._settings = settings
        self._db = db or MySQLDatabase(settings)
        self._store = MySQLUserStore(self._db)
        # D6-01：Q5 三事件之一（register）写入共享 UsageEventStore；None 时不造事件
        self._events = events
        self._tokens = TokenService(
            settings.session_secret, settings.token_ttl_seconds
        )
        self._limiter = InMemoryRateLimiter(
            settings.login_rate_limit, settings.login_rate_window_seconds
        )

    @property
    def tokens(self) -> TokenService:
        return self._tokens

    def list_students(self) -> List[Dict[str, Any]]:
        """D4：返回全部 student 角色的公开视图（二/7 候选人来源）。

        仅暴露 UserRecord.public()，绝不含 password_hash（3.2）；服务端内部
        调用，推荐接口的权限由 require(recommend:read) 收口（3.3）。
        """
        return [
            record.public()
            for record in self._store.all()
            if record.role == Role.STUDENT
        ]

    def get_public(self, user_id: str) -> Optional[Dict[str, Any]]:
        """D4：按 ID 取单个用户公开视图（供二/7 定制简历校验学生存在）。"""
        record = self._store.get_by_id(user_id)
        return record.public() if record is not None else None

    def register(self, raw: Any) -> Dict[str, Any]:
        data = validate_register_payload(raw)
        allowed = self._settings.registration_allowed_roles
        if allowed and data.role.value not in allowed:
            raise ApiError(
                ErrorCode.FORBIDDEN,
                "当前注册范围不包含该角色（范围待 Q6 确认）",
                403,
            )
        # P0-1：收紧教师注册，防止外网任意自助注册教师账号
        if data.role == Role.TEACHER:
            expected_code = self._settings.teacher_invite_code
            if expected_code:
                provided = data.invite_code or ""
                if not hmac.compare_digest(provided, expected_code):
                    raise ApiError(
                        ErrorCode.FORBIDDEN,
                        "教师注册需要有效的邀请码",
                        403,
                    )
            elif not self._settings.allow_public_teacher_registration:
                raise ApiError(
                    ErrorCode.FORBIDDEN,
                    "当前未开放公开教师注册，请联系管理员获取教师邀请码",
                    403,
                )
        with self._store.lock:
            if self._store.get_by_account(data.account) is not None:
                raise ApiError(ErrorCode.USER_ALREADY_EXISTS, "账号已注册", 409)
            record = UserRecord(
                user_id="usr_" + secrets.token_hex(8),
                account=data.account,
                display_name=data.display_name,
                role=data.role,
                email=data.email,
                password_hash=hash_password(
                    data.password, self._settings.pbkdf2_iterations
                ),
                created_at=int(time.time()),
                grade=data.grade,
            )
            self._store.insert(record)
        logger.info(
            "auth.register account=%s role=%s", _mask(data.account), data.role.value
        )
        # D6-01：Q5 三事件之一；幂等（同一 user_id + register 只写一条），失败不阻断注册
        self.record_register_event(record.user_id)
        return {"user": record.public()}

    def record_register_event(self, user_id: str) -> None:
        """写 `register` usage_event（幂等 + 失败不阻断，见 usage_events.record_event）。"""
        record_event(
            self._events, "register", user_id, "ok", dedupe=True
        )

    def login(self, raw: Any) -> Dict[str, Any]:
        account, password = validate_login_payload(raw)
        self._limiter.check("login:" + account)
        record = self._store.get_by_account(account)
        if record is None or not verify_password(password, record.password_hash):
            logger.info("auth.login_failed account=%s", _mask(account))
            # 账号不存在与密码错误使用同一文案，避免账号枚举
            raise ApiError(ErrorCode.INVALID_CREDENTIALS, "账号或密码错误", 401)
        # P1-4：幂等补记 register 事件，确保教师批量导入的学生仅在实际登录后才计入 Q5
        self.record_register_event(record.user_id)
        token = self._tokens.issue(record.user_id, record.role)
        logger.info("auth.login_ok account=%s", _mask(account))
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": self._settings.token_ttl_seconds,
            "user": record.public(),
        }

    def me(self, principal: Principal) -> Dict[str, Any]:
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        record = self._store.get_by_id(principal.user_id)
        if record is None:
            raise ApiError(ErrorCode.UNAUTHORIZED, "用户不存在", 401)
        return {"user": record.public(), "role": principal.role.value}

    @staticmethod
    def _validate_new_password(value: Any) -> str:
        if not isinstance(value, str) or not (PASSWORD_MIN <= len(value) <= PASSWORD_MAX):
            raise ApiError(ErrorCode.INVALID_PARAM, "新密码长度须为 8-128", 422)
        if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
            raise ApiError(ErrorCode.INVALID_PARAM, "新密码须同时包含字母和数字", 422)
        return value

    def change_password(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        """P1-3：当前登录用户修改本人密码。"""
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        old_password = raw.get("old_password")
        if not isinstance(old_password, str) or not old_password:
            raise ApiError(ErrorCode.INVALID_PARAM, "当前密码不能为空", 422)
        new_password = self._validate_new_password(raw.get("new_password"))
        if old_password == new_password:
            raise ApiError(ErrorCode.INVALID_PARAM, "新密码不能与当前密码相同", 422)
        record = self._store.get_by_id(principal.user_id)
        if record is None:
            raise ApiError(ErrorCode.UNAUTHORIZED, "用户不存在", 401)
        if not verify_password(old_password, record.password_hash):
            raise ApiError(ErrorCode.INVALID_CREDENTIALS, "当前密码错误", 401)
        new_hash = hash_password(new_password, self._settings.pbkdf2_iterations)
        self._store.update_password(record.user_id, new_hash)
        logger.info("auth.change_password account=%s", _mask(record.account))
        return {"updated": True}

    def reset_student_password(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        """P1-3：教师重置学生密码（仅限 student 角色，防止越权改教师密码）。"""
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        if principal.role != Role.TEACHER:
            raise ApiError(ErrorCode.FORBIDDEN, "仅教师角色可重置学生密码", 403)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        account = str(raw.get("account") or "").strip().lower()
        if not account:
            raise ApiError(ErrorCode.INVALID_PARAM, "学生账号不能为空", 422)
        new_password = self._validate_new_password(raw.get("new_password"))
        record = self._store.get_by_account(account)
        if record is None:
            raise ApiError(ErrorCode.INVALID_PARAM, "目标学生账号不存在", 404)
        if record.role != Role.STUDENT:
            raise ApiError(ErrorCode.FORBIDDEN, "仅允许重置学生账号密码", 403)
        new_hash = hash_password(new_password, self._settings.pbkdf2_iterations)
        self._store.update_password(record.user_id, new_hash)
        logger.info(
            "auth.reset_password actor=%s target=%s",
            principal.user_id[:12], _mask(record.account),
        )
        return {"account": record.account, "display_name": record.display_name, "updated": True}

    def batch_import_students(self, raw: Any, principal: Principal) -> Dict[str, Any]:
        """P1-4：教师批量导入学生账号，不写入 Q5 register 事件（避免未登录僵尸号污染取证）。"""
        if principal is None or principal.anonymous or not principal.user_id:
            raise ApiError(ErrorCode.UNAUTHORIZED, "需要登录", 401)
        if principal.role != Role.TEACHER:
            raise ApiError(ErrorCode.FORBIDDEN, "仅教师角色可批量导入学生", 403)
        if not isinstance(raw, dict):
            raise ApiError(ErrorCode.INVALID_PARAM, "请求体必须是 JSON 对象", 422)
        students = raw.get("students")
        if not isinstance(students, list) or not (1 <= len(students) <= 200):
            raise ApiError(ErrorCode.INVALID_PARAM, "students 须为 1-200 人的数组", 422)

        created = 0
        skipped = 0
        failed = 0
        results: List[Dict[str, Any]] = []
        for item in students:
            if not isinstance(item, dict):
                failed += 1
                results.append({"account": "", "status": "fail", "reason": "条目必须为对象"})
                continue
            forced = dict(item)
            forced["role"] = Role.STUDENT.value
            try:
                data = validate_register_payload(forced)
            except ApiError as exc:
                failed += 1
                results.append({
                    "account": str(item.get("account") or "").strip().lower(),
                    "status": "fail",
                    "reason": exc.message,
                })
                continue
            with self._store.lock:
                if self._store.get_by_account(data.account) is not None:
                    skipped += 1
                    results.append({
                        "account": data.account,
                        "status": "skip",
                        "reason": "账号已注册",
                    })
                    continue
                record = UserRecord(
                    user_id="usr_" + secrets.token_hex(8),
                    account=data.account,
                    display_name=data.display_name,
                    role=Role.STUDENT,
                    email=data.email,
                    password_hash=hash_password(
                        data.password, self._settings.pbkdf2_iterations
                    ),
                    created_at=int(time.time()),
                    grade=data.grade,
                )
                self._store.insert(record)
            created += 1
            results.append({
                "account": data.account,
                "user_id": record.user_id,
                "status": "ok",
                "reason": "",
            })
        logger.info(
            "auth.batch_import actor=%s created=%d skipped=%d failed=%d",
            principal.user_id[:12], created, skipped, failed,
        )
        return {
            "created": created,
            "skipped": skipped,
            "failed": failed,
            "total": len(students),
            "results": results,
        }
