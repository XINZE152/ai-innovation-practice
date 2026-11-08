# R-02 企业需求录入接口契约

> 任务标识：`D2-01` ｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/2（Page 1，P011）「录入企业人才需求信息，老师、在校生、已毕业校友均可录入」
>
> **范围待确认标注（T-02）**：
> 1. **校友身份认定与账号口径依赖 T-02（Q6）书面确认**。当前校友角色由 `REGISTRATION_ALLOWED_ROLES` 控制（与 R-01 注册一致，留空 = 通用注册），后端不额外做校友身份核验；Q6 确认后按 2.2.1 走变更记录。
> 2. `internship_period`（可实习时间段）是二/7「时间要求」的**临时口径**，依赖 **T-02（Q8）** 确认；Q8 未确认前仅作字符串字段保存，不参与业务逻辑与推荐计算。
> 3. `creator_role` **由登录令牌推导，不接受客户端传入**，防止角色伪造。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/jobs` |
| Content-Type | 请求 / 响应均为 `application/json; charset=utf-8` |
| 统一响应信封 | 与 `docs/api/auth.md` §0 完全一致：`{"code","message","trace_id","data"}`；成功 `code="OK"`，`data` 恒为对象 |
| 认证方式 | `Authorization: Bearer <access_token>`；**本契约两个接口均需登录** |
| 权限模型 | 权限收口在 `require(perm)` 依赖（3.3）：创建 `job:create`（可带 `JOB_CREATE_ALLOWED_ROLES` 角色范围），查询 `job:read:self`；业务层做纵深防御，不逐接口手写判断 |
| 角色枚举 | `student` / `teacher` / `alumnus`；**默认三类均可录入**（二/2 字面要求）；管理员按 Q6 暂不设 |
| 存储 | JSON 文件持久化 `backend/.data/jobs.json`（与 R-01 的 `users.json` 同目录、不同文件），不建数据库 |
| 兼容性 | v1 首发，无旧客户端；后续新增字段一律向后兼容，按 2.2.1 记录变更 |

**错误码表**（在 R-01 统一码表基础上新增）：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 201 / 200 | `OK` | 成功 | 读取 `data` |
| 401 | `E_UNAUTHORIZED` | 缺令牌 / 令牌格式错误 / 令牌无效或过期 | 清除本地令牌并跳转登录 |
| 403 | `E_FORBIDDEN` | **角色不允**：令牌角色不在 `JOB_CREATE_ALLOWED_ROLES` 允许范围（Q6 收窄后触发；默认空不触发） | 提示当前角色暂不可录入，联系项目负责人 |
| 409 | `E_JOB_ALREADY_EXISTS` | 同批次去重命中：同一录入人 + 同企业名 + 同岗位名重复提交 | 展示已有岗位，不重复提交 |
| 422 | `E_INVALID_PARAM` | 参数类型 / 长度 / 格式 / 控制字符不合法 | 展示 `message` 并定位字段 |
| 429 | `E_RATE_LIMITED` | 复用登录限流；创建接口本期无独立限流 | 退避后重试 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id`，不展示内部细节 |

错误响应示例（所有错误同构）：

```json
{
  "code": "E_JOB_ALREADY_EXISTS",
  "message": "该企业该岗位已由本人录入",
  "trace_id": "1a2b3c4d5e6f708192a3b4c5d6e7f809",
  "data": {}
}
```

---

## 1. 创建企业需求 `POST /api/v1/jobs`

