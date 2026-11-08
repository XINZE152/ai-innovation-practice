# usage_event 导出接口契约

> 任务标识：`D5-01`（首版）｜**`D6-01` 更新（2026-11-08）** ｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 用途：Q5 证据三件套中「**usage_event 导出**」的后端支撑，以及二/7 下载留痕事件的核查导出。
>
> **D6-01 更新说明**：Q5 三事件（`register` / `resume_created` / `interview_completed`）已在业务节点接入，`q5_three_events_recorded` 改为「三事件类型齐全」判定。属**数据枚举扩展 + 标注更新，列结构不变**（仍为 5 列），按 2.2.1 属向后兼容，故不新增「变更记录」小节。
>
> **范围说明（如实标注，不得回避）**：
> 1. 导出角色范围依赖 **T-02（Q6）** 确认；本期默认仅 `teacher`（老师代操作），企业下载方 / 管理员待 Q6 书面确认后追加。
> 2. **Q5 三事件埋点已接入**（D6-01）：`AuthService.register` → `register`（按 user_id + event_type 幂等）、`ResumeService.create` → `resume_created`（每份简历一条）、`InterviewService` 进入 `completed` → `interview_completed`（每场一条），三处复用同一 `UsageEventStore` 实例并采用失败不阻断策略。**真人名单与知情同意书仍属 T-06（项目负责人）**，本接口不生成、不接触。
> 3. 埋点只写事件元数据，**不写**音频、转写文本、简历正文、JD 原文、学生名单、密钥（§0.1 白名单）。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/usage` |
| Content-Type | 响应 `application/json; charset=utf-8`（CSV 以 base64 字段返回，不是 `text/csv` 二进制流） |
| 统一响应信封 | 与 `docs/api/auth.md` §0 完全一致：`{"code","message","trace_id","data"}`；成功 `code="OK"` |
| 认证方式 | `Authorization: Bearer <access_token>`；**需要登录** |
| 权限模型 | 权限收口在 `require(usage:export, ..., allowed_roles)` 依赖（3.3）；业务层做匿名/越权纵深防御 |
| 角色范围 | 本期 `USAGE_EXPORT_ALLOWED_ROLES` 默认 `teacher`；留空也按 `teacher` 生效 |
| 数据源 | 复用 D4 `UsageEventStore` **同一实例**（`backend/.data/usage_events.json`，`JsonKVStore` 原子替换）。与二/7 的下载留痕是同一存储；与 Q5 取证链为不同用途、共用同一导出能力 |
| 兼容性 | v1 首发，无旧客户端；后续新增字段向后兼容，按 2.2.1 记录变更 |

**错误码表**（沿用统一码表）：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 | `OK` | 导出成功（含 0 条事件的空表头 CSV） | 解码 `data.content_base64` 保存为 `.csv` |
| 401 | `E_UNAUTHORIZED` | 缺令牌 / 令牌格式错误 / 令牌无效或过期 | 清除本地令牌并跳转登录 |
| 403 | `E_FORBIDDEN` | 角色不在 `USAGE_EXPORT_ALLOWED_ROLES` 允许范围（默认仅 `teacher`） | 提示当前角色无导出权限，联系项目负责人 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id`，不展示内部细节 |

错误响应示例（所有错误同构）：

```json
{"code": "E_FORBIDDEN", "message": "当前角色无 usage_event 导出权限（范围待 Q6 确认）", "trace_id": "1a2b3c4d5e6f708192a3b4c5d6e7f809", "data": {}}
```

### 0.1 导出列白名单（3.2 敏感信息最小化）

CSV **只含以下 5 列事件元数据**，采用严格列投影（不 dump 整条事件）：

| 列 | 类型 | 含义 | 示例 |
| --- | --- | --- | --- |
| `event_id` | string | 事件 ID（编号一致性锚点） | `"evt_1a2b3c4d5e6f7081"` |
| `event_type` | string(enum) | 事件类型；取值 `register` / `resume_created` / `interview_completed`（Q5 三事件）、`resume_batch_download`（二/7 下载留痕） | `"resume_created"` |
| `user_id` | string | 事件主体用户 ID（下载事件为触发者 `actor_user_id`） | `"usr_3f8a1c2d4b5e6f70"` |
| `timestamp` | string | 事件发生时间，ISO 8601 UTC（`created_at` Unix 秒转换） | `"2026-11-08T05:00:00Z"` |
| `result` | string | 结果摘要（下载事件为 `count=N`；其它事件为 `ok` 或自定义 `result`） | `"count=2"` |

