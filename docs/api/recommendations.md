# 二/7 人岗推荐、定制简历与批量下载接口契约

> 任务标识：`D4-01` ｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/7（Page 1，P016）「根据企业对人才的时间、技能要求自动推荐学生，并生成针对该企业的简历，供老师或企业批量下载」
>
> **范围待确认标注（T-02）**：
> 1. 「**时间要求**」术语文档未定义，本期以岗位 `internship_period` 与学生 `available_period` 做**区间重叠筛选**为临时口径，**依赖 T-02（Q8）确认**；未确认前默认不做时间淘汰（见 §1 `require_period_match`），且每个候选返回 `period_matched` 供核验。
> 2. **企业独立账号与下载授权链依赖 T-02（Q6）确认**。本期批量下载由**老师代操作**（角色范围默认 `teacher`），企业下载方账号、审批链待 Q6 书面确认后按 2.2.1 记录变更。
> 3. **推荐有效性判据、AI 输出质量阈值依赖 T-02（Q8）确认**；本期匹配度为可复核的规则算法（§0.4），不保证业务准确率，只保证「按交集 + 熟练度加权排序、附缺项清单」。
> 4. **教师查看学生自评数据的可见范围依赖 T-02（Q6）确认**；本期仅读取技能标签、熟练度、授权标记与可实习时间段，不返回账号、邮箱等账号属性。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/recommendations` |
| Content-Type | 请求 / 响应均为 `application/json; charset=utf-8` |
| 统一响应信封 | 与 `docs/api/auth.md` §0 完全一致：`{"code","message","trace_id","data"}`；成功 `code="OK"`，`data` 恒为对象 |
| 认证方式 | `Authorization: Bearer <access_token>`；**本契约三个接口均需登录** |
| 权限模型 | 权限收口在 `require(perm, ..., allowed_roles)` 依赖（3.3）：推荐查询 / 定制简历 `recommend:read`；批量下载 `recommend:download`；业务层做纵深防御，不逐接口手写判断 |
| 角色范围 | 本期 `RECOMMEND_ALLOWED_ROLES` 默认 `teacher`（老师代操作）；配置项留空时也按 `teacher` 生效，不向全体角色开放；企业下载方待 Q6 确认后追加 |
| 存储 | JSON 文件持久化：岗位 `jobs.json`、账号 `users.json`、自评 `profile.json`、简历 `resumes.json`、下载留痕 `usage_events.json`（均在 `backend/.data/`，复用 `JsonKVStore`，不建数据库） |
| 兼容性 | v1 首发，无旧客户端；后续新增字段一律向后兼容，按 2.2.1 记录变更 |

### 0.1 错误码表（在 R-01 统一码表基础上新增）

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 | `OK` | 成功（含空推荐结果、含全部被排除后的 0 份下载） | 读取 `data` |
| 401 | `E_UNAUTHORIZED` | 缺令牌 / 令牌格式错误 / 令牌无效或过期 | 清除本地令牌并跳转登录 |
| 403 | `E_FORBIDDEN` | 角色不在 `RECOMMEND_ALLOWED_ROLES` 允许范围（默认仅 `teacher`） | 提示当前角色无推荐/下载权限，联系项目负责人 |
| 404 | `E_JOB_NOT_FOUND` | `job_id` 对应岗位不存在 | 校验岗位 ID，返回岗位列表重新选择 |
| 422 | `E_INVALID_PARAM` | 参数类型 / 长度 / 格式 / 数量不合法（`job_id`、`limit`、`min_match_score`、`student_ids`） | 展示 `message` 并定位字段 |
| 422 | `E_TOO_MANY_STUDENTS` | `student_ids` 超过单次下载上限（默认 50，可由 `RECOMMEND_DOWNLOAD_LIMIT` 配置） | 拆分为多个下载包 |
| 422 | `E_NO_AUTHORIZED_STUDENT` | `student_ids` 全部为未授权导出或不存在，无一份可下载 | 提示先由学生在自评中开启 `export_authorized`，或更换名单 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id`，不展示内部细节 |

错误响应示例（所有错误同构）：

```json
{"code": "E_TOO_MANY_STUDENTS", "message": "单个下载包最多 50 人，当前 51 人", "trace_id": "1a2b3c4d5e6f708192a3b4c5d6e7f809", "data": {}}
```

### 0.2 公共字段与术语

