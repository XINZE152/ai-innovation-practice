# 二/6 模拟面试接口契约

> 任务标识：`D3-01` ｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/6（Page 1，P015）「AI 充当面试官……既有专业性深度问题，又有非专业类问题，甚至可以一面、二面……不能是纯文字面试，必须支持电话面试、或视频面试」
>
> **范围标注**：
> 1. Q2 已确认 **MVP 只做应用内语音（语音问答 + AI 追问），不做真实电话拨号；视频列 P1**。本契约的音频上传接口即「应用内语音」的落地。
> 2. **「尽可能接近真实面试」的可测判据依赖 T-02（Q8）书面确认**。本期只保证「一面 / 二面两轮 + 专业深度与非专业问题配比 + 追问规则 + 状态机合法流转」这些可核查事实。
> 3. ASR / TTS / LLM **本期全部走 Mock**（决策记录 §7.2、§8.4），未引入新的第三方服务（6.1 第 320 行不触发，见 §8.4）。`STT_API_KEY` / `TTS_API_KEY` 仍为 `YOUR_` 占位，RealProvider 未激活。
> 4. **音频合规按 `PROJECT_RULES.md` 3.2.1（v2.0 本项目版）**：密钥不进代码/日志、音频不进审计（`audit_metadata` 只写白名单元数据）、临时音频转写后立即删除（`AudioVault.purge` + `cleanup_expired` 按 `AUDIO_RETENTION_SECONDS` 兜底）、`production_gate()` 生产门禁 fail-closed 四条。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/interviews` |
| Content-Type | JSON 接口 `application/json; charset=utf-8`；**音频上传为 `multipart/form-data`** |
| 统一响应信封 | 与 `docs/api/auth.md` §0 一致：`{"code","message","trace_id","data"}` |
| 认证方式 | `Authorization: Bearer <access_token>`；**全部接口需登录** |
| 权限模型 | `require(perm)`（3.3）：写 `interview:write:self`、读 `interview:read:self`；业务层按 `user_id` 纵深校验 |
| 状态机 | `created → round_one → round_two → completed`；非法流转返回 409 `E_INTERVIEW_INVALID_STATE` |
| 存储 | JSON 文件持久化 `backend/.data/interviews.json`；临时音频 `backend/.data/audio_tmp/`（转写后立即删除） |
| 兼容性 | v1 首发；新增字段向后兼容，按 2.2.1 记录变更 |

**状态流转表**：

| 当前状态 | 合法后继 | 触发条件 |
| --- | --- | --- |
| `created` | `round_one` | 创建面试时直接进入一面 |
| `round_one` | `round_two` | 一面全部问题（含追问）作答完毕 |
| `round_one` | `completed` | 一面问题少于配置、直接结束（保留的合法迁移） |
| `round_two` | `completed` | 二面全部问题（含追问）作答完毕 |
| `completed` | 无 | 任何继续作答 / 上传返回 409 |

**错误码表**：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 / 201 | `OK` | 成功 | 读取 `data` |
| 401 | `E_UNAUTHORIZED` | 未登录 / 令牌无效或过期 | 清除令牌并跳转登录 |
| 403 | `E_FORBIDDEN` | 操作他人面试 | 提示无权限 |
| 403 | `E_AUDIO_CONSENT_REQUIRED` | 音频上传未单独授权（`consent=false`） | 弹出录音授权确认再重试 |
| 404 | `E_INTERVIEW_NOT_FOUND` | `interview_id` 不存在 | 刷新列表 |
| 409 | `E_INTERVIEW_INVALID_STATE` | 面试已结束仍继续作答 / 上传，或非法状态流转 | 展示结果页，禁止继续提交 |
| 422 | `E_INVALID_PARAM` | 类型 / 长度 / 格式不合法、问题 ID 不存在或已作答 | 展示 `message` |
| 422 | `E_AUDIO_INVALID` | 扩展名 / MIME / 大小不合法（1 字节 – 5 MiB） | 提示重新录音 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id` |

错误响应示例：

```json
{"code": "E_AUDIO_CONSENT_REQUIRED", "message": "录音前须单独授权", "trace_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "data": {}}
```

---

## 1. 创建面试 `POST /api/v1/interviews`