**基本信息**：录入一条企业人才需求（企业名、岗位名、JD 原文、可实习时间段）；完整 URL `POST /api/v1/jobs`；**需要登录**；所需权限 `job:create`；所需角色：默认 `student` / `teacher` / `alumnus` 三类均可（可由 `JOB_CREATE_ALLOWED_ROLES` 收窄）；成功状态码 **201**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>`；方案名大小写不敏感；令牌非空 | 会话凭证；角色从此令牌推导 | `"Bearer <payload>.<sig>"` | 缺失、`"Token xxx"` |
| `company_name` | body | string | 是 | 无 | 去除首尾空白后长度 2–100；不含控制字符（允许 `\t\n\r`） | 企业名称，去重键组成部分 | `"某科技有限公司"` | `""`、`"A"`（过短） |
| `position_name` | body | string | 是 | 无 | 去除首尾空白后长度 2–100；不含控制字符 | 招聘岗位名称，去重键组成部分 | `"AI 算法实习生"` | `""`、`"岗"` |
| `jd_text` | body | string | 是 | 无 | 去除首尾空白后长度 30–20000；允许换行 | 岗位描述原文，供 R-03 技能分析使用 | 见下方示例 | `"招 AI 实习生"`（<30 字） |
| `internship_period` | body | string \| null | 否 | `null` | 长度 1–100；`null` / 缺省 / 空串表示不提供；不含控制字符 | **二/7「时间要求」临时口径，依赖 T-02（Q8）确认**；本期仅保存不参与计算 | `"2027-03-01 至 2027-06-30"` | 101 字符以上、含控制字符 |

**互斥/依赖**：`company_name`、`position_name`、`jd_text` 必须同时存在；`internship_period` 与其余字段无互斥；**不接受 `creator_role` / `creator_user_id` 等客户端字段**（若传入被忽略，不参与业务）。

### 请求体示例

```http
POST /api/v1/jobs HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8
Authorization: Bearer <payload_b64url>.<sig_b64url>

{
  "company_name": "某科技有限公司",
  "position_name": "AI 算法实习生",
  "jd_text": "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力，参与算法设计与服务部署。",
  "internship_period": "2027-03-01 至 2027-06-30"
}
```

**非法示例（触发 422）**：

```http
POST /api/v1/jobs HTTP/1.1
Content-Type: application/json
Authorization: Bearer <token>

{"company_name": "A", "position_name": "", "jd_text": "招人"}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.job` | object | 是 | 不会为 null | — | 新建的岗位记录 | 见下 |
| `data.job.job_id` | string | 是 | 不会为空 | — | 岗位 ID，`job_` + 16 位十六进制 | `"job_5a1c9e3b7d2f4086"` |
| `data.job.company_name` | string | 是 | 不会为空 | — | 归一化后的企业名称 | `"某科技有限公司"` |
| `data.job.position_name` | string | 是 | 不会为空 | — | 归一化后的岗位名称 | `"AI 算法实习生"` |
| `data.job.jd_text` | string | 是 | 不会为空 | — | JD 原文（原样返回，不截断） | 见请求示例 |
| `data.job.internship_period` | string \| null | 是 | `null` = 未提供 | — | 可实习时间段（Q8 临时口径） | `"2027-03-01 至 2027-06-30"` |
| `data.job.creator_user_id` | string | 是 | 不会为空 | — | 录入人用户 ID，来自令牌 | `"usr_3f8a1c2d4b5e6f70"` |
| `data.job.creator_role` | string(enum) | 是 | 不会为空 | `student`/`teacher`/`alumnus` | 录入人角色，**由令牌推导** | `"teacher"` |
| `data.job.created_at` | integer | 是 | 不会为 0 | — | 创建时间，Unix 秒 | `1730000000` |

> 响应中不含令牌、密码哈希、会话密钥（3.2）；日志不记录 JD 原文。

### 成功返回示例（201）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "2b3c4d5e6f708192a3b4c5d6e7f8091",
  "data": {
    "job": {
      "job_id": "job_5a1c9e3b7d2f4086",
      "company_name": "某科技有限公司",
      "position_name": "AI 算法实习生",
      "jd_text": "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力，参与算法设计与服务部署。",
      "internship_period": "2027-03-01 至 2027-06-30",
      "creator_user_id": "usr_3f8a1c2d4b5e6f70",
      "creator_role": "teacher",
      "created_at": 1730000000
    }
  }
}
```

**失败返回示例（409 同批次重复）**：