| 术语 | 本期定义 | 性质 |
| --- | --- | --- |
| 岗位要求技能 `required_skills` | 复用 R-03 的 `MockProvider` 对岗位 `jd_text` 做离线关键词分析得到的技能标签（去重、最多 8 条），与 `POST /api/v1/skills/analyze` 同源 | 规则算法，非 LLM |
| 匹配技能 `matched_skills` | `required_skills` 与学生自评技能标签（大小写不敏感归一）的交集 | 规则算法 |
| 缺项清单 `missing_skills` | `required_skills − matched_skills`，即岗位要求但学生未掌握的技能标签 | 规则算法 |
| `match_score` | `round(0.6 × 交集覆盖率 + 0.4 × 熟练度加权, 4)`，取值 0–1；覆盖率 = `len(matched)/len(required)`，熟练度加权 = `Σ(level)/(4×len(required))`，`level` 为自评 0–4 级 | 可复核公式，见 §0.4 |
| `period_matched` | 岗位 `internship_period` 与学生 `available_period` 区间是否重叠；`true` / `false` / `null`（任一侧缺失或无法解析，Q8 未确认前不据此淘汰） | Q8 临时口径 |
| `export_authorized` | 学生在**自评数据**中设置的「允许向企业导出本人简历」标记，**默认 `false`**；批量下载逐份校验 | Q6/Q8 待确认口径 |
| `usage_event` | 批量下载留痕事件（`event_type=resume_batch_download`），记录谁、何时、哪个岗位、下载了哪些学生 ID、份数 | **与 Q5 取证三件套的 usage_event 是不同用途、同一存储**，见 §0.5 |

### 0.3 匹配度算法（规则算法，不用 LLM）

采用规则算法而非 LLM，理由见 `docs/决策记录.md` §9.2（6.1 轻量评判）：可复核、可测试、无外部依赖、结果稳定，且二/7 字面未要求「AI 推荐」。

```
required = 去重(MockProvider.analyze(job.jd_text).tags[].name)[:8]
student  = {(skill_name.lower(), level) for item in profile.skills}
matched  = [r for r in required if r.lower() in student]
missing  = [r for r in required if r.lower() not in student]
coverage = len(matched) / len(required)                 # 交集覆盖率
weighted = sum(student[r.lower()] for r in matched) / (4 * len(required))  # 熟练度加权
match_score = round(0.6 * coverage + 0.4 * weighted, 4)
```

- 排序：`match_score` 降序，同分按 `user_id` 升序稳定排序。
- 无 `required`（JD 无关键词）时返回 `required=[]`，所有候选 `match_score=0`、`missing_skills=[]`，不报错。
- 技能标签归一：去首尾空白 + 转小写；不做同义词归并（Q8 未定义技能词表，归并会引入不可复核语义）。

### 0.4 时间区间筛选（Q8 临时口径）

- 岗位侧 `internship_period`（D2 已保存，字符串）、学生侧 `available_period`（本期新增自评字段，字符串）。
- 解析形如 `YYYY-MM-DD 至 YYYY-MM-DD` / `~` / `—` 的区间，得到 `[start, end]`；两区间 `start1 <= end2 and start2 <= end1` 视为重叠。
- 任一侧缺失、为空或无法解析 → `period_matched = null`，**不作为淘汰依据**。
- 仅当请求 `require_period_match=true` 时，才剔除 `period_matched is not True` 的候选；默认 `false`（Q8 未确认，不擅自按时间淘汰）。
- **依赖 T-02（Q8）确认**：若评审方定义「时间要求」为到岗日期、每周可投入天数或其它语义，本实现须按变更记录调整。

### 0.5 usage_event 留痕（谁 / 何时 / 哪个岗位 / 哪些学生 / 份数）

每次成功批量下载写一条 `usage_event`（`backend/.data/usage_events.json`，`JsonKVStore` 原子替换，重启可读回）：

| 字段 | 含义 |
| --- | --- |
| `event_id` | `evt_` + 16 位十六进制 |
| `event_type` | 恒为 `resume_batch_download` |
| `actor_user_id` / `actor_role` | 触发者用户 ID 与角色，来自令牌（不接受客户端传入） |
| `job_id` | 目标岗位 |
| `student_ids` | **实际下载**的学生 ID 列表（仅已授权者） |
| `count` | 实际份数 = `len(student_ids)` |
| `excluded_student_ids` | 因未授权 / 不存在被排除的学生 ID 列表 |
| `created_at` | 触发时间，Unix 秒 |

> 该事件是**下载侧使用记录留痕**，与 Q5 证据三件套中「注册 → 生成简历 → 完成语音面试」的 `usage_event` 用途不同，共用同一存储与命名以便 D6 统一导出；本期不改动、不替代 Q5 取证链。日志只记 `event_id` 与 `count`，不打印学生名单、简历正文或密钥（3.2）。