**绝不导出**：音频原文、转写文本、简历正文、JD 原文、密钥 / 账号 / 连接串、`student_ids` 名单、`excluded_student_ids`、音频 URL。`data.note` 与 `data.q5_three_events_recorded` 用于如实标注上述边界。CSV 使用 `utf-8-sig`（带 BOM，便于 Excel 识别中文），并对以 `= + - @` 开头的单元格加 `'` 前缀防公式注入（3.1）。

---

## 1. 导出 usage_event `GET /api/v1/usage/export`

**基本信息**：把当前 `usage_events.json` 中的全部事件按时间升序导出为 CSV。完整 URL `GET /api/v1/usage/export`；**需要登录**；所需权限 `usage:export`；所需角色：默认 `teacher`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>`；方案名大小写不敏感；令牌非空 | 会话凭证；角色从此令牌推导 | `"Bearer <payload>.<sig>"` | 缺失、`"Token xxx"` |

> **无请求体**：GET 请求体为空；本期不支持 query 参数（无 `event_type` 过滤 / 无时间窗 / 无分页），导出全量事件。非法示例：不带 `Authorization` 直接调用（401）。

### 请求示例

```http
GET /api/v1/usage/export HTTP/1.1
Host: <host>
Authorization: Bearer <payload_b64url>.<sig_b64url>
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.filename` | string | 是 | 不会为空 | 建议保存的 CSV 文件名 | `"usage_events_20261108.csv"` |
| `data.content_type` | string | 是 | 不会为空 | CSV MIME | `"text/csv; charset=utf-8"` |
| `data.content_base64` | string | 是 | 不会为空 | CSV 字节（`utf-8-sig`）的 Base64 编码 | `"77u/ZXZlbnRfaWQ..."` |
| `data.csv` | string | 是 | 表头行 | CSV 明文（便于直接核对与测试） | 见下方示例 |
| `data.row_count` | integer | 是 | `0` = 暂无事件 | 导出的数据行数（不含表头） | `1` |
| `data.columns` | array[string] | 是 | 恒为 5 列 | 列白名单，顺序固定 | `["event_id","event_type","user_id","timestamp","result"]` |
| `data.event_types` | array[string] | 是 | `[]` = 无事件 | 本次导出涉及的事件类型（去重排序），可能含 `register` / `resume_created` / `interview_completed` / `resume_batch_download` | `["interview_completed","register","resume_created"]` |
| `data.q5_three_events_recorded` | boolean | 是 | `false` = 三事件类型不齐 | **如实标记** CSV 是否同时含 Q5 三事件（`register` + `resume_created` + `interview_completed`）；`false` 时本导出不构成完整三事件证据链 | `true` |
| `data.note` | string | 是 | 不会为空 | 白名单口径与埋点状态说明 | 见 §0 标注 |

> 响应不含密码、令牌、密钥、音频、转写、简历正文、JD 原文；日志只记 `actor` 脱敏前缀、`rows`、`bytes`。

### 成功返回示例（200）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "2b3c4d5e6f708192a3b4c5d6e7f8091",
  "data": {
    "filename": "usage_events_20261108.csv",
    "content_type": "text/csv; charset=utf-8",
    "content_base64": "77u/ZXZlbnRfaWQsZXZlbnRfdHlwZSx1c2VyX2lkLHRpbWVzdGFtcCxyZXN1bHQNCg...",
    "csv": "event_id,event_type,user_id,timestamp,result\r\nevt_1a2b3c4d5e6f7081,register,usr_3f8a1c2d4b5e6f70,2026-11-08T05:00:00Z,ok\r\nevt_2b3c4d5e6f708192,resume_created,usr_3f8a1c2d4b5e6f70,2026-11-08T05:03:00Z,ok\r\nevt_3c4d5e6f708192a3,interview_completed,usr_3f8a1c2d4b5e6f70,2026-11-08T05:12:00Z,ok\r\n",
    "row_count": 3,
    "columns": ["event_id", "event_type", "user_id", "timestamp", "result"],
    "event_types": ["interview_completed", "register", "resume_created"],
    "q5_three_events_recorded": true,
    "note": "导出内容仅含事件元数据白名单（event_id/event_type/user_id/timestamp/result）；不含音频、转写、简历正文或密钥。Q5 三事件（register/resume_created/interview_completed）埋点已接入，按实际事件判断是否齐全；真人名单与知情同意书仍属 T-06（项目负责人）。"
  }
}
```

**无数据示例（200，仅表头）**：