```json
{
  "code": "E_JOB_ALREADY_EXISTS",
  "message": "该企业该岗位已由本人录入",
  "trace_id": "3c4d5e6f708192a3b4c5d6e7f8091a2",
  "data": {}
}
```

**失败返回示例（403 角色不允，仅在 Q6 收窄范围后触发）**：

```json
{
  "code": "E_FORBIDDEN",
  "message": "当前角色不允许录入企业需求（范围待 Q6 确认）",
  "trace_id": "4d5e6f708192a3b4c5d6e7f8091a2b3",
  "data": {}
}
```

### 使用方法与业务规则

- **前置条件**：已通过 `/api/v1/auth/register` 注册并 `/api/v1/auth/login` 取得有效令牌；服务已通过 `load_settings()` 的 fail-closed 校验。
- **调用顺序**：注册 → 登录 → 创建岗位 →（可选）把返回的 `job_id` 传给 `POST /api/v1/skills/analyze`；查询用 `GET /api/v1/jobs/mine`。
- **幂等与防重（同批次去重）**：以「同一录入人 + 企业名 + 岗位名（大小写与首尾空白归一）」为去重键；重复提交返回 409，不产生第二条记录、不覆盖原 JD。不同录入人提交相同企业+岗位是允许的（不冲突）。
- **频率/额度限制**：本期创建接口无独立限流；登录限流见 `docs/api/auth.md` §2。
- **状态流转**：岗位创建后即为 `active`；本期无审核、下架、修改、删除状态，也无相关接口。
- **边界场景**：`internship_period=null` 合法；三类角色默认均可录入；并发重复提交由仓库锁保证只落一条；服务重启后记录从 `jobs.json` 恢复；数据文件损坏时服务**启动失败**（不静默重建覆盖）。
- **前端处理建议**：409 直接展示已有岗位；403 说明角色范围待 Q6 确认；401 清除令牌回登录页。
- **错误契约**：401 / 403 / 409 / 422 / 500，业务码与前端建议见 §0。
- **状态和权限补充**：资源归属 —— 创建者 ID 取自令牌，客户端无法指定他人；无额度扣减、无退款、无过期、无删除、无并发资金场景。

---

## 2. 查询本人录入的需求 `GET /api/v1/jobs/mine`

**基本信息**：分页前的最小实现，返回当前登录者录入的全部岗位；完整 URL `GET /api/v1/jobs/mine`；**需要登录**；所需权限 `job:read:self`；所需角色：任一已注册角色；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证；返回结果按令牌中的用户 ID 过滤 | `"Bearer <payload>.<sig>"` | 缺失、`"Bearer "`（空令牌） |

> **无请求体**：GET 请求体为空；本期不支持 query 参数（无 page / page_size / 排序参数），返回全量本人记录。非法示例：不带 `Authorization` 直接调用。

### 请求示例

```http
GET /api/v1/jobs/mine HTTP/1.1
Host: <host>
Authorization: Bearer <payload_b64url>.<sig_b64url>
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.items` | array[object] | 是 | `[]` = 本人尚无录入记录 | — | 本人录入的岗位列表，按 `created_at` 倒序 | 见下 |
| `data.items[].job_id` | string | 是 | 不会为空 | — | 岗位 ID | `"job_5a1c9e3b7d2f4086"` |
| `data.items[].company_name` | string | 是 | 不会为空 | — | 企业名称 | `"某科技有限公司"` |
| `data.items[].position_name` | string | 是 | 不会为空 | — | 岗位名称 | `"AI 算法实习生"` |
| `data.items[].jd_text` | string | 是 | 不会为空 | — | JD 原文 | 见 §1 示例 |
| `data.items[].internship_period` | string \| null | 是 | `null` = 未提供 | — | 可实习时间段（Q8 临时口径） | `"2027-03-01 至 2027-06-30"` |
| `data.items[].creator_user_id` | string | 是 | 不会为空 | — | 录入人 ID，恒等于当前令牌用户 | `"usr_3f8a1c2d4b5e6f70"` |
| `data.items[].creator_role` | string(enum) | 是 | 不会为空 | `student`/`teacher`/`alumnus` | 录入人角色 | `"teacher"` |
| `data.items[].created_at` | integer | 是 | 不会为 0 | — | 创建时间，Unix 秒 | `1730000000` |
| `data.total` | integer | 是 | `0` = 无记录 | — | `items` 长度（本期全量返回，无分页） | `1` |

