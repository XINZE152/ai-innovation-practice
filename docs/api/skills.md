# R-03 AI 技能分析接口契约

> 任务标识：`D2-01` ｜ `PRELAUNCH-01`（真实 Provider 接入，仅枚举取值扩展，见 §5 变更记录）｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/3（Page 1，P012）「用 AI 分析企业的需求，根据企业信息、招聘岗位描述，分析出需要掌握的技能」
>
> **范围待确认标注**：**AI 输出质量阈值依赖 T-02（Q8）书面确认**。当前实现只保证「返回 ≥3 条技能标签」的**数量要求**，**不保证准确率 / 召回率 / 技能词表权威性**；置信度为关键词命中规则的相对分值，不是模型概率。Q8 确认后须补充可测质量阈值并按 2.2.1 走变更记录。
>
> **Provider 口径**：默认仍为 `MockProvider`（关键词匹配兜底，`LLM_PROVIDER=mock`）。`PRELAUNCH-01` 起 `RealProvider` 已具备用 `httpx` 调 OpenAI 兼容 `/chat/completions` 的能力；**是否启用取决于 `.env` 是否由项目负责人填入真实 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` 并置 `LLM_PROVIDER=real`**，凭证绝不写进代码。真实 Provider 超时 / 401 / 返回不可解析时自动切 Mock 并返回 200 `degraded=true`。字段结构、URL、Method、权限、错误码、OpenAPI 路径数（19 条）均不变，仅枚举取值扩展，详见 §5。切换方式见 `docs/决策记录.md` §7。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/skills` |
| Content-Type | 请求 / 响应均为 `application/json; charset=utf-8` |
| 统一响应信封 | 与 `docs/api/auth.md` §0 完全一致：`{"code","message","trace_id","data"}` |
| 认证方式 | `Authorization: Bearer <access_token>`；**需要登录** |
| 权限模型 | 权限收口在 `require(perm)` 依赖（3.3）：`skill:analyze`；业务层做纵深防御 |
| 角色枚举 | `student` / `teacher` / `alumnus` 任一已注册角色；管理员按 Q6 暂不设 |
| 幂等性 | 纯分析接口，相同入参返回相同标签集合与置信度；`analyzed_at` 每次不同 |

**`degraded` 与 `degraded_reason` 语义**（重要）：

| 值 | 含义 |
| --- | --- |
| `degraded=false` | 结果由真实大模型 Provider 产出 |
| `degraded=true` + `default_mock_mode` | 配置为 Mock 模式（本期默认），结果来自离线关键词匹配 |
| `degraded=true` + `real_provider_unavailable` | 配置为真实 Provider 但凭证 / 客户端不可用，**自动切 Mock 兜底成功** |

> **降级成功一律返回 200 并置 `degraded=true`，不返回 500、不中断请求**。`503 E_LLM_UNAVAILABLE` 仅在「真实 Provider 与 Mock 兜底均不可用」这一极端情形返回（见 §0 错误码表）。

**错误码表**（在 R-01 统一码表基础上新增）：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 | `OK` | 分析完成（含降级成功） | 读取 `data.skills`；若 `degraded=true` 展示「结果待人工复核」提示 |
| 401 | `E_UNAUTHORIZED` | 缺令牌 / 令牌格式错误 / 令牌无效或过期 | 清除本地令牌并跳转登录 |
| 404 | `E_JOB_NOT_FOUND` | `job_id` 传入但 R-02 岗位库中不存在 | 检查 `job_id` 或先创建岗位 |
| 422 | `E_JD_TOO_SHORT` | `jd_text` 少于 30 字 | 补充岗位描述后重试 |
| 422 | `E_INVALID_PARAM` | 请求体非对象、`job_id` 格式不合法、JD 超过 20000 字 | 展示 `message` 并定位字段 |
| 503 | `E_LLM_UNAVAILABLE` | 真实 Provider 不可用**且** Mock 兜底也失败 | 上报 `trace_id`，稍后重试；不得向用户展示内部细节 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id` |

错误响应示例：

```json
{
  "code": "E_JD_TOO_SHORT",
  "message": "JD 原文不得少于 30 字",
  "trace_id": "8a1b2c3d4e5f60718293a4b5c6d7e8f9",
  "data": {}
}
```

---

## 1. 提交 JD 文本分析技能 `POST /api/v1/skills/analyze`

**基本信息**：对岗位描述原文做技能抽取，返回技能标签、置信度与待确认队列标记；完整 URL `POST /api/v1/skills/analyze`；**需要登录**；所需权限 `skill:analyze`；所需角色：任一已注册角色；成功状态码 **200**（含降级成功）。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <payload>.<sig>"` | 缺失、`"Token xxx"` |
| `jd_text` | body | string | 是 | 无 | 去除首尾空白后长度 **30–20000**；允许换行 | 待分析的岗位描述原文（可来自 R-02 的 `job.jd_text`） | 见下方示例 | `"招 Python 实习生"`（<30 字）、`null` |
| `job_id` | body | string \| null | 否 | `null` | 形如 `job_[0-9a-f]{16}`；`null` / 缺省表示不关联 | 可选：关联 R-02 已创建岗位；传入时校验存在性 | `"job_5a1c9e3b7d2f4086"` | `"123"`、`"job_ZZZ"` |