**基本信息**：创建一次模拟面试并生成一面问题清单；完整 URL `POST /api/v1/interviews`；**需要登录**；权限 `interview:write:self`；成功状态码 **201**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `resume_id` | body | string \| null | 否 | `null` | 形如 `res_[0-9a-f]{16}`；`null` / 缺省表示不关联 | 可选：关联二/5 已创建简历，用于「根据简历提问」 | `"res_5a1c9e3b7d2f4086"` | `"abc"` |

> 本期不校验 `resume_id` 是否真实存在（R-05 数据由调用方保证）；Q8 确认后可补存在性与归属校验。

### 请求体示例

```http
POST /api/v1/interviews HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8
Authorization: Bearer <payload_b64url>.<sig_b64url>

{"resume_id": "res_5a1c9e3b7d2f4086"}
```

**非法示例（422）**：

```json
{"resume_id": "not-a-resume-id"}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.interview` | object | 是 | 不会为 null | — | 面试记录 | 见下 |
| `data.interview.interview_id` | string | 是 | 不会为空 | — | `itv_` + 16 位十六进制 | `"itv_5a1c9e3b7d2f4086"` |
| `data.interview.user_id` | string | 是 | 不会为空 | — | 归属用户 | `"usr_3f8a1c2d4b5e6f70"` |
| `data.interview.resume_id` | string \| null | 是 | `null` = 未关联 | — | 关联的简历 ID | `"res_5a1c9e3b7d2f4086"` |
| `data.interview.state` | string(enum) | 是 | 不会为空 | `created`/`round_one`/`round_two`/`completed` | 当前状态 | `"round_one"` |
| `data.interview.round` | integer | 是 | 不会为 0 | 1 / 2 | 当前轮次（一面 / 二面） | `1` |
| `data.interview.questions` | array[object] | 是 | `[]` 不会出现 | — | 已生成的问题清单 | 见下 |
| `data.interview.questions[].question_id` | string | 是 | 不会为空 | — | 问题 ID | `"q_1a2b3c4d5e6f"` |
| `data.interview.questions[].round` | integer | 是 | 不会为 0 | 1 / 2 | 所属轮次 | `1` |
| `data.interview.questions[].category` | string(enum) | 是 | 不会为空 | `professional` / `non_professional` | 问题类别（专业 / 非专业） | `"non_professional"` |
| `data.interview.questions[].depth` | string(enum) | 是 | 不会为空 | `basic` / `deep` | 问题深度分层 | `"basic"` |
| `data.interview.questions[].text` | string | 是 | 不会为空 | — | 问题正文 | `"请做一分钟自我介绍..."` |
| `data.interview.questions[].is_followup` | boolean | 是 | — | — | 是否为追问 | `false` |
| `data.interview.answers` | array[object] | 是 | `[]` = 尚未作答 | — | 作答记录 | `[]` |
| `data.interview.created_at` | integer | 是 | 不会为 0 | — | 创建时间，Unix 秒 | `1730000000` |
| `data.interview.updated_at` | integer | 是 | 不会为 0 | — | 更新时间，Unix 秒 | `1730000000` |
| `data.next_question` | object \| null | 是 | `null` = 无待答问题 | 字段同 `questions[]` | 下一题 | 见下 |

> **安全约定**：`interview` 公开视图**不含** `audit_metadata`（音频元数据）与任何音频原文 / 转写文本 / URL / 密钥（3.2.1 第 2 条）。