---

## 1. 按岗位推荐学生 `POST /api/v1/recommendations/query`

**基本信息**：输入岗位 ID 与可选筛选条件，输出按匹配度降序排列的候选人列表、每人缺项清单与时间匹配标记。完整 URL `POST /api/v1/recommendations/query`；**需要登录**；所需权限 `recommend:read`；所需角色：默认 `teacher`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证；角色与操作者从此令牌推导 | `"Bearer <payload>.<sig>"` | 缺失、`"Token xxx"` |
| `job_id` | body | string | 是 | 无 | 必须匹配 `^job_[0-9a-f]{16}$`；必须存在 | 目标岗位，其 `jd_text` 用于分析要求技能 | `"job_5a1c9e3b7d2f4086"` | `""`、`"job_x"`、不存在的 ID（404） |
| `min_match_score` | body | number \| null | 否 | `null` | 0–1 之间；`null` 表示不过滤 | 只保留 `match_score >= 该值` 的候选 | `0.5` | `-0.1`、`1.5`、`"high"` |
| `require_period_match` | body | boolean | 否 | `false` | 必须是布尔 | 为 `true` 时剔除 `period_matched is not True` 的候选（Q8 临时口径） | `true` | `"true"`、`1` |
| `limit` | body | integer \| null | 否 | `20` | 1–50 的整数 | 返回候选上限（排序后截断） | `10` | `0`、`51`、`1.5` |
| `student_ids` | body | array[string] \| null | 否 | `null` | 数组、每项为字符串、最多 50 项 | 可选：只在这些学生中推荐（便于按名单复核） | `["usr_..."]` | `"all"`、含非字符串项 |

**互斥/依赖**：`job_id` 与其它字段无互斥；`require_period_match=true` 时，时间不可解析的候选（`period_matched=null`）会被剔除；不接受客户端传入 `actor_role` / `required_skills` / `match_score` 等字段（忽略）。

### 请求体示例

```http
POST /api/v1/recommendations/query HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8
Authorization: Bearer <payload_b64url>.<sig_b64url>

{
  "job_id": "job_5a1c9e3b7d2f4086",
  "min_match_score": 0.3,
  "require_period_match": false,
  "limit": 20
}
```

**非法示例（触发 422）**：

```json
{"job_id": "job_not_exist_format", "limit": 51}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.job` | object | 是 | 不会为 null | — | 目标岗位摘要 | 见下 |
| `data.job.job_id` | string | 是 | 不会为空 | — | 岗位 ID | `"job_5a1c9e3b7d2f4086"` |
| `data.job.company_name` | string | 是 | 不会为空 | — | 企业名称 | `"某科技有限公司"` |
| `data.job.position_name` | string | 是 | 不会为空 | — | 岗位名称 | `"AI 算法实习生"` |
| `data.job.internship_period` | string \| null | 是 | `null` = 未提供 | — | 岗位可实习时间段（Q8 临时口径） | `"2027-03-01 至 2027-06-30"` |
| `data.required_skills` | array[string] | 是 | `[]` = JD 未识别出技能 | — | 岗位要求技能标签（去重、≤8） | `["Python", "PyTorch", "SQL"]` |
| `data.items` | array[object] | 是 | `[]` = 无候选 | — | 候选人列表，按 `match_score` 降序 | 见下 |
| `data.items[].user_id` | string | 是 | 不会为空 | — | 学生用户 ID | `"usr_3f8a1c2d4b5e6f70"` |
| `data.items[].display_name` | string | 是 | 不会为空 | — | 学生展示名（来自账号，不含账号名/邮箱） | `"李同学"` |
| `data.items[].role` | string(enum) | 是 | 不会为空 | `student` | 候选角色，恒为 `student` | `"student"` |
| `data.items[].match_score` | number | 是 | `0` = 无交集 | 0–1 | 匹配度，公式见 §0.3 | `0.62` |
| `data.items[].matched_skills` | array[object] | 是 | `[]` = 无交集 | — | 命中的技能及熟练度 | 见下 |
| `data.items[].matched_skills[].name` | string | 是 | 不会为空 | — | 岗位要求技能标签 | `"Python"` |
| `data.items[].matched_skills[].level` | integer | 是 | 0 = 了解 | 0–4 | 学生自评熟练度 | `3` |
| `data.items[].missing_skills` | array[string] | 是 | `[]` = 无缺项 | — | 岗位要求但学生未掌握的技能标签 | `["Docker"]` |
| `data.items[].export_authorized` | boolean | 是 | `false` = 未授权导出 | — | 批量下载时是否可包含该生（默认 false） | `false` |
| `data.items[].period_matched` | boolean \| null | 是 | `null` = 时间口径不可用 | `true`/`false`/`null` | 时间区间是否重叠（Q8 临时口径） | `true` |
| `data.total` | integer | 是 | `0` = 无候选 | — | 过滤后候选总数（截断前） | `2` |
| `data.returned` | integer | 是 | `0` = 无返回 | — | `items` 长度（截断后） | `2` |
| `data.algorithm` | object | 是 | 不会为 null | — | 本次算法口径，供复核 | 见下 |
| `data.algorithm.name` | string | 是 | 不会为空 | — | 算法标识 | `"skill_intersection_plus_level_v1"` |
| `data.algorithm.formula` | string | 是 | 不会为空 | — | 匹配度公式文本 | 见 §0.3 |
| `data.algorithm.provider` | string | 是 | 不会为空 | `mock` | 岗位技能来源 Provider | `"mock"` |
| `data.algorithm.period_filter_applied` | boolean | 是 | — | — | 本次是否实际按时间淘汰 | `false` |
| `data.algorithm.q8_pending` | boolean | 是 | — | — | 恒为 `true`：时间/推荐有效性口径依赖 T-02（Q8） | `true` |