**互斥/依赖**：`jd_text` 必填；`job_id` 若提供，必须是当前 `jobs.json` 中存在的 ID（否则 404）；不接受客户端传入 `provider`、`degraded` 等字段（若传入被忽略）。

### 请求体示例

```http
POST /api/v1/skills/analyze HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8
Authorization: Bearer <payload_b64url>.<sig_b64url>

{
  "jd_text": "负责大模型应用开发，要求熟悉 Python、PyTorch 与 Transformer，了解 RAG 检索增强生成，具备 SQL 数据处理与团队协作能力，参与算法设计与服务部署。",
  "job_id": null
}
```

**非法示例一（触发 422 `E_JD_TOO_SHORT`）**：

```http
POST /api/v1/skills/analyze HTTP/1.1
Content-Type: application/json
Authorization: Bearer <token>

{"jd_text": "招 AI 实习生"}
```

**非法示例二（触发 422 `E_INVALID_PARAM`）**：

```json
{"jd_text": "负责大模型应用开发，熟悉 Python、PyTorch、Transformer 与 RAG 检索增强生成，参与服务部署。", "job_id": "not-a-job-id"}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.skills` | array[object] | 是 | 不会为空数组（恒 ≥3 条） | — | 技能标签列表，最多 8 条 | 见下 |
| `data.skills[].name` | string | 是 | 不会为空 | — | 技能名称 | `"Python"` |
| `data.skills[].confidence` | number | 是 | 不会为空 | 0.5–0.95 | **关键词命中规则的相对分值，不是模型概率**；0.5 为通用兜底项 | `0.7` |
| `data.skills[].source` | string(enum) | 是 | 不会为空 | `keyword` / `generic` / `llm` | 标签来源：`keyword`=JD 关键词命中，`generic`=通用能力补齐，`llm`=真实 Provider | `"keyword"` |
| `data.count` | integer | 是 | 不会为 0 | — | `skills` 长度，恒 ≥3 | `6` |
| `data.provider` | string(enum) | 是 | 不会为空 | `mock` / `real` | 实际产出结果的 Provider | `"mock"` |
| `data.degraded` | boolean | 是 | — | — | 是否使用兜底（非真实大模型）结果 | `true` |
| `data.degraded_reason` | string \| null | 是 | `null` = 未降级 | `default_mock_mode` / `real_provider_unavailable` / `mock_keyword_match` | 降级原因，见 §0 语义表 | `"default_mock_mode"` |
| `data.pending_review` | boolean | 是 | — | — | 是否进入待确认队列（`degraded=true` 或存在 `confidence < 0.6` 时为真） | `true` |
| `data.job_id` | string \| null | 是 | `null` = 未关联岗位 | — | 请求中传入的岗位 ID，原样回显 | `null` |
| `data.analyzed_at` | integer | 是 | 不会为 0 | — | 分析时间，Unix 秒 | `1730000000` |

> 响应中不含 JD 原文、令牌、密钥；日志只记录 provider / degraded / 标签数量，不记录 JD 内容（3.2）。