### 成功返回示例（201，节选）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "b2c3d4e5f60718293a4b5c6d7e8f90a1",
  "data": {
    "interview": {"interview_id": "itv_5a1c9e3b7d2f4086", "user_id": "usr_3f8a1c2d4b5e6f70", "resume_id": "res_5a1c9e3b7d2f4086", "state": "round_one", "round": 1,
      "questions": [
        {"question_id": "q_1a2b3c4d5e6f", "round": 1, "category": "non_professional", "depth": "basic", "text": "请做一分钟自我介绍，并说明你为什么对本岗位感兴趣。", "is_followup": false},
        {"question_id": "q_2b3c4d5e6f70", "round": 1, "category": "professional", "depth": "basic", "text": "请介绍你简历中最有代表性的一个项目，以及你承担的具体职责。", "is_followup": false},
        {"question_id": "q_3c4d5e6f7081", "round": 1, "category": "non_professional", "depth": "basic", "text": "请用 STAR 方式讲一次你与团队协作解决分歧的经历。", "is_followup": false}
      ],
      "answers": [], "created_at": 1730000000, "updated_at": 1730000000},
    "next_question": {"question_id": "q_1a2b3c4d5e6f", "round": 1, "category": "non_professional", "depth": "basic", "text": "请做一分钟自我介绍，并说明你为什么对本岗位感兴趣。", "is_followup": false}
  }
}
```

### 使用方法与业务规则

- **前置条件**：已注册登录；服务通过 fail-closed 校验。
- **调用顺序**：注册 → 登录 →（可选创建简历）→ 本接口 → `POST /{id}/answers` 或 `POST /{id}/audio`。
- **幂等与防重**：**非幂等**，每次新建面试并生成新 `interview_id`；不使用 `Idempotency-Key`。
- **频率/额度限制**：本期无独立限流；一面固定 3 题、二面固定 3 题，追问按规则追加。
- **状态流转**：创建后直接为 `round_one`（`created → round_one` 一次性完成）。
- **边界场景**：`resume_id=null` 合法；同一用户可创建多次面试（互不影响）；服务重启后从 `interviews.json` 恢复。
- **前端处理建议**：按 `questions` 顺序播放/展示，用 `next_question` 驱动流程。
- **错误契约**：401 / 422 / 500。
- **状态和权限补充**：归属由令牌决定；无删除接口；并发创建由仓库锁保证 ID 不冲突。

---

## 2. 查询面试 `GET /api/v1/interviews/{interview_id}`

**基本信息**：读取本人面试状态与问题清单；完整 URL `GET /api/v1/interviews/{interview_id}`；**需要登录**；权限 `interview:read:self`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `interview_id` | path | string | 是 | 无 | `itv_` + 16 位十六进制 | 面试 ID | `"itv_5a1c9e3b7d2f4086"` | `"abc"` |

> **无请求体**。非法示例：不带 `Authorization` 调用 → 401。

### 返回参数表

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.interview` | object | 是 | 不会为 null | 字段及嵌套结构**与 §1 完全一致** | 见 §1 |
| `data.next_question` | object \| null | 是 | `null` = 面试已完成，无待答问题 | 下一题，字段同 `questions[]` | 见 §1 |
| `data.production_gate.production_enabled` | boolean | 是 | — | 生产门禁是否放行（3.2.1 第 4 条） | `false` |
| `data.production_gate.provider` | string | 是 | 不会为空 | 当前语音 Provider | `"mock"` |
| `data.production_gate.reason` | string | 是 | 不会为空 | 门禁说明 | `"真实语音 Provider 未启用，生产门禁 fail-closed"` |

### 成功返回示例（200，节选）

```json
{"code": "OK", "message": "success", "trace_id": "c3d4e5f60718293a4b5c6d7e8f90a1b2", "data": {"interview": {"interview_id": "itv_5a1c9e3b7d2f4086", "state": "round_one", "round": 1, "questions": [], "answers": []}, "next_question": {"question_id": "q_1a2b3c4d5e6f", "text": "请做一分钟自我介绍..."}, "production_gate": {"production_enabled": false, "provider": "mock", "reason": "真实语音 Provider 未启用，生产门禁 fail-closed"}}}
```

**失败返回示例（404）**：

