# R-01 注册登录接口契约

> 任务标识：`D1-01` ｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/1（Page 1，P010）「支持每个师生注册」
> **范围待确认标注**：「每个师生」中「每个」的范围依赖 `docs/待完成事项.md` **T-02（Q6）** 书面确认。当前实现为**通用注册**，注册角色范围由配置项 `REGISTRATION_ALLOWED_ROLES` 控制，**留空表示不限制**，不写死「仅限师生」；Q6 确认后再按 2.2.1 走变更记录。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/auth` |
| Content-Type | 请求 `application/json; charset=utf-8`；响应 `application/json; charset=utf-8` |
| **统一响应信封** | 所有响应（含错误）均为 `{"code","message","trace_id","data"}`，与 `backend/app/core/errors.py` 一致。成功 `code="OK"`，失败 `code="E_*"`。`data` 必须为对象，无数据时为 `{}` |
| 认证方式 | `Authorization: Bearer <access_token>`；仅 `GET /me` 需要 |
| 权限模型 | 权限收口在 `require(perm)` 依赖（3.3，第 241–248 行），路由层不逐接口手写判断。公开权限：`auth:register`、`auth:login`；需登录：`user:read:self` |
| 角色枚举 | `student`（学生）、`teacher`（教师）、`alumnus`（校友）。**管理员按 Q6 暂不设** |
| trace_id | 服务端生成的 32 位十六进制串；前端原样透传用于排障，日志按此关联 |
| 兼容性 | 本期为首个版本（v1），无旧客户端；后续字段新增须向后兼容并按 2.2.1 记录变更 |

**统一错误码表**（`ErrorCode` 枚举骨架，后续模块可扩展）：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 / 201 | `OK` | 成功 | 读取 `data` |
| 422 | `E_INVALID_PARAM` | 参数类型/长度/格式/枚举不合法，或缺少必填 | 展示 `message`，定位到具体字段重试 |
| 403 | `E_FORBIDDEN` | 注册角色不在 `REGISTRATION_ALLOWED_ROLES` 允许范围（Q6 未配置时不触发） | 提示当前角色暂不可注册，联系管理员 |
| 409 | `E_USER_ALREADY_EXISTS` | 账号已注册 | 引导去登录，不要重复提交 |
| 401 | `E_INVALID_CREDENTIALS` | 账号不存在或密码错误（**统一文案，不区分两者**，避免账号枚举） | 提示「账号或密码错误」 |
| 401 | `E_UNAUTHORIZED` | 缺少令牌、令牌格式错误、令牌对应用户不存在 | 清除本地令牌并跳转登录 |
| 401 | `E_TOKEN_INVALID` | 签名校验失败或载荷损坏 | 清除本地令牌并重新登录 |
| 401 | `E_TOKEN_EXPIRED` | 令牌超过 `expires_in` | 重新登录（本期不提供刷新接口） |
| 429 | `E_RATE_LIMITED` | 超出登录限流窗口 | 按 `Retry-After` 语义退避后重试 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id`，不向用户展示内部细节 |

错误响应示例（所有错误同构）：

```json
{
  "code": "E_INVALID_PARAM",
  "message": "账号格式不合法：仅允许字母、数字、. _ @ -，长度 3-64",
  "trace_id": "9f1c2b7e4a8d4c6b8a0e3f5d7c1b9a2e",
  "data": {}
}
```

---

## 1. 注册 `POST /api/v1/auth/register`

**基本信息**：创建新账号并写入本期的内存账号仓库；完整 URL `POST /api/v1/auth/register`；**不需要登录**（公开权限 `auth:register`）；所需角色/权限：无；请求/响应 Content-Type：`application/json`；成功状态码 **201**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `account` | body | string | 是 | 无 | 长度 3–64；正则 `^[A-Za-z0-9._@-]{3,64}$`；去除首尾空白；大小写不敏感（统一转小写比对） | 登录账号，可为学号/工号/邮箱；平台内唯一 | `"20240101"` | `"ab"`（过短）、`"a b"`（含空白）、`"a<b"`（含非法字符） |
| `password` | body | string | 是 | 无 | 长度 8–128；至少含 1 个字母与 1 个数字；不做明文回显、不入日志 | 登录口令；服务端以 PBKDF2-HMAC-SHA256 + 随机盐存储 | `"Stu2024pass"` | `"12345678"`（无字母）、`"abc"`（过短） |
| `display_name` | body | string | 是 | 无 | 长度 1–32；去除首尾空白；不含控制字符 | 展示姓名，用于简历与真人用户证据的脱敏映射 | `"张三"` | `""`（空）、`"a"*33`（超长） |
| `role` | body | string(enum) | 否 | `"student"` | 枚举 `student` / `teacher` / `alumnus`；其他值返回 422 | 账号角色，决定后续二/2 录入等权限；**Q6 确认后可能收窄允许范围** | `"student"` | `"admin"`（管理员暂不设）、`"robot"` |
| `email` | body | string \| null | 否 | `null` | 形如 `x@y.z`，不含空白；`null` 或缺省表示不提供 | 可选联系方式；不用于登录 | `"zs@example.edu"` | `"not-an-email"` |