### 成功返回示例（200，本期默认 Mock 模式）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "9b2c3d4e5f60718293a4b5c6d7e8f90a",
  "data": {
    "skills": [
      {"name": "Python", "confidence": 0.7, "source": "keyword"},
      {"name": "PyTorch", "confidence": 0.7, "source": "keyword"},
      {"name": "Transformer", "confidence": 0.7, "source": "keyword"},
      {"name": "检索增强生成", "confidence": 0.7, "source": "keyword"},
      {"name": "SQL", "confidence": 0.7, "source": "keyword"},
      {"name": "团队协作", "confidence": 0.7, "source": "keyword"}
    ],
    "count": 6,
    "provider": "mock",
    "degraded": true,
    "degraded_reason": "default_mock_mode",
    "pending_review": true,
    "job_id": null,
    "analyzed_at": 1730000000
  }
}
```

**降级成功示例（200，配置 real 但真实 Provider 不可用）**：

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "ac3d4e5f60718293a4b5c6d7e8f90a1b",
  "data": {
    "skills": [
      {"name": "机器学习", "confidence": 0.7, "source": "keyword"},
      {"name": "问题分析", "confidence": 0.5, "source": "generic"},
      {"name": "持续学习", "confidence": 0.5, "source": "generic"}
    ],
    "count": 3,
    "provider": "mock",
    "degraded": true,
    "degraded_reason": "real_provider_unavailable",
    "pending_review": true,
    "job_id": null,
    "analyzed_at": 1730000001
  }
}
```

**失败返回示例（422 JD 过短）**：

```json
{
  "code": "E_JD_TOO_SHORT",
  "message": "JD 原文不得少于 30 字",
  "trace_id": "bd4e5f60718293a4b5c6d7e8f90a1b2c",
  "data": {}
}
```

**失败返回示例（503 极端情形，两个 Provider 均不可用）**：

```json
{
  "code": "E_LLM_UNAVAILABLE",
  "message": "技能分析服务暂时不可用",
  "trace_id": "ce5f60718293a4b5c6d7e8f90a1b2c3d",
  "data": {}
}
```

**失败返回示例（401 未登录）**：

```json
{
  "code": "E_UNAUTHORIZED",
  "message": "缺少访问令牌",
  "trace_id": "df60718293a4b5c6d7e8f90a1b2c3d4e",
  "data": {}
}
```

### 使用方法与业务规则

- **前置条件**：已注册登录取得有效令牌；服务通过 `load_settings()` fail-closed 校验；默认 `LLM_PROVIDER=mock`，**无需真实 LLM 凭证即可分析**。切 `real` 时还需 `.env` 三项真值齐备，缺 `LLM_BASE_URL` / `LLM_MODEL` 会按「真实 Provider 不可用」降级，不会报 500。
- **调用顺序**：注册 → 登录 →（可选：`POST /api/v1/jobs` 取得 `job_id`）→ 本接口。`job_id` 为可选关联字段，不传也可分析。
- **幂等与防重**：无副作用、不落库、不扣额度；相同 `jd_text` 返回相同标签与置信度；重复调用仅 `analyzed_at` 与 `trace_id` 变化。
- **频率/额度限制**：本期无独立限流；真实 Provider 单次 HTTP 超时 `20s`（`LLM_TIMEOUT_SECONDS`），超时即降级；调用配额与账单由提供方账户控制，前端对应 30s 超时（见 `frontend/static/js/api.js`）。
- **状态流转**：`pending_review=true` 表示结果进入人工待确认队列；本期不提供确认 / 驳回接口，队列仅作为返回标记。
- **边界场景**：JD 恰好 30 字合法；JD 中无关键词时由通用能力补齐，仍保证 ≥3 条；`job_id` 合法但岗位不存在 → 404；`job_id=null` 合法；真实 Provider 不可用 → 自动切 Mock 并返回 200 `degraded=true`；两个 Provider 均不可用 → 503。
- **前端处理建议**：`degraded=true` 时明确展示「结果来自关键词匹配，需人工复核」；`pending_review=true` 时提供复核入口；422 定位到 JD 输入框；任一 401 清除令牌回登录页。
- **错误契约**：401 / 404 / 422 / 503 / 500，业务码与前端建议见 §0。
- **状态和权限补充**：资源归属 —— `job_id` 只做存在性校验，本期不校验该岗位是否属于当前用户（R-02 已限定 `mine` 查询范围）；无额度扣减、无删除、无过期、无并发写场景。

---