```json
{"code": "E_INTERVIEW_NOT_FOUND", "message": "面试不存在", "trace_id": "d4e5f60718293a4b5c6d7e8f90a1b2c3", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌且面试属于本人。
- **调用顺序**：创建后任意时刻可查。
- **幂等与防重**：纯读接口。
- **频率/额度限制**：无。
- **状态流转**：无（只读）。
- **边界场景**：完成后 `next_question=null`；他人面试 → 403；不存在 → 404。
- **前端处理建议**：`production_enabled=false` 时明确标注「Mock 语音」，不得对外宣称真实 AI 面试。
- **错误契约**：401 / 403 / 404 / 500。
- **状态和权限补充**：只读；资源归属按 `user_id` 校验。

---

## 3. 提交作答 `POST /api/v1/interviews/{interview_id}/answers`

**基本信息**：提交一条文字/转写作答，按规则生成追问并推进状态机；完整 URL `POST /api/v1/interviews/{interview_id}/answers`；**需要登录**；权限 `interview:write:self`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `interview_id` | path | string | 是 | 无 | `itv_` + 16 位十六进制 | 面试 ID | `"itv_5a1c9e3b7d2f4086"` | `"abc"` |
| `question_id` | body | string | 是 | 无 | 1–64；必须是该面试中**未作答**的问题 | 目标问题 | `"q_1a2b3c4d5e6f"` | `"q_notexist"`、已作答 ID |
| `answer_text` | body | string | 是 | 无 | 去空白后 2–4000 | 作答文本（可为 ASR 转写结果） | `"我在课程项目中负责后端，用 Python 写了..." ` | `""`、4001 字符 |

**追问规则**：作答去空白后 <30 字，**或**未包含「例如 / 比如 / 数据 / 因为 / 结果 / 验证 / % / 倍」任一标记 → 追加 1 条追问（`is_followup=true`），计入当前轮次问题清单。

### 请求体示例

```http
POST /api/v1/interviews/itv_5a1c9e3b7d2f4086/answers HTTP/1.1
Content-Type: application/json; charset=utf-8
Authorization: Bearer <token>

{"question_id": "q_1a2b3c4d5e6f", "answer_text": "我在课程项目中负责后端与模型接入，用 Python 完成接口开发，最终把检索命中率从 60% 提升到 85%，并用 200 条样本验证了结论。"}
```

**非法示例（422）**：

```json
{"question_id": "q_1a2b3c4d5e6f", "answer_text": ""}
```

### 返回参数表

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.interview` | object | 是 | 不会为 null | 字段及嵌套结构与 §1 一致（含新增追问） | 见 §1 |
| `data.interview.answers[]` | array[object] | 是 | `[]` = 尚未作答 | 作答记录 | 见下 |
| `data.interview.answers[].question_id` | string | 是 | 不会为空 | 对应问题 ID | `"q_1a2b3c4d5e6f"` |
| `data.interview.answers[].answer_text` | string | 是 | 不会为空 | 作答文本 | 见请求示例 |
| `data.interview.answers[].round` | integer | 是 | 不会为 0 | 所属轮次 | `1` |
| `data.interview.answers[].created_at` | integer | 是 | 不会为 0 | 作答时间，Unix 秒 | `1730000000` |
| `data.followup` | object \| null | 是 | `null` = 未触发追问 | 追问问题，字段同 `questions[]` | 见下 |
| `data.next_question` | object \| null | 是 | `null` = 面试已完成 | 下一题 | 见 §1 |

### 成功返回示例（200，节选）

```json
{"code": "OK", "message": "success", "trace_id": "e5f60718293a4b5c6d7e8f90a1b2c3d4", "data": {"interview": {"interview_id": "itv_5a1c9e3b7d2f4086", "state": "round_one", "round": 1, "questions": [], "answers": [{"question_id": "q_1a2b3c4d5e6f", "answer_text": "我在课程项目中负责后端...", "round": 1, "created_at": 1730000000}]}, "followup": null, "next_question": {"question_id": "q_2b3c4d5e6f70", "text": "请介绍你简历中最有代表性的一个项目..."}}}
```

**失败返回示例（409 已结束）**：