**互斥/依赖**：`account` 与 `password` 必须同时存在；`email` 与 `account` 无互斥；`role` 受 `REGISTRATION_ALLOWED_ROLES` 约束（为空时不约束）。

### 请求体示例

```http
POST /api/v1/auth/register HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8

{
  "account": "20240101",
  "password": "Stu2024pass",
  "display_name": "张三",
  "role": "student",
  "email": "zs@example.edu"
}
```

**非法示例（触发 422）**：

```http
POST /api/v1/auth/register HTTP/1.1
Content-Type: application/json

{"account": "a b", "password": "12345678", "display_name": "", "role": "admin"}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.user` | object | 是 | 不会为 null | — | 新建账号的公开信息 | 见下 |
| `data.user.user_id` | string | 是 | 不会为空 | — | 平台内部用户 ID，`usr_` + 16 位十六进制 | `"usr_3f8a1c2d4b5e6f70"` |
| `data.user.account` | string | 是 | 不会为空 | — | 规范化后的登录账号（小写） | `"20240101"` |
| `data.user.display_name` | string | 是 | 不会为空 | — | 展示姓名 | `"张三"` |
| `data.user.role` | string(enum) | 是 | 不会为空 | `student`/`teacher`/`alumnus` | 账号角色 | `"student"` |
| `data.user.email` | string \| null | 是 | `null` = 未提供 | — | 可选联系方式 | `"zs@example.edu"` |
| `data.user.created_at` | integer | 是 | 不会为 0 | — | 创建时间，Unix 秒 | `1730000000` |

> **安全约定（3.2，第 224–231 行）**：响应中**不含** `password`、`password_hash`、盐值、令牌或任何密钥字段；返回模型在序列化层过滤。

### 成功返回示例（201）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "data": {
    "user": {
      "user_id": "usr_3f8a1c2d4b5e6f70",
      "account": "20240101",
      "display_name": "张三",
      "role": "student",
      "email": "zs@example.edu",
      "created_at": 1730000000
    }
  }
}
```

**失败返回示例（409 重复注册）**：

```json
{
  "code": "E_USER_ALREADY_EXISTS",
  "message": "账号已注册",
  "trace_id": "b2c3d4e5f60718293a4b5c6d7e8f90a1",
  "data": {}
}
```

### 使用方法与业务规则

- **前置条件**：无登录要求；但服务进程必须已通过 `load_settings()` 的 fail-closed 校验（`SESSION_SECRET`、`LLM_API_KEY` 为真实值）。
- **调用顺序**：注册成功后调用 `POST /login` 获取令牌，再凭令牌调用需登录接口。本期**不**在注册响应中直接下发令牌。
- **幂等与防重**：以 `account`（小写）为唯一键；重复提交返回 409，不产生第二个账号，不覆盖原密码。并发重复注册由账号仓库锁保证唯一。
- **频率/额度限制**：本期对注册不设独立限流；登录限流见 §2。后续接入短信/邮箱验证码时须补充 60 秒间隔与 24 小时上限。
- **状态流转**：账号创建后即为 `active`；本期无禁用、注销、邮箱验证状态，不提供删除接口。
- **边界场景**：`email=null` 合法；`role` 缺省为 `student`；同名不同账号允许；账号大小写不敏感（`ABC` 与 `abc` 视为同一账号）。
- **前端处理建议**：本地不保存密码；收到 409 直接引导登录；收到 403 说明当前角色不在 Q6 允许范围。
- **错误契约**：422（参数）、403（角色受限）、409（重复）、500（内部）。错误响应结构与前端建议见 §0 错误码表。
- **状态和权限补充**：资源归属 —— 注册不产生跨用户资源；无额度扣减；重复提交不扣次数；无过期/删除/并发资金场景。

---

## 2. 登录 `POST /api/v1/auth/login`

**基本信息**：校验口令并签发会话令牌；完整 URL `POST /api/v1/auth/login`；**不需要登录**（公开权限 `auth:login`）；所需角色/权限：无；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `account` | body | string | 是 | 无 | 长度 3–64；去除首尾空白；大小写不敏感 | 注册时使用的账号 | `"20240101"` | `""`（空） |
| `password` | body | string | 是 | 无 | 非空字符串；长度 1–128（登录侧不重复强度校验，避免泄露注册规则） | 登录口令 | `"Stu2024pass"` | `null`、缺失 |

### 请求体示例

```http
POST /api/v1/auth/login HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8