```json
{
  "code": "OK", "message": "success", "trace_id": "3c4d5e6f708192a3b4c5d6e7f8091a2",
  "data": {
    "filename": "usage_events_20261108.csv",
    "content_type": "text/csv; charset=utf-8",
    "content_base64": "77u/ZXZlbnRfaWQsZXZlbnRfdHlwZSx1c2VyX2lkLHRpbWVzdGFtcCxyZXN1bHQNCg==",
    "csv": "event_id,event_type,user_id,timestamp,result\r\n",
    "row_count": 0,
    "columns": ["event_id", "event_type", "user_id", "timestamp", "result"],
    "event_types": [],
    "q5_three_events_recorded": false,
    "note": "导出内容仅含事件元数据白名单（event_id/event_type/user_id/timestamp/result）；不含音频、转写、简历正文或密钥。Q5 三事件（register/resume_created/interview_completed）埋点已接入，按实际事件判断是否齐全；真人名单与知情同意书仍属 T-06（项目负责人）。"
  }
}
```

**失败返回示例（403 角色不允）**：

```json
{"code": "E_FORBIDDEN", "message": "当前角色无 usage_event 导出权限（范围待 Q6 确认）", "trace_id": "4d5e6f708192a3b4c5d6e7f8091a2b3", "data": {}}
```

**失败返回示例（401 未登录）**：

```json
{"code": "E_UNAUTHORIZED", "message": "缺少访问令牌", "trace_id": "5e6f708192a3b4c5d6e7f8091a2b3c4", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：已注册并登录、令牌角色在 `USAGE_EXPORT_ALLOWED_ROLES`（默认 `teacher`）；服务通过 `load_settings()` fail-closed 校验；`usage_events_file` 指向的数据文件可正常读取（损坏时服务启动失败）。
- **调用顺序**：（学生 / 老师完成业务动作产生 usage_event）→ 老师调用本接口导出 → 与知情同意书、脱敏使用记录按 `event_id` / 用户 ID 核对编号一致性（Q5 三件套）。**三事件埋点已于 D6-01 接入**，导出后应按用户核对 `register` / `resume_created` / `interview_completed` 是否齐全。
- **埋点写入与幂等**：`register` 按 user_id + event_type 幂等（同一用户只写一条）；`resume_created` 每创建一份简历一条；`interview_completed` 每完成一场面试一条。埋点失败只记录 `usage_event_write_failed` 日志，**不阻断注册 / 简历 / 面试的业务响应**（`docs/决策记录.md` §12）。
- **幂等与防重**：纯读接口，不写数据、不产生事件；重复调用在同一数据快照下返回一致 CSV（`filename` 按 UTC 日期，跨日会变）。
- **频率/额度限制**：本期无独立限流；导出行数无上限（1 周数据规模下可忽略）。
- **状态流转**：无状态；事件按 `created_at` 升序输出。
- **边界场景**：无事件 → 仅表头 CSV、`row_count=0`（200 而非 404）；事件含未知字段 → 只投影 5 列白名单，不泄露；单元格以 `= + - @` 开头 → 前置 `'` 防 CSV 公式注入；服务重启后事件从 `usage_events.json` 恢复；数据文件损坏 → 启动失败（fail-closed）。
- **越权防护**：不接受客户端传入 `actor_user_id` / `event_type` / 任意过滤条件；角色校验在 `require()` 依赖与业务层各做一次。
- **前端处理建议**：403 说明角色范围待 Q6 确认；`q5_three_events_recorded=false` 时**不得**把该 CSV 当作 Q5 完整证据提交；解码失败时上报 `trace_id`。
- **错误契约**：401 / 403 / 500，业务码与前端建议见 §0。

---

## 2. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 角色范围 | 资源归属 | 幂等 | 限流 | 写 usage_event |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `GET /usage/export` | 是 | `usage:export` | `teacher`（可配置，Q6 待确认） | 只读全量事件元数据，不接受客户端指定操作者 | 是 | 本期无 | 否 |

## 3. 兼容性（2.1.1 第 8 条）

- v1 首发，无旧客户端；统一信封与 `docs/api/auth.md` 一致。
- Q6 确认后若新增导出角色，属**权限行为变更**，须按 2.2.1 增加「变更记录」小节并通知前端。
- Q5 三事件埋点已于 D6-01 接入，`event_types` 取值扩展属于**向后兼容的数据新增**（列结构不变）；`q5_three_events_recorded` 由 `false` 变 `true`，消费方按布尔值判断即可。
- 若未来需要按时间窗 / 事件类型过滤，以新增可选 query 参数方式扩展，不删除、改名现有字段。

## 4. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义（含「无请求体」明确标注）
- [x] 有完整请求示例（URL + Headers）
- [x] 有返回参数表，每个字段都写了业务含义，`data` 各层已展开
- [x] 有成功返回示例与无数据（仅表头 CSV）示例
- [x] 有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议（§0）+ 错误契约
- [x] 至少一个非法参数示例（不带 Authorization 的 401、角色不允的 403）
- [x] 有状态与权限汇总（§2）与兼容性说明（§3）
