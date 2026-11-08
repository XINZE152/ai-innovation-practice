# 二/4 技能自评接口契约

> 任务标识：`D3-01` ｜ 依据 `PROJECT_RULES.md` 2.1 / 2.1.1 完整契约模板
> 需求来源：`docs/需求基线.md` 二/4（Page 1，P013）「同学可以对自己已掌握的技能进行自我评价」
>
> **范围标注**：**题库测评依赖附录1，本期不纳入**（Q4 已裁决附录1 全部不进入本期验收承诺）。`source` 枚举预留 `self_assessment` / `project_evidence` / `exam`，但**本期只允许写入 `self_assessment`**，传入其余值返回 403。Q6 确认后可调整来源范围并按 2.2.1 走变更记录。
>
> **判据标注**：熟练度 0–4 级为本项目临时定义（0 未接触 / 1 了解 / 2 会用 / 3 熟练 / 4 可指导），**依赖 T-02（Q8）** 对「自评口径」的书面确认。

## 0. 通用约定

| 项 | 约定 |
| --- | --- |
| 基础路径 | `/api/v1/profile` |
| Content-Type | 请求 / 响应均为 `application/json; charset=utf-8` |
| 统一响应信封 | 与 `docs/api/auth.md` §0 完全一致：`{"code","message","trace_id","data"}` |
| 认证方式 | `Authorization: Bearer <access_token>`；**两个接口均需登录** |
| 权限模型 | 权限收口在 `require(perm)`（3.3）：写入 `profile:write:self`、读取 `profile:read:self`；业务层做纵深防御 |
| 资源归属 | **只读写令牌指向的本人档案**，不接收 `user_id` 参数，杜绝越权 |
| 存储 | JSON 文件持久化 `backend/.data/profile.json`，不建数据库 |
| 兼容性 | v1 首发；新增字段向后兼容，按 2.2.1 记录变更 |

**错误码表**（在 R-01 统一码表基础上新增/复用）：

| HTTP | 业务码 | 触发条件 | 前端处理建议 |
| --- | --- | --- | --- |
| 200 | `OK` | 成功 | 读取 `data` |
| 401 | `E_UNAUTHORIZED` | 未登录 / 令牌无效或过期 | 清除令牌并跳转登录 |
| 403 | `E_FORBIDDEN` | `source` 不是本期允许的 `self_assessment` | 提示「本期只支持自评」 |
| 422 | `E_INVALID_PARAM` | 类型 / 长度 / 范围 / 枚举不合法、技能标签重复、超过 50 条 | 展示 `message` 并定位字段 |
| 500 | `E_INTERNAL_ERROR` | 未预期异常 | 上报 `trace_id` |

错误响应示例：

```json
{"code": "E_INVALID_PARAM", "message": "熟练度须为 0-4 的整数", "trace_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "data": {}}
```

---

## 1. 保存技能自评 `PUT /api/v1/profile/skills`

**基本信息**：覆盖式保存本人的技能自评列表；完整 URL `PUT /api/v1/profile/skills`；**需要登录**；权限 `profile:write:self`；角色：任一已注册角色；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失 |
| `skills` | body | array[object] | 是 | 无 | 长度 0–50；元素为对象 | 整表替换的技能自评列表；空数组表示清空 | 见下 | `"not-array"` |
| `skills[].skill_name` | body | string | 是 | 无 | 去空白后 1–64；不含控制字符；同一请求内大小写不敏感去重 | 技能标签 | `"Python"` | `""`、65 字符 |
| `skills[].level` | body | integer | 是 | 无 | **0–4** 整数；布尔值不算整数 | 熟练度等级（临时口径，依赖 Q8） | `3` | `5`、`-1`、`"3"`、`true` |
| `skills[].source` | body | string(enum) | 否 | `"self_assessment"` | 枚举 `self_assessment` / `project_evidence` / `exam`；**本期仅前者可写** | 数据来源标记 | `"self_assessment"` | `"exam"`（403）、`"unknown"`（422） |
| `skills[].note` | body | string \| null | 否 | `null` | 长度 ≤200；`null`/空串表示不提供 | 备注 | `"课程项目中使用"` | 201 字符 |

