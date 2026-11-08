# 前端（H5 响应式 · 零构建）

> 任务标识：`启动基线初始化-01`（占位）／`D5-01`（骨架与核心页面）／`D6-01`（P3 简历与面试页面）
> 技术栈定案：`docs/决策记录.md` §10（**A：FastAPI 托管静态 HTML + 原生 JS + fetch，零构建**）

## 技术栈与形态

- **形态**：H5 响应式单套页面（Q3 已确认），电脑 / 手机同用；CSS 媒体查询（手机单列、≥760px 两列），无框架、无打包器、无 Node 构建链。
- **选型理由**：本机已确认 Python + FastAPI、无 Node 构建链（B/C 的 Vue/React + Vite 需额外验证 npm 镜像，属另一套风险）；部署只需 FastAPI 一个服务、`StaticFiles` 同源托管，无前后端分离与 CORS 复杂度；1 真人 + AI，构建链越少越好。详见 `docs/决策记录.md` §10（6.2 五维轻量评判，✅ 可行、直接采用）。
- **不在范围**：SPA 路由、状态管理、打包器、CDN 外链、浏览器端 E2E 自动化。

## 目录结构

```
frontend/
├── README.md
└── static/                       # FRONTEND_DIR，FastAPI StaticFiles 托管根目录
    ├── index.html                # 首页 + 导航（GET /）
    ├── register.html             # P1 注册
    ├── login.html                # P1 登录
    ├── me.html                   # 我的（当前用户）
    ├── jobs.html                 # P1 企业需求录入 + 我的需求
    ├── skills.html               # P2 岗位技能（JD）分析
    ├── profile.html              # P2 技能自评（含 export_authorized）
    ├── resume.html               # P3 AI 简历（编辑 / iframe 预览 / PDF 导出）
    ├── interview.html            # P3 语音模拟面试（状态机 / 文字作答 / 音频上传）
    ├── css/app.css               # 响应式基础样式
    └── js/
        ├── api.js                # 统一 fetch 封装（信封 + 401 跳登录 + escapeHtml）
        └── auth.js               # 注册 / 登录 / 当前用户 / 导航守卫
```

## 挂载方式（写入 `backend/app/main.py::_attach_frontend`）

| URL | 映射 |
| --- | --- |
| `GET /` | `StaticFiles(directory=FRONTEND_DIR, html=True)` 兜底 → `index.html` |
| `GET /<page>.html` | 同上 → 同名 HTML |
| `GET /static/js/api.js` `/static/css/app.css` | `app.mount("/static", StaticFiles(directory=FRONTEND_DIR))` |
| `GET /api/v1/*` | 后端 API 路由（**先注册、优先于静态挂载**） |

- `FRONTEND_DIR` 默认 `frontend/static`（`.env.example` 可配）；目录不存在时跳过静态托管并记录 `frontend_dir_missing`，API 仍可用；上线前须确认目录存在（`docs/部署清单.md`）。
- API 与前端同源，不需要 CORS。

## 已完成页面（D5-01）

| 页面 | 对接接口 |
| --- | --- |
| `index.html` | 首页导航 + 大一大二引导文案（呼应二/8） |
| `register.html` | `POST /api/v1/auth/register` |
| `login.html` | `POST /api/v1/auth/login` |
| `me.html` | `GET /api/v1/auth/me` |
| `jobs.html` | `POST /api/v1/jobs`、`GET /api/v1/jobs/mine` |
| `skills.html` | `POST /api/v1/skills/analyze` |
| `profile.html` | `PUT` / `GET /api/v1/profile/skills`（含 `export_authorized`） |

## P3 页面（D6-01 已完成）

| 页面 | 对接接口 | 页面要点 |
| --- | --- | --- |
| `resume.html` | `POST /api/v1/resumes`、`GET/PUT /api/v1/resumes/{id}`、`GET /api/v1/resumes/{id}/html`、`POST /api/v1/resumes/{id}/pdf` | 表单（title / summary / skills 多值 / projects 可增删 / education）；预览用 `<iframe srcdoc>` 承载服务端模板，**不写入宿主页**；PDF 从 `content_base64` 解码为 Blob 下载并展示 `pdf_pages` / `page_limit`；`422 E_RESUME_TOO_LONG` 直接展示服务端 `message` 并提示精简 |
| `interview.html` | `POST /api/v1/interviews`、`GET /api/v1/interviews/{id}`、`POST /api/v1/interviews/{id}/answers`、`POST /api/v1/interviews/{id}/audio` | 展示状态机（created / round_one / round_two / completed）与轮次；按 `next_question` 驱动逐题作答；音频上传**必须先勾选 consent**，返回后展示 `transcript` 与 `degraded`；`production_enabled=false` 时页面顶部明确标注「Mock：需人工核对」，不宣称真实 AI 面试；完成后只列 questions / answers，**不做评分**（本期无评分接口） |

> 导航已从「不可点占位」改为可点链接（`index.html` 顶部导航 + 首页快捷入口），不存在死链 404。
> 二/7 推荐 / 定制简历 / 批量下载的教师端页面仍未建（本期验收不要求前端承载，接口已实现）。

## 前端安全（对齐 3.1/3.2/3.3）

- HTML/JS 中**不硬编码任何密钥 / 账号 / 连接串**（Grep 复核 `NO_HARDCODED_SECRET`）。
- 所有用户输入经 `textContent` 或 `escapeHtml()` 渲染，**不用 `innerHTML` 拼接用户数据**（Grep 复核仅注释里出现该词）。
- 令牌只存 `sessionStorage`，**不写 `localStorage`**、不进 URL、不进日志（Grep 复核）。
- 统一信封 `{code,message,trace_id,data}`；401 自动清令牌并跳登录页；错误只展示 `message`。
- 测试：`backend/tests/test_d5_http.py::test_01`（`GET /`、`/static/js/api.js`、`app.css` 均 200；`/api/v1/auth/me` 匿名 401 证明 API 优先）；`backend/tests/test_d6_frontend.py`（P3 两页 200 + 关键元素标识；前端静态资源 10 项全部 200；安全自检扫描 `.html` / `js` / `css`：无 `localStorage` 实际访问、无 `.innerHTML =` 赋值、无 `YOUR_` / `sk-` 形似密钥）。

## 约束

- 未建数据库 / ORM / 迁移框架；未填任何真实密钥；未实际外网部署；未做浏览器端 E2E（Playwright 仅用于二/5 PDF 导出，不驱动页面点击）。
- 回归标准不因页面数量降低：全量 **89 项**测试 + OpenAPI **19** 路径 + 真实 PDF 页数实测，退出码均 0（`docs/测试与证据登记.md` §12）。
