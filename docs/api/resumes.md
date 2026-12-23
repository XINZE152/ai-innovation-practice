# 二/5 AI 简历接口契约

> 任务标识：`D3-01`（首版）｜`RESUME-UI-01`（2026-12-21 结构化字段与魔方风格模板，见 §9 变更记录）｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/5（Page 1，P014）「根据同学已经掌握的技能和项目经历，AI 自动生成简历，可供同学编辑。要求简历整洁规范，一般不超过 A4 纸 1 页，最多 1.5 页」
>
> **范围标注**：**「整洁规范」可测判据依赖 T-02（Q8）书面确认**。当前实现只保证「**固定 A4 单页模板 + 页数实测 ≤1.5 页**」两项可核查事实，**不声称满足尚未定义的规范性判据**；Q8 确认后按 2.2.1 走变更记录。
> **PDF 引擎**：`Playwright + Chromium`（`docs/决策记录.md` §8.2，二选一已定）。WeasyPrint 在本机因缺 GTK 原生库（`libgobject-2.0-0`）无法加载，故否决。
> **AI 生成口径**：本期「AI 自动生成」由前端/调用方把二/4 自评与项目经历组装成本契约的 `skills` / `projects` 字段提交；服务端负责校验、模板渲染与页数实测。LLM 生成文案仍走 `MockProvider`（决策记录 §7.2），`LLM_API_KEY` 未填真实值。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/resumes` |
| Content-Type | 请求 / 响应 `application/json; charset=utf-8`；PDF 以 base64 字段返回，不是 `application/pdf` 二进制流 |
| 统一响应信封 | 与 `docs/api/auth.md` §0 一致：`{"code","message","trace_id","data"}` |
| 认证方式 | `Authorization: Bearer <access_token>`；**全部接口需登录** |
| 权限模型 | `require(perm)`（3.3）：写 `resume:write:self`、读 `resume:read:self`；业务层按 `user_id` 做纵深归属校验 |
| 存储 | JSON 文件持久化 `backend/.data/resumes.json`，不建数据库 |
| 页数上限 | **1.5 页**（A4）；渲染前估算 >1.5 返回 422，PDF 导出后实测 >1.5 亦返回 422 |
| 兼容性 | v1 首发；新增字段向后兼容，按 2.2.1 记录变更 |

**错误码表**：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 / 201 | `OK` | 成功 | 读取 `data` |
| 401 | `E_UNAUTHORIZED` | 未登录 / 令牌无效或过期 | 清除令牌并跳转登录 |
| 403 | `E_FORBIDDEN` | 操作他人简历 | 提示无权限 |
| 404 | `E_RESUME_NOT_FOUND` | `resume_id` 不存在 | 刷新列表 |
| 422 | `E_INVALID_PARAM` | 类型 / 长度 / 数量 / 控制字符 / 重复技能不合法 | 展示 `message` |
| 422 | `E_RESUME_TOO_LONG` | 估算或实测页数 > 1.5 | 精简简介 / 项目描述后重试 |
| 503 | `E_PDF_ENGINE_UNAVAILABLE` | Playwright / Chromium 未就绪（本期已装好，仅作故障兜底） | 上报 `trace_id`，稍后重试 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id` |

错误响应示例：

```json
{"code": "E_RESUME_TOO_LONG", "message": "内容预计 1.62 页，超过 A4 1.5 页上限，请精简", "trace_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "data": {}}
```

---

## 1. 创建简历 `POST /api/v1/resumes`