```json
{"code": "E_INTERVIEW_INVALID_STATE", "message": "面试已结束，不能继续作答", "trace_id": "f60718293a4b5c6d7e8f90a1b2c3d4e5", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌；面试属于本人且状态非 `completed`。
- **调用顺序**：创建面试 → 逐题提交 `answers`（或改走 `audio` 上传）。
- **幂等与防重**：**非幂等**；同一 `question_id` 重复提交 → 422（已作答），不重复计入答案。
- **频率/额度限制**：本期无独立限流；单题文本 ≤4000 字符。
- **状态流转**：一面全部问题作答完毕 → `round_two`（生成二面 3 题）；二面全部作答完毕 → `completed`；非法流转（如从 `completed` 继续）→ 409。
- **边界场景**：答案过短触发追问，追问也须作答才能进入下一轮；他人面试 → 403；不存在 → 404。
- **前端处理建议**：`followup` 非空时优先展示追问；`next_question=null` 时跳结果页。
- **错误契约**：401 / 403 / 404 / 409 / 422 / 500。
- **状态和权限补充**：归属校验在业务层；并发提交同一问题由仓库锁保证只记一次。

---

## 4. 音频上传 `POST /api/v1/interviews/{interview_id}/audio`

**基本信息**：上传一段语音作答（应用内语音面试），转写后返回文本与元数据；完整 URL `POST /api/v1/interviews/{interview_id}/audio`；**需要登录**；权限 `interview:write:self`；请求 `multipart/form-data`；成功状态码 **200**。

> **3.2.1 裁剪后四原则落地**：① 密钥不进代码/日志 —— Provider 从 `Settings` 读凭证，Mock 无凭证；② **音频不进审计** —— 只返回 `metadata` 白名单元数据，绝不含音频原文 / 转写文本 / 音频 URL / 密钥；③ 临时音频限期删除 —— 转写完成后立即 `purge`，并提供 `cleanup_expired()` 按 `AUDIO_RETENTION_SECONDS` 清理；④ 生产门禁 —— `voice_provider=mock` 时 `production_enabled=false`（fail-closed）。
> **录音前单独授权**：`consent` 必须为 `true`，否则 403 `E_AUDIO_CONSENT_REQUIRED`。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `interview_id` | path | string | 是 | 无 | `itv_` + 16 位十六进制 | 面试 ID | `"itv_5a1c9e3b7d2f4086"` | `"abc"` |
| `audio` | formData | file(binary) | 是 | 无 | 扩展名 ∈ `.wav/.webm/.mp3/.m4a/.ogg`；MIME ∈ `audio/wav`、`audio/webm`、`audio/mpeg`、`audio/mp4`、`audio/ogg`、`application/octet-stream`；大小 **1 字节 – 5 MiB** | 语音作答音频 | `answer.webm` | `note.txt`、6 MiB 文件 |
| `consent` | formData | boolean | 是 | 无 | **必须为 `true`** | 录音前单独授权 | `true` | `false`（403） |

### 请求示例

```http
POST /api/v1/interviews/itv_5a1c9e3b7d2f4086/audio HTTP/1.1
Host: <host>
Content-Type: multipart/form-data; boundary=----FormBoundary
Authorization: Bearer <payload_b64url>.<sig_b64url>

------FormBoundary
Content-Disposition: form-data; name="audio"; filename="answer.webm"
Content-Type: audio/webm

<binary audio bytes>
------FormBoundary
Content-Disposition: form-data; name="consent"

true
------FormBoundary--
```

**非法示例（403 未授权）**：同上但 `consent=false`。

**非法示例（422 类型）**：`filename="note.txt"` / `audio` 为 0 字节。

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.interview_id` | string | 是 | 不会为空 | 面试 ID | `"itv_5a1c9e3b7d2f4086"` |
| `data.transcript` | string | 是 | `""` = 无转写结果 | Mock 转写文本（**仅本次响应返回，不写入审计**） | `"（ Mock 转写：已收到语音作答... ）"` |
| `data.provider` | string(enum) | 是 | 不会为空 | `mock` / `real` | `"mock"` |
| `data.degraded` | boolean | 是 | — | 是否使用 Mock 兜底 | `true` |
| `data.metadata` | object | 是 | 不会为 null | **白名单元数据，音频不进审计** | 见下 |
| `data.metadata.provider` | string | 是 | 不会为空 | Provider 名 | `"mock"` |
| `data.metadata.model` | string | 是 | 不会为空 | 模型标识 | `"mock-asr-v1"` |
| `data.metadata.duration_ms` | integer | 是 | `0` = 未测量 | 时长（本期未实测） | `0` |
| `data.metadata.error_code` | string | 是 | 不会为空 | `OK` / `REAL_PROVIDER_FALLBACK` | `"OK"` |
| `data.metadata.bytes` | integer | 是 | 不会为 0 | 音频字节数 | `20480` |
| `data.metadata.mime_type` | string | 是 | 不会为空 | MIME 类型 | `"audio/webm"` |
| `data.metadata.created_at` | integer | 是 | 不会为 0 | 记录时间，Unix 秒 | `1730000000` |
| `data.temp_file_purged` | boolean | 是 | — | 临时音频是否已删除 | `true` |
| `data.production_gate.production_enabled` | boolean | 是 | — | 生产门禁 | `false` |
| `data.production_gate.provider` | string | 是 | 不会为空 | 当前 Provider | `"mock"` |
| `data.production_gate.reason` | string | 是 | 不会为空 | 门禁说明 | 见 §2 |