### 成功返回示例（200）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "5e6f708192a3b4c5d6e7f8091a2b3c4",
  "data": {
    "items": [
      {
        "job_id": "job_5a1c9e3b7d2f4086",
        "company_name": "某科技有限公司",
        "position_name": "AI 算法实习生",
        "jd_text": "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer...",
        "internship_period": "2027-03-01 至 2027-06-30",
        "creator_user_id": "usr_3f8a1c2d4b5e6f70",
        "creator_role": "teacher",
        "created_at": 1730000000
      }
    ],
    "total": 1
  }
}
```

**无数据示例（本人未录入任何岗位）**：

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "6f708192a3b4c5d6e7f8091a2b3c4d5",
  "data": {"items": [], "total": 0}
}
```

**失败返回示例（401 未登录）**：

```json
{
  "code": "E_UNAUTHORIZED",
  "message": "缺少访问令牌",
  "trace_id": "708192a3b4c5d6e7f8091a2b3c4d5e6",
  "data": {}
}
```

### 使用方法与业务规则

- **前置条件**：有效令牌；服务通过 fail-closed 校验。
- **调用顺序**：注册 → 登录 →（创建岗位）→ 本接口；未创建也可调用，返回空列表。
- **幂等与防重**：纯读接口，重复调用结果一致（除非期间有新录入），不产生副作用。
- **频率/额度限制**：本期无独立限流。
- **状态流转**：无状态；列表按 `created_at` 倒序，新增记录自然排前。
- **边界场景**：无记录返回 `items: []` / `total: 0`；**只返回本人记录**，不接受 `user_id` 参数，杜绝越权查询他人；服务重启后从 `jobs.json` 恢复；令牌有效但用户不存在返回 401。
- **前端处理建议**：空列表展示引导录入；任一 401 清除令牌回登录页。
- **错误契约**：401（`E_UNAUTHORIZED` / `E_TOKEN_INVALID` / `E_TOKEN_EXPIRED`）、500；详见 §0 与 `docs/api/auth.md` §0。
- **状态和权限补充**：资源归属校验在业务层按 `creator_user_id` 过滤；无额度、删除、过期、并发写场景。

---

## 3. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 角色范围 | 资源归属 | 幂等 | 限流 |
| --- | --- | --- | --- | --- | --- | --- |
| `POST /jobs` | 是 | `job:create`（`require()` 收口） | 默认三类均可；`JOB_CREATE_ALLOWED_ROLES` 可收窄（Q6） | 创建者取自令牌 | 同批次去重 → 409 | 本期无 |
| `GET /jobs/mine` | 是 | `job:read:self` | 任一已注册角色 | 仅返回本人 `creator_user_id` 记录 | 是 | 本期无 |

## 4. 兼容性（2.1.1 第 8 条）

- v1 首发，无旧客户端；统一信封与 `docs/api/auth.md` 一致。
- 后续新增字段只在 `data` / `data.job` 内追加，不删除、改名或改类型现有字段。
- Q6 确认后若收窄角色范围，属于**行为变更**，须按 2.2.1 增加「变更记录」小节并通知前端。
- Q8 确认后若 `internship_period` 从字符串改为结构化时间区间，属于破坏性变更，须提供迁移方案。

## 5. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义
- [x] 有完整请求体示例（`GET /mine` 已明确标注「无请求体」）
- [x] 有返回参数表，每个字段都写了业务含义，`data.job` / `data.items[]` 嵌套结构已逐一展开
- [x] 有成功返回示例与无数据（`items: []`）示例
- [x] 每个接口都有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议（§0）+ 每接口错误契约
- [x] 至少一个非法参数示例
