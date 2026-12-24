# 前端错误日志上报接口契约（LOGGING-01）

> 任务标识：`LOGGING-01`
> 统一响应信封：`{ "code": str, "message": str, "trace_id": str, "data": object }`（见 `docs/api/auth.md` §0）。
> 所有响应头均附带 `X-Trace-Id`，与响应体 `trace_id` 及后端 `app.log` / `error.log` 中的 `trace_id` 一致。

---

#### 上报前端运行期错误日志

**基本信息**
- **用途**：收集前端页面的未捕获 JS 异常、未处理 Promise 拒绝、5xx 接口失败与网络超时，写入后端结构化日志（`app.log` / `error.log`），便于按 `trace_id` 关联排查。
- **完整 URL**：`/api/v1/logs/client`
- **HTTP Method**：`POST`
- **是否需要登录**：否（允许匿名上报，以覆盖登录/注册页报错；若请求头携带有效 `Authorization: Bearer <token>`，服务端自动关联 `user_id` 与 `role`）
- **所需角色/权限**：无（匿名及全部已登录角色均可调用）
- **请求 Content-Type**：`application/json; charset=utf-8`
- **响应 Content-Type**：`application/json`
- **成功状态码**：`200 OK`

**请求参数**

| 参数名 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 否 | 无 | `Bearer <token>`；无效或过期时不阻断上报，降级按匿名记录 | 可选身份令牌，用于将报错关联到当前用户 | `Bearer eyJ...` | `Bearer expired`（降级匿名，不报错） |
| `X-Trace-Id` | header | string | 否 | 服务端自动生成 | `^[A-Za-z0-9_-]{8,64}$`，不合法时由服务端重生成 | 排障关联 ID | `a1b2c3d4e5f67890` | `bad\r\nid`（被服务端忽略并重生成） |
| `level` | body | string | 否 | `"error"` | 枚举：`error` / `warn` / `info`（忽略大小写） | 日志级别 | `"error"` | `"fatal"`（422） |
| `event` | body | string | 是 | 无 | 非空字符串，去除首尾空白后 1–64 字符 | 错误事件分类（如 `js_error` / `unhandled_rejection` / `api_error` / `api_timeout`） | `"js_error"` | `""`（422） |
| `message` | body | string | 是 | 无 | 非空字符串，去除首尾空白后 1–500 字符；自动折叠 `\r`/`\n` 并对凭据脱敏 | 错误摘要信息（严禁填入密码、Token、简历正文等敏感数据） | `"TypeError: Cannot read properties of null"` | `""` 或超过 500 字符（422） |
| `page` | body | string | 是 | 无 | 非空字符串，1–200 字符；服务端自动剥离 `?query` 与 `#hash` | 发生错误的站内页面路径 | `"/resume.html"` | `""`（422） |
| `source` | body | string | 否 | `null` | 可选字符串，超 200 字符自动截断 | 报错脚本路径或失败接口路径 | `"/static/js/api.js"` | 非字符串（422） |
| `line` | body | int | 否 | `null` | 整数 | 脚本出错行号 | `184` | `"abc"`（422） |
| `col` | body | int | 否 | `null` | 整数 | 脚本出错列号 | `23` | `"xyz"`（422） |
| `stack` | body | string | 否 | `null` | 可选字符串，超 2000 字符截断并脱敏 | 调用堆栈摘要 | `"TypeError: ...\n  at render (/static/js/resume.js:184:23)"` | 非字符串（422） |
| `client_trace_id` | body | string | 否 | `null` | 可选字符串，超 64 字符截断 | 前端关联的失败后端请求 `trace_id` | `"2b3c4d5e6f708192a3b4c5d6e7f8091a"` | 非字符串（422） |

**请求示例**

- 合法请求：
```http
POST /api/v1/logs/client HTTP/1.1
Content-Type: application/json; charset=utf-8
Authorization: Bearer <optional-token>

{
  "level": "error",
  "event": "js_error",
  "message": "TypeError: Cannot read properties of null (reading 'textContent')",
  "page": "/resume.html",
  "source": "/static/js/api.js",
  "line": 184,
  "col": 23,
  "stack": "TypeError: Cannot read properties of null at /static/js/api.js:184:23",
  "client_trace_id": "2b3c4d5e6f708192a3b4c5d6e7f8091a"
}
```

- 非法请求示例（`level` 不在枚举内且 `message` 为空）：
```http
POST /api/v1/logs/client HTTP/1.1
Content-Type: application/json; charset=utf-8

{
  "level": "fatal",
  "event": "js_error",
  "message": "",
  "page": "/resume.html"
}
```

**返回参数**

| 字段名 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `code` | string | 是 | 无 | `"OK"` 或 `E_*` | 业务结果码 | `"OK"` |
| `message` | string | 是 | 无 | 无 | 人类可读提示 | `"success"` |
| `trace_id` | string | 是 | 无 | 无 | 本次上报请求的排障追踪 ID | `"9c1e5f7a2b3d4e6f80123456789abcde"` |
| `data` | object | 是 | `{}` 表示无数据 | 无 | 业务数据对象 | `{"accepted": true}` |
| `data.accepted` | bool | 是 | 无 | `true` | 是否已受理并写入日志管线 | `true` |

**返回示例**

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "9c1e5f7a2b3d4e6f80123456789abcde",
  "data": {
    "accepted": true
  }
}
```

**使用方法与业务规则**
- **前置条件**：无前置登录要求；前端所有页面引入 `/static/js/api.js` 后自动监听 `window.onerror`、`unhandledrejection` 及 5xx/超时/断网接口错误并静默调用本接口。
- **防死循环**：前端上报器必须忽略来源为 `/api/v1/logs/client` 自身的异常，且上报失败时不弹窗、不跳转登录页。
- **频率与防刷限制**：
  - 服务端按客户端 IP 滑动窗口限流，默认每分钟最多 `30` 次（可通过 `.env` 的 `CLIENT_LOG_RATE_LIMIT` 调整），超限返回 `429 E_RATE_LIMITED`。
  - 前端侧另做每分钟 10 条节流与 10 秒内同错误去重。
- **敏感信息与日志安全**：服务端自动剥离 `page` 的 query/hash、折叠 `\r`/`\n` 防日志注入，并对疑似 `Bearer` 令牌与 `password=` 等片段打码；前端严禁将表单输入、密码、简历正文放入 `message` 或 `stack`。
- **幂等性**：日志上报为追加型事件，非幂等；同一错误由前端去重窗口控制重复上报。

**错误**

| HTTP 状态码 | 业务错误码 | 触发条件 | 错误响应示例 | 前端处理建议 |
| --- | --- | --- | --- | --- |
| `422` | `E_INVALID_PARAM` | `level` 非法、`event`/`message`/`page` 缺失或超长、字段类型不匹配 | `{"code":"E_INVALID_PARAM","message":"参数 level 仅支持 error / warn / info","trace_id":"...","data":{}}` | 静默丢弃，不向用户弹窗，开发期可在 console 检查上报字段 |
| `429` | `E_RATE_LIMITED` | 同一客户端 IP 60 秒内上报超过 `CLIENT_LOG_RATE_LIMIT` 次 | `{"code":"E_RATE_LIMITED","message":"前端日志上报过于频繁，请稍后再试","trace_id":"...","data":{}}` | 静默丢弃，等待前端节流窗口恢复 |
| `500` | `E_INTERNAL_ERROR` | 服务端未预期异常 | `{"code":"E_INTERNAL_ERROR","message":"服务器内部错误，请稍后重试或联系管理员","trace_id":"...","data":{}}` | 静默忽略，禁止递归重报 |