### 成功返回示例（200）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "708192a3b4c5d6e7f8091a2b3c4d5e6f",
  "data": {
    "interview_id": "itv_5a1c9e3b7d2f4086",
    "transcript": "（ Mock 转写：已收到语音作答，请结合文字要点核对 ）",
    "provider": "mock",
    "degraded": true,
    "metadata": {"provider": "mock", "model": "mock-asr-v1", "duration_ms": 0, "error_code": "OK", "bytes": 20480, "mime_type": "audio/webm", "created_at": 1730000000},
    "temp_file_purged": true,
    "production_gate": {"production_enabled": false, "provider": "mock", "reason": "真实语音 Provider 未启用，生产门禁 fail-closed"}
  }
}
```

**失败返回示例（403 未授权）**：见 §0 错误响应示例。

### 使用方法与业务规则

- **前置条件**：有效令牌；面试属于本人且非 `completed`；**用户已单独勾选录音授权**。
- **调用顺序**：创建面试 → 前端录音并获取授权 → 本接口 → 用 `transcript` 调用 `POST /{id}/answers` 提交作答（本期不自动把转写写入答案，避免误判）。
- **幂等与防重**：**非幂等**，每次上传追加一条 `audit_metadata`；重复上传不会覆盖已有记录。
- **频率/额度限制**：单文件 ≤5 MiB；本期无频率限流，D4 前须评估。
- **状态流转**：`completed` 状态下上传 → 409；其余状态均可上传。
- **边界场景**：`consent=false` → 403；扩展名 / MIME / 大小不合 → 422；真实 Provider 不可用 → 自动切 Mock，`degraded=true` + `error_code=REAL_PROVIDER_FALLBACK`，仍返回 200；临时文件在 `finally` 中删除，即使转写异常也不残留。
- **前端处理建议**：`degraded=true` 时展示「Mock 语音，需人工核对」；`production_enabled=false` 时不得宣称真实 AI 面试；不要把 `transcript` 写入前端日志。
- **错误契约**：401 / 403（`E_FORBIDDEN` / `E_AUDIO_CONSENT_REQUIRED`）/ 404 / 409 / 422 / 500。
- **状态和权限补充**：归属校验在业务层；音频内容与转写文本**不进入持久化记录**（只留白名单元数据）；无额度扣减、无删除接口。

---

## 5. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 资源归属 | 幂等 | 限流 |
| --- | --- | --- | --- | --- | --- |
| `POST /interviews` | 是 | `interview:write:self` | 令牌用户 | 否 | 本期无 |
| `GET /interviews/{id}` | 是 | `interview:read:self` | user_id 校验 | 是 | 本期无 |
| `POST /interviews/{id}/answers` | 是 | `interview:write:self` | user_id 校验 | 否 | 本期无 |
| `POST /interviews/{id}/audio` | 是 | `interview:write:self` | user_id 校验 | 否 | ≤5 MiB，D4 评估频率 |

## 6. 兼容性（2.1.1 第 8 条）

- v1 首发；统一信封与 `docs/api/auth.md` 一致。
- Q8 确认「尽可能接近真实面试」判据后，若问题配比 / 轮次调整，属于**行为变更**，须按 2.2.1 增加「变更记录」小节并通知前端。
- Q2 的「视频列 P1」若后续启用，须新增独立接口并保持本契约不变（向后兼容）。
- 真实语音 Provider 启用后 `provider` 枚举新增 `real` 为向后兼容追加。

## 7. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义
- [x] 有完整请求体示例（含 multipart/form-data 示例；`GET` 已标注「无请求体」）
- [x] 有返回参数表，`data.interview.questions[]` / `answers[]` / `metadata` 嵌套结构已逐一展开
- [x] 有成功返回示例；无数据场景已说明
- [x] 每个接口都有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议
- [x] 至少一个非法参数示例