**互斥/依赖**：`skills` 与 `Authorization` 均必填；`source` 与 `level` 无互斥；不接受 `user_id`。

### 请求体示例

```http
PUT /api/v1/profile/skills HTTP/1.1
Host: <host>
Content-Type: application/json; charset=utf-8
Authorization: Bearer <payload_b64url>.<sig_b64url>

{
  "skills": [
    {"skill_name": "Python", "level": 3, "source": "self_assessment", "note": "课程项目中使用"},
    {"skill_name": "PyTorch", "level": 2, "source": "self_assessment"},
    {"skill_name": "团队协作", "level": 3, "source": "self_assessment"}
  ]
}
```

**非法示例一（422 越界）**：

```json
{"skills": [{"skill_name": "Python", "level": 5}]}
```

**非法示例二（403 本期不支持的来源）**：

```json
{"skills": [{"skill_name": "算法", "level": 3, "source": "exam"}]}
```

### 返回参数表（`data` 展开）

| 字段 | 类型 | 必返 | 空值含义 | 枚举含义 | 业务含义 | 示例值 |
| --- | --- | --- | --- | --- | --- | --- |
| `data.user_id` | string | 是 | 不会为空 | — | 本人用户 ID，来自令牌 | `"usr_3f8a1c2d4b5e6f70"` |
| `data.skills` | array[object] | 是 | `[]` = 已清空 | — | 保存后的技能列表 | 见下 |
| `data.skills[].skill_name` | string | 是 | 不会为空 | — | 技能标签 | `"Python"` |
| `data.skills[].level` | integer | 是 | 不会为空 | 0–4 | 熟练度 | `3` |
| `data.skills[].source` | string(enum) | 是 | 不会为空 | 见 §0 | 数据来源，`self_assessment` | `"self_assessment"` |
| `data.skills[].note` | string \| null | 是 | `null` = 未提供 | — | 备注 | `"课程项目中使用"` |
| `data.skills[].updated_at` | integer | 是 | 不会为 0 | — | 条目更新时间，Unix 秒 | `1730000000` |
| `data.total` | integer | 是 | `0` = 空表 | — | `skills` 长度 | `3` |

### 成功返回示例（200）

```json
{
  "code": "OK",
  "message": "success",
  "trace_id": "b2c3d4e5f60718293a4b5c6d7e8f90a1",
  "data": {
    "user_id": "usr_3f8a1c2d4b5e6f70",
    "skills": [
      {"skill_name": "Python", "level": 3, "source": "self_assessment", "note": "课程项目中使用", "updated_at": 1730000000},
      {"skill_name": "PyTorch", "level": 2, "source": "self_assessment", "note": null, "updated_at": 1730000000},
      {"skill_name": "团队协作", "level": 3, "source": "self_assessment", "note": null, "updated_at": 1730000000}
    ],
    "total": 3
  }
}
```

**空表返回示例（清空，200）**：

```json
{"code": "OK", "message": "success", "trace_id": "c3d4e5f60718293a4b5c6d7e8f90a1b2", "data": {"user_id": "usr_3f8a1c2d4b5e6f70", "skills": [], "total": 0}}
```

### 使用方法与业务规则

- **前置条件**：已注册登录；服务通过 `load_settings()` fail-closed 校验。
- **调用顺序**：注册 → 登录 → 本接口；随后 `GET /skills` 可验证。可被二/5 简历、二/7 推荐（D4）消费。
- **幂等与防重**：整表覆盖，重复提交相同内容返回同一结果（`updated_at` 更新）；不使用 `Idempotency-Key`；无额度扣减。
- **频率/额度限制**：本期无独立限流；单用户最多 50 条。
- **状态流转**：无状态机；最后一次写入生效。
- **边界场景**：空数组合法（清空）；技能标签重复 → 422；`level` 为布尔 → 422；他人档案不可写（不接受 `user_id`）；服务重启后从 `profile.json` 恢复。
- **前端处理建议**：保存前本地去重；403 提示「本期只支持自评」。
- **错误契约**：401 / 403 / 422 / 500，见 §0。
- **状态和权限补充**：资源归属由令牌决定；无删除接口（清空用空数组）；并发写入由仓库锁保证最后一次生效。