**基本信息**：创建一份简历（服务端校验 + 固定模板页数估算）；完整 URL `POST /api/v1/resumes`；**需要登录**；权限 `resume:write:self`；成功状态码 **201**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `title` | body | string | 是 | 无 | 去空白后 1–80；无控制字符 | 简历标题 | `"张三 - AI 算法实习生"` | `""`、81 字符 |
| `summary` | body | string | 是 | 无 | 1–400；允许换行 | 个人简介 | `"熟悉 Python 与大模型应用开发"` | `""`、401 字符 |
| `skills` | body | array[string] | 是 | 无 | 长度 0–20；每项 1–64；大小写不敏感去重 | 技能列表（可由二/4 自评带入） | `["Python","PyTorch"]` | 21 项、`[""]` |
| `projects` | body | array[object] | 否 | `[]` | 长度 0–8；元素为对象 | 项目经历 | 见下 | `"not-array"` |
| `projects[].title` | body | string | 是 | 无 | 1–80 | 项目名称 | `"AI 面试系统"` | `""` |
| `projects[].description` | body | string | 否 | `""` | ≤300；允许换行 | 项目描述 | `"负责后端与模型接入"` | 301 字符 |
| `education` | body | string | 否 | `""` | ≤120 | 教育经历（旧字段，兼容） | `"中国计量大学 人工智能"` | 121 字符 |
| `name` | body | string | 否 | `""` | ≤40 | 姓名（模板大标题；缺省用 `title`） | `"张新洋"` | 41 字符 |
| `phone` | body | string | 否 | `""` | ≤40 | 联系电话 | `"13800000000"` | 41 字符 |
| `email` | body | string | 否 | `""` | ≤120 | 邮箱 | `"a@example.com"` | 121 字符 |
| `github` | body | string | 否 | `""` | ≤200 | GitHub / 个人主页 | `"https://github.com/x"` | 201 字符 |
| `photo` | body | string | 否 | `""` | data URL：`image/png|jpeg|webp`；base64 解码后 ≤2MB；校验魔数 | 头像（仅存本地 JSON，不进日志/审计） | `"data:image/png;base64,iVBOR..."` | `data:image/svg+xml;base64,...`、>2MB |
| `theme` | body | string | 否 | `"blue"` | 枚举 `blue/teal/purple/amber/rose/gray` | 主题色（影响预览与 PDF） | `"teal"` | `"neon"` |
| `education_items` | body | array[object] | 否 | `[]` | 长度 0–6；元素为对象 | 结构化教育经历 | 见下 | `"not-array"`、7 项 |
| `education_items[].school` | body | string | 是 | 无 | 1–80 | 学校名称 | `"中国计量大学"` | `""` |
| `education_items[].degree` | body | string | 否 | `""` | ≤40 | 学历 | `"本科"` | 41 字符 |
| `education_items[].major` | body | string | 否 | `""` | ≤60 | 专业 | `"人工智能"` | 61 字符 |
| `education_items[].period` | body | string | 否 | `""` | ≤60 | 起止时间 | `"2023/09-至今"` | 61 字符 |
| `education_items[].description` | body | string | 否 | `""` | ≤300 | 学校简介 / 主干课程 | `"主干课程：Python 程序设计"` | 301 字符 |
| `internships` | body | array[object] | 否 | `[]` | 长度 0–8；元素为对象 | 实习经历 | 见下 | `"not-array"`、9 项 |
| `internships[].company` | body | string | 是 | 无 | 1–80 | 公司名称 | `"杭州云栖智能科技"` | `""` |
| `internships[].role` | body | string | 否 | `""` | ≤60 | 岗位名称 | `"后端开发实习生"` | 61 字符 |
| `internships[].period` | body | string | 否 | `""` | ≤60 | 起止时间 | `"2026/03-2026/06"` | 61 字符 |
| `internships[].description` | body | string | 否 | `""` | ≤600 | 实习描述 | `"参与接口开发与单元测试"` | 601 字符 |
| `projects[].period` | body | string | 否 | `""` | ≤60 | 项目时间 | `"2026/03-2026/06"` | 61 字符 |
| `self_review` | body | string | 否 | `""` | ≤600 | 自我评价 | `"学习能力强，具备文档习惯"` | 601 字符 |

**互斥/依赖**：`title` / `summary` / `skills` 必填；`skills` 与 `projects` 内容合计受 1.5 页上限约束；不接受 `user_id` / `resume_id`（服务端生成）；`education_items` 与 `internships` 均为**可选**，旧记录读取时给默认值、渲染降级到 `education` 字符串（无数据迁移）。

### 请求体示例