{"account": "20240101", "password": "Stu2024pass"}
```

**非法示例（触发 422）**：

```http
POST /api/v1/auth/login HTTP/1.1
Content-Type: application/json

{"account": "20240101"}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.access_token` | string | 是 | 不会为空 | — | HMAC-SHA256 签名的紧凑令牌，格式 `<payload_b64url>.<sig_b64url>` | `"eyJ1aWQiOi... .8Zq..."` |
| `data.token_type` | string | 是 | 不会为空 | 固定 `bearer` | 令牌类型，前端拼接 `Authorization: Bearer <token>` | `"bearer"` |
| `data.expires_in` | integer | 是 | 不会为 0 | — | 有效秒数，默认 3600，来自 `Settings.token_ttl_seconds` | `3600` |
| `data.user` | object | 是 | 不会为 null | — | 与 §1 完全相同的公开用户对象（字段逐一展开同上） | 见下 |

### 成功返回示例（200）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "c3d4e5f60718293a4b5c6d7e8f90a1b2",
  "data": {
    "access_token": "<payload_b64url>.<sig_b64url>",
    "token_type": "bearer",
    "expires_in": 3600,
    "user": {
      "user_id": "usr_3f8a1c2d4b5e6f70",
      "account": "20240101",
      "display_name": "张三",
      "role": "student",
      "email": "zs@example.edu",
      "created_at": 1730000000
    }
  }
}
```

**失败返回示例（401 口令错误，账号不存在同文案）**：

```json
{
  "code": "E_INVALID_CREDENTIALS",
  "message": "账号或密码错误",
  "trace_id": "d4e5f60718293a4b5c6d7e8f90a1b2c3",
  "data": {}
}
```

### 使用方法与业务规则

- **前置条件**：账号已注册；服务已通过 fail-closed 配置校验。
- **调用顺序**：先 `/register` 后 `/login`；拿到 `access_token` 再请求 `/me`。
- **幂等与防重**：登录为只读校验 + 签发，重复调用每次生成新令牌（`jti` 不同），旧令牌在有效期内仍可用；本期无单点登录、无令牌吊销列表。
- **频率/额度限制**：按 `account` 做内存限流，默认 **60 秒内最多 10 次**（`LOGIN_RATE_LIMIT` / `LOGIN_RATE_WINDOW_SECONDS`）；超限返回 429。账号枚举防护：账号不存在与密码错误返回**同一** 401 文案。
- **状态流转**：无账号状态机；令牌 `iat → exp` 单向过期，过期返回 `E_TOKEN_EXPIRED`。
- **边界场景**：空账号、非字符串密码 → 422；账号大小写差异视为同一账号；并发登录互不影响；服务重启后内存账号清空，此时所有登录返回 401（`E_INVALID_CREDENTIALS`）。
- **前端处理建议**：令牌仅存内存或安全存储，不写入日志、不放入 URL；收到 `E_UNAUTHORIZED`/`E_TOKEN_*` 清除本地令牌并回到登录页。
- **错误契约**：422（参数）、401（凭证错误）、429（限流）、500（内部）；详见 §0。
- **状态和权限补充**：无资源归属问题（返回自身信息）；无额度扣减；无删除/过期补偿/并发资金场景。

---

## 3. 当前用户 `GET /api/v1/auth/me`