> 响应不含账号名、邮箱、密码哈希、令牌、密钥（3.2）；日志不打印 `jd_text` 原文与学生名单。

### 成功返回示例（200）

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
      "internship_period": "2027-03-01 至 2027-06-30"
    },
    "required_skills": ["Python", "PyTorch", "SQL"],
    "items": [
      {
        "user_id": "usr_3f8a1c2d4b5e6f70",
        "display_name": "李同学",
        "role": "student",
        "match_score": 0.62,
        "matched_skills": [{"name": "Python", "level": 3}, {"name": "SQL", "level": 2}],
        "missing_skills": ["PyTorch"],
        "export_authorized": true,
        "period_matched": true
      }
    ],
    "total": 1,
    "returned": 1,
    "algorithm": {
      "name": "skill_intersection_plus_level_v1",
      "formula": "0.6*len(matched)/len(required) + 0.4*sum(level)/(4*len(required))",
      "provider": "mock",
      "period_filter_applied": false,
      "q8_pending": true
    }
  }
}
```

**空结果示例（无候选学生，200 而非 404/422）**：

```json
{
  "code": "OK", "message": "success", "trace_id": "3c4d5e6f708192a3b4c5d6e7f8091a2",
  "data": {
    "job": {"job_id": "job_5a1c9e3b7d2f4086", "company_name": "某科技有限公司", "position_name": "AI 算法实习生", "internship_period": null},
    "required_skills": ["Python", "PyTorch"],
    "items": [], "total": 0, "returned": 0,
    "algorithm": {"name": "skill_intersection_plus_level_v1", "formula": "0.6*len(matched)/len(required) + 0.4*sum(level)/(4*len(required))", "provider": "mock", "period_filter_applied": false, "q8_pending": true}
  }
}
```

**失败返回示例（403 角色不允）**：

```json
{"code": "E_FORBIDDEN", "message": "当前角色无推荐查询权限（范围待 Q6 确认）", "trace_id": "4d5e6f708192a3b4c5d6e7f8091a2b3", "data": {}}
```

**失败返回示例（404 岗位不存在）**：

```json
{"code": "E_JOB_NOT_FOUND", "message": "岗位不存在", "trace_id": "5e6f708192a3b4c5d6e7f8091a2b3c4", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：已注册并登录、令牌角色在 `RECOMMEND_ALLOWED_ROLES`（默认 `teacher`）；岗位已由二/2 录入；服务通过 `load_settings()` fail-closed 校验。
- **调用顺序**：注册 → 登录（老师）→（学生经 `PUT /api/v1/profile/skills` 完成自评并设置 `export_authorized`）→ 本接口 → `POST /custom-resume` 预览单份 → `POST /download` 批量打包。
- **幂等与防重**：纯读接口，重复调用结果一致（除非期间自评/岗位数据变化），不产生副作用、不写 usage_event。
- **频率/额度限制**：本期无独立限流；`limit` 上限 50。
- **状态流转**：无状态；候选来自 `users.json` 中角色 `student` 的账号，自评数据缺失时按「无技能」参与（仍列入，便于展示缺项清单）。
- **边界场景**：无学生 → `items=[]` / `total=0`；`required_skills=[]` → 所有候选 `match_score=0`；`min_match_score` 过滤后为空 → 空结果；`require_period_match=true` 且时间不可解析 → 对应候选被剔除；`student_ids` 传入不存在的 ID → 忽略；服务重启后数据从 JSON 恢复；数据文件损坏 → 服务启动失败（fail-closed）。
- **越权防护**：不接受 `user_id` / `actor_role` 客户端字段；角色校验在 `require()` 依赖与业务层各做一次。
- **前端处理建议**：403 说明角色范围待 Q6 确认；404 返回岗位列表；空结果展示「暂无匹配学生」并提示完善自评；`q8_pending=true` 时不要把 `match_score` 当作最终录用结论。
- **错误契约**：401 / 403 / 404 / 422 / 500，业务码与前端建议见 §0.1。

---

## 2. 针对企业生成定制简历 `POST /api/v1/recommendations/custom-resume`

**基本信息**：为「指定学生 + 指定岗位」生成一份定制简历（HTML + 页数估算），复用二/5 的固定 A4 模板与内容长度约束。完整 URL `POST /api/v1/recommendations/custom-resume`；**需要登录**；所需权限 `recommend:read`；所需角色：默认 `teacher`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <payload>.<sig>"` | 缺失 |
| `job_id` | body | string | 是 | 无 | `^job_[0-9a-f]{16}$`，必须存在 | 目标岗位（决定标题与技能排序） | `"job_5a1c9e3b7d2f4086"` | 不存在 → 404 |
| `student_id` | body | string | 是 | 无 | `^usr_[0-9a-f]{16}$`，必须存在且角色 `student` | 被推荐学生 | `"usr_3f8a1c2d4b5e6f70"` | 不存在 → 404 |

**互斥/依赖**：两字段必须同时存在；不接受客户端传入简历正文、`export_authorized` 或 `match_score`（一律由服务端推导）。

### 请求体示例

```json
{"job_id": "job_5a1c9e3b7d2f4086", "student_id": "usr_3f8a1c2d4b5e6f70"}
```

**非法示例（触发 422）**：

```json
{"job_id": "bad", "student_id": 123}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.resume` | object | 是 | 不会为 null | 定制简历数据结构（与二/5 `validate_resume_payload` 同构） | 见下 |
| `data.resume.title` | string | 是 | 不会为空 | `{display_name} - {position_name}（{company_name}定制）` | `"李同学 - AI 算法实习生（某科技有限公司定制）"` |
| `data.resume.summary` | string | 是 | 不会为空 | 依据自评技能与岗位要求生成的一句话概述（模板化，不编造经历） | `"具备 Python、SQL 等技能，与目标岗位要求匹配 2/3 项。"` |
| `data.resume.skills` | array[string] | 是 | `[]` = 无自评技能 | 技能列表：**匹配岗位要求的技能前置**，其余按原名排序 | `["Python", "SQL", "Git"]` |
| `data.resume.projects` | array[object] | 是 | `[]` = 学生无简历数据 | 取自该学生最新简历的项目经历（无简历则空） | 见下 |
| `data.resume.projects[].title` | string | 是 | — | 项目名称 | `"AI 面试系统"` |
| `data.resume.projects[].description` | string | 是 | `""` = 无描述 | 项目描述 | `"负责后端接口与模型接入"` |
| `data.resume.education` | string | 是 | `""` = 未提供 | 取自该学生最新简历的教育经历 | `"中国计量大学 人工智能专业"` |
| `data.html` | string | 是 | 不会为空 | 固定 A4 模板渲染结果（复用二/5 `render_html()`，已 `html.escape`） | `"<!DOCTYPE html>..."` |
| `data.estimated_pages` | number | 是 | ≥0 | 渲染前页数估算（复用二/5 `estimate_pages()`） | `1.05` |
| `data.template` | string | 是 | 不会为空 | 模板标识 | `"fixed_a4_single_page_v1"` |
| `data.match` | object | 是 | 不会为 null | 该生对该岗位的匹配明细 | 见下 |
| `data.match.match_score` | number | 是 | 0–1 | 与 §1 同公式 | `0.62` |
| `data.match.matched_skills` | array[object] | 是 | `[]` | 命中技能与熟练度 | `[{"name":"Python","level":3}]` |
| `data.match.missing_skills` | array[string] | 是 | `[]` | 缺项清单 | `["PyTorch"]` |
| `data.match.export_authorized` | boolean | 是 | `false` | 该生是否允许导出（默认 false） | `false` |
| `data.source` | object | 是 | 不会为 null | 数据来源说明（不编造） | 见下 |
| `data.source.skills_from` | string(enum) | 是 | — | `profile` / `resume` / `none` | `"profile"` |
| `data.source.projects_from` | string(enum) | 是 | — | `resume` / `none` | `"resume"` |

> 定制简历**不落库**（不写入 `resumes.json`），仅为本次响应的渲染结果；如需 PDF，走二/5 `POST /api/v1/resumes/{id}/pdf`（针对学生本人简历）。批量下载（§3）内部复用本逻辑生成 zip 内每份 HTML。

### 成功返回示例（200，节选）

```json
{
  "code": "OK", "message": "success",
  "trace_id": "6f708192a3b4c5d6e7f8091a2b3c4d5",
  "data": {
    "resume": {
      "title": "李同学 - AI 算法实习生（某科技有限公司定制）",
      "summary": "具备 Python、SQL 等技能，与目标岗位要求匹配 2/3 项。",
      "skills": ["Python", "SQL", "Git"],
      "projects": [{"title": "AI 面试系统", "description": "负责后端接口与模型接入"}],
      "education": "中国计量大学 人工智能专业"
    },
    "html": "<!DOCTYPE html>...(略)...",
    "estimated_pages": 1.05,
    "template": "fixed_a4_single_page_v1",
    "match": {"match_score": 0.62, "matched_skills": [{"name": "Python", "level": 3}, {"name": "SQL", "level": 2}], "missing_skills": ["PyTorch"], "export_authorized": false},
    "source": {"skills_from": "profile", "projects_from": "resume"}
  }
}
```

**失败返回示例（403 / 404）**：与 §1 同构，业务码分别 `E_FORBIDDEN` / `E_JOB_NOT_FOUND`；`student_id` 不存在返回 404 `E_JOB_NOT_FOUND` 同构响应、`message="学生不存在"`（不新增码，避免码表膨胀，见 §0.1 说明）。

### 使用方法与业务规则

- **前置条件**：同 §1；学生账号存在且角色 `student`。
- **调用顺序**：先 `POST /query` 得到候选，再对单个 `student_id` 调用本接口预览，批量场景直接走 `POST /download`。
- **幂等与防重**：纯读接口，不落库、不写 usage_event；重复调用结果一致（除非期间数据变化）。
- **频率/额度限制**：本期无独立限流。
- **状态流转**：无状态。
- **边界场景**：学生无自评 → `skills=[]`、`summary` 标注「暂无自评技能」、`match_score=0`；学生无简历 → `projects=[]`、`education=""`、`projects_from=none`；岗位无关键词 → `required_skills=[]`，所有技能按原名排序；内容过长导致 `estimated_pages > 1.5` 时，服务端按二/5 的 `MAX_PAGE_LIMIT` 截断项目描述后重新估算，并在 `data.source` 标注 `truncated=true`（不返回超过 1.5 页的简历）。
- **数据真实性**：`summary` 为模板化文字，只陈述已有自评技能与匹配数量，**不编造项目经历、成绩或实习经历**。
- **错误契约**：401 / 403 / 404 / 422 / 500；见 §0.1。

---

## 3. 批量下载定制简历 `POST /api/v1/recommendations/download`

**基本信息**：按「岗位 + 学生名单」逐份校验导出授权后，生成定制简历并打包为 zip，同时写一条 `usage_event` 留痕。完整 URL `POST /api/v1/recommendations/download`；**需要登录**；所需权限 `recommend:download`；所需角色：默认 `teacher`（企业下载方待 Q6 确认）；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证；触发者身份从此令牌推导 | `"Bearer <payload>.<sig>"` | 缺失 |
| `job_id` | body | string | 是 | 无 | `^job_[0-9a-f]{16}$`，必须存在 | 目标岗位 | `"job_5a1c9e3b7d2f4086"` | 不存在 → 404 |
| `student_ids` | body | array[string] | 是 | 无 | 非空数组、每项 `^usr_[0-9a-f]{16}$`、**去重后不超过 50**（上限由 `RECOMMEND_DOWNLOAD_LIMIT` 配置） | 待下载学生 ID 列表 | `["usr_3f8a1c2d4b5e6f70"]` | `[]`、51 项（422 `E_TOO_MANY_STUDENTS`）、含非字符串 |

**互斥/依赖**：`student_ids` 去重后参与校验与下载；不接受客户端传入 `actor_user_id` / `actor_role` / `export_authorized`（一律由令牌与自评数据推导）。

### 请求体示例

```json
{"job_id": "job_5a1c9e3b7d2f4086", "student_ids": ["usr_3f8a1c2d4b5e6f70", "usr_9b8c7d6e5f4a3b2c1"]}
```

**非法示例（触发 422 `E_TOO_MANY_STUDENTS`）**：

```json
{"job_id": "job_5a1c9e3b7d2f4086", "student_ids": ["usr_0000000000000001", "...共 51 项..."]}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.filename` | string | 是 | 不会为空 | zip 文件名 | `"resumes_job_5a1c9e3b_20261108.zip"` |
| `data.content_base64` | string | 是 | 不会为空 | zip 字节的 Base64 编码（标准库 `zipfile`） | `"UEsDBBQ..."` |
| `data.bytes` | integer | 是 | >0 | zip 字节数 | `4096` |
| `data.included_count` | integer | 是 | `0` = 无一份可下载 | **实际下载**份数 | `2` |
| `data.excluded_student_ids` | array[string] | 是 | `[]` = 无排除 | 因未授权 / 不存在被排除的学生 ID | `["usr_..."]` |
| `data.included_student_ids` | array[string] | 是 | `[]` | 实际打包的学生 ID | `["usr_..."]` |
| `data.files` | array[string] | 是 | 至少含 `manifest.json` | zip 内文件名清单 | `["manifest.json", "resume_usr_3f8a.txt"]` |
| `data.usage_event` | object | 是 | 不会为 null | 本次留痕事件（字段见 §0.5） | 见下 |
| `data.usage_event.event_id` | string | 是 | 不会为空 | 事件 ID | `"evt_1a2b3c4d5e6f7081"` |
| `data.usage_event.event_type` | string | 是 | — | 恒为 `resume_batch_download` | `"resume_batch_download"` |
| `data.usage_event.actor_user_id` | string | 是 | 不会为空 | 触发者 ID（来自令牌） | `"usr_..."` |
| `data.usage_event.actor_role` | string | 是 | — | 触发者角色 | `"teacher"` |
| `data.usage_event.job_id` | string | 是 | — | 目标岗位 | `"job_..."` |
| `data.usage_event.student_ids` | array[string] | 是 | `[]` | 实际下载的学生 ID | `["usr_..."]` |
| `data.usage_event.count` | integer | 是 | `0` | 实际份数 | `2` |
| `data.usage_event.excluded_student_ids` | array[string] | 是 | `[]` | 排除名单 | `[]` |
| `data.usage_event.created_at` | integer | 是 | 不会为 0 | Unix 秒 | `1730000000` |

> zip 内每份为「定制简历 HTML 文件」（复用 §2 的渲染结果，文件名 `resume_<user_id>.html`），另含 `manifest.json`（岗位摘要、生成时间、触发者角色、包含/排除名单、份数、`algorithm.q8_pending=true` 提示）。**不写入真实 PDF**（真实 PDF 导出见二/5 单份接口），避免批量渲染引入外部依赖与长耗时。
> 响应不含密码、令牌、密钥；日志不打印学生名单、简历正文或 zip 内容。

### 成功返回示例（200，节选）

```json
{
  "code": "OK", "message": "success",
  "trace_id": "708192a3b4c5d6e7f8091a2b3c4d5e6",
  "data": {
    "filename": "resumes_job_5a1c9e3b_20261108.zip",
    "content_base64": "UEsDBBQAAAAI...(略)...",
    "bytes": 4096,
    "included_count": 2,
    "excluded_student_ids": ["usr_deadbeefdeadbeef"],
    "included_student_ids": ["usr_3f8a1c2d4b5e6f70", "usr_9b8c7d6e5f4a3b2c1"],
    "files": ["manifest.json", "resume_usr_3f8a1c2d4b5e6f70.html", "resume_usr_9b8c7d6e5f4a3b2c1.html"],
    "usage_event": {
      "event_id": "evt_1a2b3c4d5e6f7081", "event_type": "resume_batch_download",
      "actor_user_id": "usr_aaaaaaaaaaaaaaaa", "actor_role": "teacher",
      "job_id": "job_5a1c9e3b7d2f4086",
      "student_ids": ["usr_3f8a1c2d4b5e6f70", "usr_9b8c7d6e5f4a3b2c1"],
      "count": 2,
      "excluded_student_ids": ["usr_deadbeefdeadbeef"],
      "created_at": 1730000000
    }
  }
}
```

**失败返回示例（422 超上限）**：

```json
{"code": "E_TOO_MANY_STUDENTS", "message": "单个下载包最多 50 人，当前 51 人", "trace_id": "8192a3b4c5d6e7f8091a2b3c4d5e6f70", "data": {}}
```

**失败返回示例（422 全部未授权）**：

```json
{"code": "E_NO_AUTHORIZED_STUDENT", "message": "名单中无已授权导出的学生，请先在自评中开启 export_authorized", "trace_id": "92a3b4c5d6e7f8091a2b3c4d5e6f7081", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：同 §1；`student_ids` 中至少一名学生的自评数据 `export_authorized=true`。
- **调用顺序**：`POST /query` 选人 →（可选）`POST /custom-resume` 预览 → 本接口打包。
- **幂等与防重**：**非幂等**。每次成功调用都写一条新的 `usage_event`（`event_id` 唯一）；重复提交会产生多条留痕，但 zip 内容一致。前端应防重复点击。
- **频率/额度限制**：单次 `student_ids` 去重后 ≤ 50（默认，可由 `RECOMMEND_DOWNLOAD_LIMIT` 调整）；本期无时间窗限流。
- **状态流转**：无状态；授权状态由学生随时在 `PUT /api/v1/profile/skills` 更新，下载时**逐份实时校验**。
- **边界场景**：
  - 未授权学生 → **排除**，列入 `excluded_student_ids`，不打包、不计入 `count`；
  - 不存在的 `student_ids` → 同样排除；
  - 全部未授权 / 全部不存在 → 422 `E_NO_AUTHORIZED_STUDENT`，**不写 usage_event**；
  - 超过 50 → 422 `E_TOO_MANY_STUDENTS`，不写 usage_event；
  - 服务重启后 `usage_events.json` 可读回，事件不丢失；数据文件损坏 → 启动失败（fail-closed）。
- **资源归属与授权**：老师代操作时也只能下载**已明确授权**的学生简历；企业下载方独立账号待 Q6 确认，本期不开放。
- **前端处理建议**：解压后逐份核对 `manifest.json`；422 时按 `excluded_student_ids` 提示补充授权或拆包；`q8_pending=true` 时不要把下载包当作最终录用材料。
- **错误契约**：401 / 403 / 404 / 422（含 `E_TOO_MANY_STUDENTS` / `E_NO_AUTHORIZED_STUDENT`）/ 500；见 §0.1。

---

## 4. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 角色范围 | 资源归属 | 幂等 | 限流 | 写 usage_event |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `POST /recommendations/query` | 是 | `recommend:read` | `teacher`（可配置，Q6 待确认） | 只读全部学生自评技能，不接受客户端指定操作者 | 是 | `limit ≤ 50` | 否 |
| `POST /recommendations/custom-resume` | 是 | `recommend:read` | 同上 | 按 `student_id` 读取单个学生数据，不落库 | 是 | 本期无 | 否 |
| `POST /recommendations/download` | 是 | `recommend:download` | 同上（企业待 Q6） | 逐份校验 `export_authorized`，触发者取自令牌 | **否** | 单包 ≤ 50 人 | **是** |

## 5. 兼容性（2.1.1 第 8 条）

- v1 首发，无旧客户端；统一信封与 `docs/api/auth.md` 一致。
- 二/4 自评新增 `export_authorized`（默认 false）与 `available_period`（默认 null）为**向后兼容的可选字段**：旧请求体不带这两个字段时行为不变（`export_authorized=false`），旧响应消费方忽略新增字段即可；无字段废弃、无迁移。
- Q6 确认后若新增「企业下载方」角色，属**权限行为变更**，须按 2.2.1 增加「变更记录」小节并通知前端。
- Q8 确认后若「时间要求」定义变化，`period_matched` 语义与 `require_period_match` 默认值可能调整，属可能破坏性变更，须提供迁移说明。
- 匹配度公式若调整，`algorithm.name` 必须升版（如 `..._v2`），便于前端与验收记录区分口径。

## 6. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义（§1 / §2 / §3）
- [x] 有完整请求体示例（三个接口均含 URL/Headers/Body 示例）
- [x] 有返回参数表，每个字段都写了业务含义，`data.items[]` / `data.resume` / `data.usage_event` 嵌套结构已逐一展开
- [x] 有成功返回示例（含 §1 空结果 `items: []` 示例、`data` 各层示例）
- [x] 每个接口都有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议（§0.1）+ 每接口错误契约
- [x] 至少一个非法参数示例（§1 `job_not_exist_format` + `limit=51`、§2 非法 ID、§3 超 50 人）
- [x] 有状态与权限汇总（§4）与兼容性说明（§5）