---

## 2. 查询技能自评 `GET /api/v1/profile/skills`

**基本信息**：读取本人的技能自评；完整 URL `GET /api/v1/profile/skills`；**需要登录**；权限 `profile:read:self`；成功状态码 **200**。

### 请求参数表

| 参数 | 位置 | 类型 | 必填 | 默认值 | 校验规则 | 业务含义 | 合法示例 | 非法示例 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Authorization` | header | string | 是 | 无 | 严格 `Bearer <token>` | 会话凭证 | `"Bearer <token>"` | 缺失、`"Bearer "` |

> **无请求体**：GET 请求体为空；本期不支持 query 参数。非法示例：不带 `Authorization` 直接调用。

### 请求示例

```http
GET /api/v1/profile/skills HTTP/1.1
Host: <host>
Authorization: Bearer <payload_b64url>.<sig_b64url>
```

### 返回参数表

与 §1 返回参数表**完全一致**（`data.user_id`、`data.skills[]`、`data.total`），`skills[]` 的 5 个字段逐一展开同上。

### 成功返回示例（200）

见 §1 成功示例。

**无数据示例（尚未自评）**：

```json
{"code": "OK", "message": "success", "trace_id": "d4e5f60718293a4b5c6d7e8f90a1b2c3", "data": {"user_id": "usr_3f8a1c2d4b5e6f70", "skills": [], "total": 0}}
```

**失败返回示例（401 未登录）**：

```json
{"code": "E_UNAUTHORIZED", "message": "缺少访问令牌", "trace_id": "e5f60718293a4b5c6d7e8f90a1b2c3d4", "data": {}}
```

### 使用方法与业务规则

- **前置条件**：有效令牌；服务 fail-closed 校验通过。
- **调用顺序**：可在 `PUT` 之前调用，返回空列表。
- **幂等与防重**：纯读接口，无副作用。
- **频率/额度限制**：无。
- **状态流转**：无状态。
- **边界场景**：无记录返回 `skills: []` / `total: 0`；令牌有效但用户已清空 → 仍返回本人空表；不接受 `user_id`，杜绝越权。
- **前端处理建议**：空列表展示引导自评。
- **错误契约**：401（`E_UNAUTHORIZED` / `E_TOKEN_INVALID` / `E_TOKEN_EXPIRED`）、500。
- **状态和权限补充**：只读；无额度、删除、过期、并发写场景。

---

## 3. 状态与权限汇总（2.1.1 第 7 条）

| 接口 | 登录 | 权限 | 资源归属 | 幂等 | 限流 |
| --- | --- | --- | --- | --- | --- |
| `PUT /profile/skills` | 是 | `profile:write:self` | 令牌用户（不接受 user_id） | 是（整表覆盖） | 本期无，≤50 条 |
| `GET /profile/skills` | 是 | `profile:read:self` | 令牌用户 | 是 | 本期无 |

## 4. 兼容性（2.1.1 第 8 条）

- v1 首发；统一信封与 `docs/api/auth.md` 一致。
- 后续开放 `project_evidence` / `exam` 来源属于**行为变更**，须按 2.2.1 增加「变更记录」小节并通知前端。
- Q8 若重新定义熟练度分级，须提供迁移方案（现有 0–4 数值如何映射）。

## 5. 文档完成自检（2.1.1 第 113–120 行）

- [x] 有请求参数表，每个参数都写了业务含义
- [x] 有完整请求体示例（`GET` 已明确标注「无请求体」）
- [x] 有返回参数表，`data.skills[]` 嵌套结构已逐一展开
- [x] 有成功返回示例与空表 / 无数据示例
- [x] 每个接口都有「使用方法与业务规则」小节，覆盖前置条件、调用顺序、幂等、限流、状态流转、边界场景
- [x] 有错误码表：HTTP 状态码、触发条件、前端处理建议
- [x] 至少一个非法参数示例