**基本信息**：校验令牌并返回当前登录者公开信息；完整 URL `GET /api/v1/auth/me`；**需要登录**（权限 `user:read:self`，由 `require()` 依赖执行）；所需角色：任一已注册角色；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>`；大小写不敏感的方案名；令牌非空 | 会话凭证；**不得**放在 query 或 body | `"Bearer <payload>.<sig>"` | `""`（缺失）、`"Token xxx"`（方案错误） |

> **无请求体**：本接口为 GET，请求体为空。非法请求示例：不带 `Authorization` 头直接调用。

### 请求示例

```http
GET /api/v1/auth/me HTTP/1.1
Host: <host>
Authorization: Bearer <payload_b64url>.<sig_b64url>
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.user` | object | 是 | 不会为 null | — | 当前登录者公开信息，字段与 §1 相同 | 见下 |
| `data.user.user_id` | string | 是 | 不会为空 | — | 平台内部用户 ID | `"usr_3f8a1c2d4b5e6f70"` |
| `data.user.account` | string | 是 | 不会为空 | — | 登录账号 | `"20240101"` |
| `data.user.display_name` | string | 是 | 不会为空 | — | 展示姓名 | `"张三"` |
| `data.user.role` | string(enum) | 是 | 不会为空 | `student`/`teacher`/`alumnus` | 账号角色 | `"student"` |
| `data.user.email` | string \| null | 是 | `null` = 未提供 | — | 可选联系方式 | `"zs@example.edu"` |
| `data.user.created_at` | integer | 是 | 不会为 0 | — | 创建时间，Unix 秒 | `1730000000` |
| `data.role` | string(enum) | 是 | 不会为空 | 同 `user.role` | 令牌内携带的角色，便于前端做菜单渲染 | `"student"` |

> 响应中**不含**令牌、密码哈希、盐值或密钥（3.2）。

### 成功返回示例（200）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "e5f60718293a4b5c6d7e8f90a1b2c3d4",
  "data": {
    "user": {
      "user_id": "usr_3f8a1c2d4b5e6f70",
      "account": "20240101",
      "display_name": "张三",
      "role": "student",
      "email": "zs@example.edu",
      "created_at": 1730000000
    },
    "role": "student"
  }
}
```

**失败返回示例（401 未登录）**：

```json
{
  "code": "E_UNAUTHORIZED",
  "message": "缺少访问令牌",
  "trace_id": "f60718293a4b5c6d7e8f90a1b2c3d4e5",
  "data": {}
}
```

**无数据示例**：本接口不返回列表/分页，不存在空数组场景；若令牌中的用户已不在账号仓库（如服务重启），返回 401 `E_UNAUTHORIZED`，`data` 为 `{}`。

### 使用方法与业务规则

- **前置条件**：持有有效 `access_token`；服务已通过 fail-closed 配置校验。
- **调用顺序**：`/register` → `/login` → `/me`。
- **幂等与防重**：纯读接口，重复调用返回同一结果；不扣额度、不产生副作用。
- **频率/额度限制**：本期不单独限流（已由登录限流间接约束）。
- **状态流转**：令牌过期即失效；本期**无刷新令牌**，过期后须重新 `/login`。
- **边界场景**：缺头、错误方案名、空令牌 → `E_UNAUTHORIZED`；签名被篡改 → `E_TOKEN_INVALID`；过期 → `E_TOKEN_EXPIRED`；令牌有效但用户已被清空 → `E_UNAUTHORIZED`；管理员角色（Q6 未确认）不存在。
- **前端处理建议**：进入需登录页面前调用一次；任一 401 均清除本地令牌并跳转登录；不要把 `trace_id` 展示给终端用户，但上报排障时携带。
- **错误契约**：401（未登录 / 令牌无效 / 令牌过期 / 用户不存在）、500（内部）；详见 §0。
- **状态和权限补充**：资源归属 —— 只能读取令牌自身指向的用户，接口不接收 `user_id` 参数，杜绝越权查询他人；无状态流转、无删除、无并发写场景。

---

## 4. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 资源归属校验 | 幂等 | 限流 |
| --- | --- | --- | --- | --- | --- |
| `POST /register` | 否 | `auth:register`（公开） | 不产生跨用户资源 | 重复返回 409，不重复建号 | 本期无 |
| `POST /login` | 否 | `auth:login`（公开） | 仅返回自身信息 | 每次签发新令牌 | 60s / 10 次 / 账号 |
| `GET /me` | 是 | `user:read:self`（`require()` 依赖） | 只读令牌自身用户，不接受外部 `user_id` | 是 | 本期无 |

## 5. 兼容性（2.1.1 第 8 条）

- v1 首发，无旧客户端；响应信封为强约定，前端不得依赖 `data` 之外的顶层字段。
- 后续新增字段一律**向后兼容**：只在 `data` 内追加，不删除/改名/改类型现有字段。
- 若 Q6 确认后需要收窄注册角色范围，属于**行为变更**，须按 `PROJECT_RULES.md` 2.2.1 增加「变更记录」小节，写明变更前（不限制）、变更后（允许范围）与影响范围，并通知前端。
- 若引入刷新令牌、邮箱验证或持久化存储，属于破坏性变更，须提供迁移方案后再发布。

## 6. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义
- [x] 有完整请求体示例（`GET /me` 已明确标注「无请求体」）
- [x] 有返回参数表，每个字段都写了业务含义，`data.user` 嵌套结构已逐一展开
- [x] 有成功返回示例；无数据场景已给出 `{}` 说明
- [x] 每个接口都有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议（§0）+ 每接口错误契约
- [x] 每个写接口至少 1 个非法参数示例