```http
POST /api/v1/resumes HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8
Authorization: Bearer <payload_b64url>.<sig_b64url>

{
  "title": "张三 - AI 算法实习生",
  "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 检索增强生成项目，具备数据处理与团队协作经验。",
  "skills": ["Python", "PyTorch", "RAG", "SQL", "团队协作"],
  "projects": [
    {"title": "AI 面试系统", "description": "负责后端接口与模型接入，完成问题分层与状态流转。"},
    {"title": "课程知识库问答", "description": "实现文档切分与检索，验证回答命中率。"}
  ],
  "education": "中国计量大学 人工智能专业"
}
```

**非法示例一（422 缺字段）**：

```json
{"title": "", "summary": "x", "skills": []}
```

**非法示例二（422 页数超限）**：

```json
{"title": "超长简历", "summary": "（此处为 400 字简介）", "skills": ["1","2","3"], "projects": [{"title":"项目","description":"（此处为 300 字描述，重复 8 次）"}]}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.estimated_pages` | number | 是 | 不会为 0 | — | 渲染前的保守页数估算（纯标准库行数模型），**不是 PDF 实测值** | `0.33` |
| `data.resume` | object | 是 | 不会为 null | — | 简历数据 | 见下 |
| `data.resume.resume_id` | string | 是 | 不会为空 | — | `res_` + 16 位十六进制 | `"res_5a1c9e3b7d2f4086"` |
| `data.resume.user_id` | string | 是 | 不会为空 | — | 归属用户，来自令牌 | `"usr_3f8a1c2d4b5e6f70"` |
| `data.resume.title` | string | 是 | 不会为空 | — | 简历标题 | `"张三 - AI 算法实习生"` |
| `data.resume.summary` | string | 是 | 不会为空 | — | 个人简介 | 见请求示例 |
| `data.resume.skills` | array[string] | 是 | `[]` = 无技能 | — | 技能列表 | `["Python","PyTorch"]` |
| `data.resume.projects` | array[object] | 是 | `[]` = 无项目 | — | 项目经历 | 见下 |
| `data.resume.projects[].title` | string | 是 | 不会为空 | — | 项目名称 | `"AI 面试系统"` |
| `data.resume.projects[].description` | string | 是 | `""` = 未填写 | — | 项目描述 | `"负责后端接口"` |
| `data.resume.education` | string | 是 | `""` = 未填写 | — | 教育经历 | `"中国计量大学"` |
| `data.resume.created_at` | integer | 是 | 不会为 0 | — | 创建时间，Unix 秒 | `1730000000` |
| `data.resume.updated_at` | integer | 是 | 不会为 0 | — | 更新时间，Unix 秒 | `1730000000` |

### 成功返回示例（201）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "b2c3d4e5f60718293a4b5c6d7e8f90a1",
  "data": {
    "estimated_pages": 0.33,
    "resume": {
      "resume_id": "res_5a1c9e3b7d2f4086",
      "user_id": "usr_3f8a1c2d4b5e6f70",
      "title": "张三 - AI 算法实习生",
      "summary": "熟悉 Python 与大模型应用开发，参与过课程级 RAG 项目。",
      "skills": ["Python", "PyTorch", "RAG", "SQL", "团队协作"],
      "projects": [{"title": "AI 面试系统", "description": "负责后端接口与模型接入。"}],
      "education": "中国计量大学 人工智能专业",
      "created_at": 1730000000,
      "updated_at": 1730000000
    }
  }
}
```

### 使用方法与业务规则

- **前置条件**：已注册登录；服务通过 fail-closed 校验。
- **调用顺序**：注册 → 登录 →（可选 `PUT /api/v1/profile/skills` 取自评）→ 本接口 → `POST /{resume_id}/pdf` 导出。
- **幂等与防重**：**非幂等**，每次调用新建简历并生成新 `resume_id`；不使用 `Idempotency-Key`；编辑请用 `PUT /{resume_id}`。
- **频率/额度限制**：本期无独立限流；字段上限见请求参数表。
- **状态流转**：无状态机；`created_at` 不变、`updated_at` 随编辑更新。
- **边界场景**：`skills=[]` / `projects=[]` 合法；页数估算 >1.5 → 422 `E_RESUME_TOO_LONG`；服务重启后从 `resumes.json` 恢复。
- **前端处理建议**：先本地估算长度再提交；422 提示精简内容。
- **错误契约**：401 / 422 / 500，见 §0。
- **状态和权限补充**：归属由令牌决定；无删除接口；并发创建由仓库锁保证 ID 不冲突。

---

## 2. 编辑简历 `PUT /api/v1/resumes/{resume_id}`

**基本信息**：覆盖式更新本人简历；完整 URL `PUT /api/v1/resumes/{resume_id}`；**需要登录**；权限 `resume:write:self`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `resume_id` | path | string | 是 | 无 | 形如 `res_[0-9a-f]{16}` | 目标简历 ID | `"res_5a1c9e3b7d2f4086"` | `"abc"` |
| 请求体 | body | object | 是 | 无 | **与 §1 请求体字段及校验完全一致** | 新的简历内容 | 见 §1 | 同 §1 |

> **无请求体不允许**：本接口必须带完整简历对象（覆盖式，不做局部 PATCH）。非法示例：`PUT /api/v1/resumes/res_5a1c9e3b7d2f4086` 且 Body 为 `{}` → 422。

### 请求示例

```http
PUT /api/v1/resumes/res_5a1c9e3b7d2f4086 HTTP/1.1
Content-Type: application/json; charset=utf-8
Authorization: Bearer <token>