## 2. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 角色 | 资源归属 | 幂等 | 限流 |
| --- | --- | --- | --- | --- | --- | --- |
| `POST /skills/analyze` | 是 | `skill:analyze`（`require()` 收口） | 任一已注册角色 | `job_id` 仅存在性校验 | 是（结果稳定） | 本期无 |

## 3. 兼容性（2.1.1 第 8 条）

- v1 首发；统一信封与 `docs/api/auth.md` 一致。
- `degraded` / `degraded_reason` / `pending_review` 为强约定字段，前端不得因 `degraded=true` 视为失败。
- Q8 确认后若补充准确率阈值或更换技能词表，属于**行为变更**，须按 2.2.1 增加「变更记录」小节并通知前端。
- 真实 Provider 启用后 `source` 枚举新增 `llm` 为向后兼容追加，不影响旧客户端解析。

## 4. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义
- [x] 有完整请求体示例 + 两个非法示例
- [x] 有返回参数表，`data.skills[]` 嵌套结构已逐一展开
- [x] 有成功返回示例（含降级成功与无数据不适用说明：本接口恒 ≥3 条）
- [x] 有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议
- [x] 至少一个非法参数示例

---

## 5. 变更记录（2.2.1）

> **任务标识**：`PRELAUNCH-01` ｜ 2026-11-11 ｜ 上线前优化：接入真实大模型
>
> **性质**：**非破坏性、向后兼容**。字段名、类型、嵌套结构、URL、Method、权限、状态码、错误码、幂等行为**全部不变**；`create_app().openapi()` 仍为 **19 条路径**。本次只是让文档已声明的枚举取值**真正可能出现**（§1 返回参数表第 108 / 110 行原本就列了 `llm` 与 `real`）。

| 项 | 变更前（实际返回值） | 变更后（实际返回值） | 触发条件 | 兼容性 / 前端处理 |
| --- | --- | --- | --- | --- |
| `data.provider` | 恒为 `mock` | 可能为 `real` | `LLM_PROVIDER=real` + 真实凭证 + HTTP 调用成功 | 字符串枚举扩展；旧客户端按字符串读取不受影响。前端应把该值展示出来（`skills.html` 已展示） |
| `data.skills[].source` | 恒为 `keyword` / `generic` | 可能为 `llm` | 同上 | 同上；`llm` = 由真实模型抽取的技能名 |
| `data.degraded` | 恒为 `true` | 可能为 `false` | 同上 | `degraded=false` 表示结果由真实模型产出；**不得**再把「结果待人工复核」写死 |
| `data.degraded_reason` | 恒为字符串 | 可能为 `null` | 同上 | `null` = 未降级（§0 语义表已声明）；前端判空后再展示 |
| `data.pending_review` | 恒为 `true` | 可能为 `false` | 真实 Provider 成功且全部标签置信度 ≥0.6 | 按布尔值处理，不写死 |
| `data.skills[].confidence` | 规则相对分值 0.5–0.95 | 真实 Provider 下固定 `0.9` | 同上 | **仍不是模型概率**；Q8 判据未确认前不得解释为准确率 |

**降级契约（不变，且已实测）**：真实 Provider 超时 / 401 / 非 2xx / 响应不可解析 / 未配 `BASE_URL`/`MODEL` → `RealProvider.analyze()` 抛 `ProviderUnavailable` → `SkillAnalyzer._run_provider()` 切 Mock，返回 **200**、`provider=mock`、`degraded=true`、`degraded_reason=real_provider_unavailable`、`count≥3`，**不返回 500**。`503 E_LLM_UNAVAILABLE` 仍只在两个 Provider 都不可用时出现。

**影响范围**：仅 `POST /api/v1/skills/analyze` 响应中上述枚举 / 空值语义；`docs/api/skills.md` §0、§1、§3 同步；`backend/app/services/llm_provider.py` 实现；`frontend/static/skills.html` 前端展示。**无新增接口、无请求参数变化、无数据文件结构变化、无迁移**。

**前端处理建议**：`degraded=true` 时展示「关键词兜底，需人工复核」；`degraded=false` 且 `provider=real` 时可展示「真实模型产出」，但**不得宣称准确率或 AI 评分**；`source=llm` 的标签仅作字符串展示，不拼 `innerHTML`（3.2）。

**旧客户端迁移**：无需迁移。按 2.2.1 反向条款，本项属「列结构不变、仅枚举取值扩展」，本小节按用户要求保留完整记录以便答辩核查。