{"title": "张三 - AI 算法实习生（更新）", "summary": "熟悉 Python 与大模型应用开发。", "skills": ["Python", "RAG"], "projects": [], "education": "中国计量大学"}
```

### 返回参数表

与 §1 返回参数表**完全一致**（`data.estimated_pages`、`data.resume` 及其全部嵌套字段）。

### 成功 / 失败示例

成功（200）：结构与 §1 成功示例相同，`updated_at` 大于 `created_at`。

```json
{"code": "E_RESUME_NOT_FOUND", "message": "简历不存在", "trace_id": "c3d4e5f60718293a4b5c6d7e8f90a1b2", "data": {}}
```

```json
{"code": "E_FORBIDDEN", "message": "无权修改他人简历", "trace_id": "d4e5f60718293a4b5c6d7e8f90a1b2c3", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌；目标简历存在且属于本人。
- **调用顺序**：先 `POST /resumes` 或 `GET /{resume_id}` 拿到 ID。
- **幂等与防重**：覆盖式，重复提交相同内容返回同一结果（`updated_at` 变化）。
- **频率/额度限制**：无。
- **状态流转**：`created_at` 保留，不产生新 ID。
- **边界场景**：他人简历 → 403；不存在 → 404；内容超过 1.5 页 → 422；空对象 → 422。
- **前端处理建议**：编辑前先 `GET` 回填，避免误清空。
- **错误契约**：401 / 403 / 404 / 422 / 500。
- **状态和权限补充**：归属校验在业务层；并发写最后一次生效。

---

## 3. 查询简历 `GET /api/v1/resumes/{resume_id}`

**基本信息**：读取本人简历；完整 URL `GET /api/v1/resumes/{resume_id}`；**需要登录**；权限 `resume:read:self`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `resume_id` | path | string | 是 | 无 | `res_[0-9a-f]{16}` | 目标简历 ID | `"res_5a1c9e3b7d2f4086"` | `"res_NOTFOUND"` |

> **无请求体**。非法示例：不带 `Authorization` 调用 → 401。

### 返回参数表

与 §1 返回参数表完全一致，含 `data.estimated_pages` 与 `data.resume` 全部嵌套字段。

### 成功 / 失败示例

成功（200）：结构同 §1。无数据场景不适用（不存在返回 404，`data` 为 `{}`）。

```json
{"code": "E_UNAUTHORIZED", "message": "缺少访问令牌", "trace_id": "e5f60718293a4b5c6d7e8f90a1b2c3d4", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌且简历属于本人。
- **调用顺序**：可在创建后立即调用。
- **幂等与防重**：纯读接口。
- **频率/额度限制**：无。
- **状态流转**：无。
- **边界场景**：他人简历 → 403；不存在 → 404。
- **前端处理建议**：404 时回到列表页。
- **错误契约**：401 / 403 / 404 / 500。
- **状态和权限补充**：只读，资源归属按 `user_id` 校验。

---

## 4. 模板渲染 `GET /api/v1/resumes/{resume_id}/html`

**基本信息**：返回固定 A4 单页模板渲染后的 HTML（纯标准库，不触发 PDF 引擎）；完整 URL `GET /api/v1/resumes/{resume_id}/html`；**需要登录**；权限 `resume:read:self`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `resume_id` | path | string | 是 | 无 | `res_[0-9a-f]{16}` | 目标简历 ID | `"res_5a1c9e3b7d2f4086"` | `"abc"` |

> **无请求体**。非法示例：不存在的 `resume_id` → 404。

### 返回参数表

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.resume_id` | string | 是 | 不会为空 | 简历 ID | `"res_5a1c9e3b7d2f4086"` |
| `data.html` | string | 是 | 不会为空 | 完整 HTML 文档（含 `<style>@page { size: A4 }`） | `"<!DOCTYPE html>..."` |
| `data.estimated_pages` | number | 是 | 不会为 0 | 渲染前估算页数 | `0.33` |
| `data.template` | string | 是 | 不会为空 | 模板版本标识 | `"fixed_a4_single_page_v1"` |

### 成功返回示例（200）

```json
{"code": "OK", "message": "success", "trace_id": "f60718293a4b5c6d7e8f90a1b2c3d4e5", "data": {"resume_id": "res_5a1c9e3b7d2f4086", "html": "<!DOCTYPE html><html lang=\"zh-CN\">...", "estimated_pages": 0.33, "template": "fixed_a4_single_page_v1"}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌且简历属于本人。
- **调用顺序**：创建简历后调用；可作为 PDF 导出的预览输入。
- **幂等与防重**：纯读，同一简历返回同一 HTML。
- **频率/额度限制**：无（HTML 字段随内容长度增长，最大约 20 KB）。
- **状态流转**：无。
- **边界场景**：HTML 内容已做 `html.escape` 转义，前端展示时避免二次注入；特殊字符不破坏模板。
- **前端处理建议**：预览用 iframe `srcdoc`，不要直接 `innerHTML` 到宿主页。
- **错误契约**：401 / 403 / 404 / 500。
- **状态和权限补充**：只读；HTML 由服务端固定模板生成，不接受客户端自定义 CSS。

---

## 5. PDF 导出 `POST /api/v1/resumes/{resume_id}/pdf`

**基本信息**：用 Playwright + Chromium 把固定模板渲染为 A4 PDF，并从真实 PDF 字节实测页数；完整 URL `POST /api/v1/resumes/{resume_id}/pdf`；**需要登录**；权限 `resume:read:self`；成功状态码 **200**。

> **实测口径**：`pdf_pages` 来自对生成的 PDF 字节数 `/Type /Page` 对象，不是估算值；实测 >1.5 页返回 422 `E_RESUME_TOO_LONG`。**Playwright 与 Chromium 已在本轮真实装好并跑通**（`docs/测试与证据登记.md` §9）。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `resume_id` | path | string | 是 | 无 | `res_[0-9a-f]{16}` | 目标简历 ID | `"res_5a1c9e3b7d2f4086"` | `"abc"` |

> **无请求体**。非法示例：不存在的 `resume_id` → 404。

### 返回参数表

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `data.resume_id` | string | 是 | 不会为空 | 简历 ID | `"res_5a1c9e3b7d2f4086"` |
| `data.template` | string | 是 | 不会为空 | 模板版本 | `"fixed_a4_single_page_v1"` |
| `data.pdf_pages` | integer | 是 | 不会为 0 | **PDF 实测页数** | `1` |
| `data.page_limit` | number | 是 | 不会为 0 | 页数上限（A4） | `1.5` |
| `data.bytes` | integer | 是 | 不会为 0 | PDF 字节数 | `36242` |
| `data.content_base64` | string | 是 | 不会为空 | PDF 内容的 Base64 编码 | `"JVBERi0xLjQK..."` |
| `data.engine` | string | 是 | 不会为空 | PDF 引擎 | `"playwright"` |

### 成功返回示例（200，节选）

```json
{"code": "OK", "message": "success", "trace_id": "708192a3b4c5d6e7f8091a2b3c4d5e6f", "data": {"resume_id": "res_5a1c9e3b7d2f4086", "template": "fixed_a4_single_page_v1", "pdf_pages": 1, "page_limit": 1.5, "bytes": 36242, "content_base64": "JVBERi0xLjQK...", "engine": "playwright"}}
```

**失败返回示例（503 引擎未就绪）**：

```json
{"code": "E_PDF_ENGINE_UNAVAILABLE", "message": "PDF 渲染引擎暂时不可用，请稍后重试", "trace_id": "8192a3b4c5d6e7f8091a2b3c4d5e6f70", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌；简历属于本人；Playwright 与 Chromium 可用。
- **调用顺序**：创建简历 → 本接口；不依赖 `GET /html`（服务端内部自动渲染）。
- **幂等与防重**：纯导出，重复调用返回内容等价的 PDF（元数据时间戳可能不同）；无副作用、不落盘 PDF 文件。
- **频率/额度限制**：单次渲染启动一次 headless Chromium，耗时较长（秒级）；本期无并发限流，D4 前须评估。
- **状态流转**：无状态。
- **边界场景**：内容超过 1.5 页 → 422；引擎缺失 → 503；PDF 字节不含密码 / 令牌；响应不写入审计日志。
- **前端处理建议**：把 `content_base64` 解码为 Blob 下载；展示 `pdf_pages` 与 `page_limit`。
- **错误契约**：401 / 403 / 404 / 422 / 503 / 500。
- **状态和权限补充**：只读导出；无额度扣减、无删除、无并发写。

---

## 6. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 资源归属 | 幂等 | 限流 |
| --- | --- | --- | --- | --- | --- |
| `POST /resumes` | 是 | `resume:write:self` | 令牌用户 | 否 | 本期无 |
| `PUT /resumes/{id}` | 是 | `resume:write:self` | user_id 校验 | 是 | 本期无 |
| `GET /resumes/{id}` | 是 | `resume:read:self` | user_id 校验 | 是 | 本期无 |
| `GET /resumes/{id}/html` | 是 | `resume:read:self` | user_id 校验 | 是 | 本期无 |
| `POST /resumes/{id}/pdf` | 是 | `resume:read:self` | user_id 校验 | 是 | 本期无（D4 评估） |

## 7. 兼容性（2.1.1 第 8 条）

- v1 首发；统一信封与 `docs/api/auth.md` 一致。
- Q8 确认「整洁规范」判据后，如模板改动导致字段或页数口径变化，须按 2.2.1 增加「变更记录」小节并通知前端。
- 若后续把 `content_base64` 改为二进制流（Breaking Change），须提供过渡期与迁移方案。

## 8. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义
- [x] 有完整请求体示例（`GET` / 无请求体接口已明确标注）
- [x] 有返回参数表，`data.resume` / `data.resume.projects[]` 嵌套结构已逐一展开
- [x] 有成功返回示例；无数据场景已说明（不存在返回 404）
- [x] 每个接口都有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议
- [x] 至少一个非法参数示例

---

## 9. 变更记录（2.2.1）

### 9.1 RESUME-UI-01（2026-12-21）— 结构化字段与魔方风格模板

| 项 | 变更前 | 变更后 | 影响范围 / 兼容性 |
| --- | --- | --- | --- |
| 请求字段 | `title` / `summary` / `skills` / `projects` / `education` | **新增可选** `name` / `phone` / `email` / `github` / `photo` / `theme` / `education_items` / `internships` / `self_review` / `projects[].period` | 向后兼容：全部可选且有默认值，旧客户端无需改动 |
| 响应字段 | `data.resume.*` 旧字段 | `data.resume` 新增同名字段；旧记录读取时给 `""` / `[]` / `"blue"` | 向后兼容：仅新增字段，无改名/删除 |
| 模板视觉 | 简单标题 + 简介 + 技能标签 + 项目 + 教育 | 魔方风格：顶部姓名/联系方式/头像 + 左侧色条章节（教育/实习/项目/技能/自评）+ 主题色 | 模板标识仍为 `fixed_a4_single_page_v1`；`html` 字段结构不变，`@page { size: A4 }` 不变 |
| 照片 | 无 | `photo` 白名单 data URL（png/jpeg/webp），解码后 ≤2MB，魔数校验 | 仅存本地 JSON；不进日志/审计；不调用外部服务 |
| 页数估算 | 旧字段行数模型 | 新字段计入行数估算 | 上限仍 1.5 页；真实 PDF 页数仍以字节实测为准 |
| 错误码 | 无照片相关 | 非法照片/主题/结构化条目 → 422 `E_INVALID_PARAM` | 前端展示 `message` |

**迁移方式**：无需迁移。`ResumeService._decode()` 用 `raw.get()` 给默认值，旧 `resumes.json` 原样可读；渲染时 `name` 缺省用 `title`、`education_items` 缺省用 `education` 字符串，不静默重建、不覆盖既有数据（7.2）。

**兼容性自检**：URL / Method / 权限 / 统一信封 / 19 条路径均未变；旧客户端提交旧字段仍 201/200；旧简历 `GET` 与 `GET /html` 仍正常。


---

#### 上传已有简历文件提取纯文本（`FEAT-IMPORT-JOBS-01`）

**基本信息**：
- 用途：将用户上传的 PDF（`.pdf`）、Word（`.docx`）或纯文本（`.txt` / `.md` / `.json`）简历在内存中提取为纯文本，供前端回填到简历表单；**绝不落盘、不记录正文日志**。
- 完整 URL：`POST /api/v1/resumes/extract-text`
- HTTP Method：`POST`
- 是否需要登录：是（`Authorization: Bearer <token>`）
- 所需角色/权限：`RESUME_WRITE_SELF`（与创建简历一致，受 `STUDENT_FEATURE_ALLOWED_ROLES` 约束）
- Content-Type：`multipart/form-data`
- 成功状态码：`200`

**请求参数**：

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 |
| --- | --- | --- | --- | --- | --- | --- |
| `file` | form-data | binary | 是 | 无 | 扩展名白名单 `.pdf`/`.docx`/`.txt`/`.md`/`.json`；大小 ≤ 5MB；校验文件魔数（`%PDF-` / `PK\x03\x04`）；旧版 `.doc` 返回 422 引导另存为 `.docx` 或 `.pdf` | 待提取文本的简历文件 |

**请求示例**：
- 合法：`POST /api/v1/resumes/extract-text`，Headers：`Authorization: Bearer <token>`，Body：`multipart/form-data` 字段 `file=@resume.pdf`。
- 非法：未带令牌 → `401 E_UNAUTHORIZED`；上传 `.exe` 或空文件或超过 5MB → `422 E_INVALID_PARAM`。

**返回参数**（`data` 内部结构）：

| 字段 | 类型 | 必返 | 空值含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- |
| `filename` | string | 是 | 无 | 规范化后的文件名（不含路径） | `"zhangsan_resume.pdf"` |
| `file_type` | string | 是 | 无 | 识别的文件类型（`pdf`/`docx`/`txt`/`md`/`json`） | `"pdf"` |
| `text` | string | 是 | 无 | 提取出的纯文本内容（上限 30000 字） | `"张三 | 13800000000..."` |
| `char_count` | integer | 是 | 无 | 提取文本字符数 | `620` |
| `truncated` | boolean | 是 | 无 | 是否因超过 30000 字被截断 | `false` |

**返回示例**：
```json
{
  "code": "OK",
  "message": "ok",
  "trace_id": "trc_...",
  "data": {
    "filename": "zhangsan_resume.pdf",
    "file_type": "pdf",
    "text": "张三 | 13800000000 | zhangsan@example.com\n教育经历：...",
    "char_count": 620,
    "truncated": false
  }
}
```

**使用方法与业务规则**：
- 纯内存解析，接口不修改数据库、不写临时文件、不计入 `usage_events`。
- 扫描图片版 PDF 若无法提取文字，返回 `422 E_INVALID_PARAM` 并提示用户先转文字或直接复制粘贴。

**错误**：
- `401 E_UNAUTHORIZED`：未登录或令牌失效。
- `403 E_FORBIDDEN`：当前角色无简历写权限。
- `422 E_INVALID_PARAM`：文件为空、超 5MB、格式不在白名单、魔数不符、旧版 `.doc` 或扫描版无文字 PDF。
