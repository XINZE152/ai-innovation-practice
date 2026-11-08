# 后端（FastAPI）

> 任务标识：`D1-01`（框架定案 / R-01）、`D2-01`（JSON 持久化 / R-02 / R-03）、`D3-01`（二/4 自评、二/5 简历、二/6 语音面试）、`D4-01`（二/7 推荐 / 定制简历 / 批量下载）、`D5-01`（usage 导出 / 前端静态托管 / 部署就绪）、`D6-01`（Q5 三事件埋点）、`D7-01`（取证前风险排查 / 取证脚本）
> 决策记录：`docs/决策记录.md` §6（框架）、§6.5（存储）、§7（D2）、§8（D3）、§9（D4）、§10（前端技术栈）、§11（排期重排）、§12（三事件埋点）
> 部署：`docs/部署清单.md`（环境变量、生产启动、fail-closed、静态路径、T-05 判据、HTTPS）

## 框架定案

**FastAPI**（6.2 五维轻量评判，✅ 可行，直接采用）。前后端同源：D5 前端定案为「静态 HTML + 原生 JS，零构建」，由本服务 `StaticFiles` 托管（详见 `frontend/README.md`、`docs/决策记录.md` §10）。

## 目录结构

```
backend/
├── app/
│   ├── main.py                    # create_app()：8 组路由（19 条路径）+ 统一错误处理器
│   │                             # + _attach_frontend()（StaticFiles 静态托管，API 优先）
│   ├── config.py                  # Settings + load_settings()（fail-closed）、FRONTEND_DIR 等
│   ├── core/
│   │   ├── errors.py              # 统一信封 {code,message,trace_id,data} 与错误码枚举
│   │   └── security.py            # 角色/权限枚举、require(perm)（含 usage:export）、Bearer 解析
│   ├── schemas/
│   │   ├── common.py              # Envelope（response_model）、to_dict
│   │   ├── auth.py / jobs.py / skills.py          # R-01 / R-02 / R-03
│   │   ├── profile.py / resumes.py / interviews.py # D3 二/4、二/5、二/6
│   │   └── recommendations.py     # D4 二/7（只声明类型，校验下沉到 service）
│   ├── services/
│   │   ├── storage.py             # JsonKVStore：原子替换、损坏 fail-closed
│   │   ├── auth_service.py        # R-01：校验、密码哈希、令牌、JsonUserStore
│   │   ├── job_service.py         # R-02：岗位录入、同批次去重
│   │   ├── llm_provider.py        # R-03：LLMProvider/Mock/Real、SkillAnalyzer
│   │   ├── profile_service.py     # 二/4：技能自评（含 export_authorized/available_period）
│   │   ├── resume_service.py      # 二/5：固定 A4 模板、页数估算、Playwright PDF
│   │   ├── interview_service.py   # 二/6：状态机、问题分层、追问、音频合规
│   │   ├── voice_provider.py      # 二/6：ASR/TTS Mock+Real、AudioVault、生产门禁
│   │   ├── recommendation_service.py  # D4 二/7：规则匹配、区间筛选、定制简历、zip、下载留痕
│   │   ├── usage_events.py        # D6：UsageEventStore + record_event（三事件埋点、register 幂等、失败不阻断）
│   │   ├── usage_service.py       # D5：usage_event CSV 导出（5 列白名单 + 公式注入防护）
│   │   └── runtime.py             # Runtime 容器（唯一 UsageEventStore 注入五个使用方）
│   └── api/
│       ├── auth.py                # R-01 handler + 路由适配（dispatch 定义于此）
│       ├── jobs.py / skills.py    # R-02 / R-03 handler + 路由适配
│       ├── profile.py / resumes.py / interviews.py  # D3 三组路由
│       ├── recommendations.py     # D4 二/7 三个 handler + 路由适配
│       └── usage.py               # D5 usage 导出 handler + 路由适配
├── scripts/                       # D7：运维 / 取证支持脚本（只读）
│   └── verify_q5_evidence.py      # 逐人核对 Q5 三事件：退出码 0 齐全 / 1 缺项 / 2 文件不可读
├── tests/                         # 18 个测试文件，全量 105 项通过
│   ├── helpers.py                 # 临时数据目录 + 动态测试密钥夹具
│   ├── test_r01_auth.py / test_d2_*.py          # D1/D2 回归
│   ├── test_d3_http_e2e.py / test_d3_http_modules.py / test_d3_*.py
│   ├── test_d4_recommendations.py / test_d4_http_recommendations.py  # D4 业务 + HTTP
│   ├── test_d5_usage.py / test_d5_http.py       # D5 usage 导出 + 前端静态资源 HTTP
│   ├── test_d6_usage_events.py / test_d6_frontend.py  # D6 三事件埋点 + P3 页面/静态回归
│   └── test_d7_risk_check.py / test_d7_verify_script.py  # D7 取证前 6 项风险 + 脚本行为
├── .data/                         # 运行时生成，已被 .gitignore 忽略（D7 当前工作区不存在，即无真实取证数据）
│   ├── users.json / jobs.json / profile.json / resumes.json / interviews.json
│   ├── usage_events.json          # D4 下载留痕；D5 usage_event 导出数据源
│   └── audio_tmp/                 # 临时音频，转写后立即删除
└── requirements.txt
```

契约：`docs/api/` 下 **8 份**（auth / jobs / skills / profile / resumes / interviews / recommendations / usage），均按 `PROJECT_RULES.md` 2.1.1 完整模板。测试登记：`docs/测试与证据登记.md` §12（D6：89 项 / 三事件 CSV flag=true）、**§13（D7：全量 102 项、风险排查 6 项、脚本自检 7 项）**。

取证脚本：`python backend/scripts/verify_q5_evidence.py [--usage-events <path>] [--user-id <id> ...] [--json]` —— **只读**，逐人核对 `register` / `resume_created` / `interview_completed` 是否齐全，退出码 **0 齐全 / 1 缺项 / 2 文件不存在或损坏**；不打印音频、转写、简历正文、密钥。操作步骤见 `docs/取证操作清单.md`。

## 静态托管与 API 优先（D5）

```
create_app():
  attach_auth / jobs / skills / profile / resumes / interviews / recommendations / usage
  → app.mount("/static", StaticFiles(directory=FRONTEND_DIR))       # /static/js/*.js、/static/css/*.css
  → app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True))  # GET / → index.html，各 .html 页面
```

- **API 路由先注册、静态挂载放最后**，FastAPI 按注册顺序匹配，`/api/v1/*` 优先于静态托管（`test_d5_http.py::test_01` 用未登录 `/api/v1/auth/me` → 401 验证）。
- `FRONTEND_DIR` 默认 `frontend/static`（工作区根相对）；目录不存在时跳过静态托管并记录 `frontend_dir_missing`，API 仍可用；上线前须确认目录存在。

## 本地启动

1. 由项目负责人把根目录 `.env.example` 复制为 `.env` 并填写**真实值**（`SESSION_SECRET`、`LLM_API_KEY` 等），**不得提交 `.env`**。
2. 安装依赖：`python -m pip install -r backend/requirements.txt`（若默认源不可达，加 `-i https://mirrors.aliyun.com/pypi/simple/`）；首次还需 `python -m playwright install chromium`。
3. 启动：`uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000`；`GET /` 返回首页，`/api/v1/*` 为接口，OpenAPI **19 条路径**，`/docs` 可查。
4. 生产启动、HTTPS、外网可访问判据（T-05）见 `docs/部署清单.md`；**本轮未实际部署**。

> **fail-closed**：`SESSION_SECRET`、`LLM_API_KEY` 缺失或仍为 `YOUR_` 占位值时 `load_settings()` 抛 `ConfigurationError`；数据文件损坏时 `JsonKVStore` 抛 `StorageCorruptedError`；框架级 422（`RequestValidationError`）统一转 `E_INVALID_PARAM` 信封。

## 本地虚拟环境（conda：`ai-career`，2026-11-08 定案）

项目统一使用 **conda 环境 `ai-career`**（Python 3.13），不再使用项目内 `.venv`。环境目录在 `D:\anaconda3\envs\ai-career`，包缓存与 envs 均在 **D 盘**，创建/安装不写 C 盘。

```powershell
# 创建并激活
conda create -n ai-career python=3.13 -y
conda activate ai-career

# 安装依赖（阿里镜像；--no-cache-dir + TEMP 指向 D 盘可避免写 C 盘 pip 缓存）
$env:TEMP = "D:\tmp\pip"; $env:TMP = "D:\tmp\pip"
python -m pip install -r backend/requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --no-cache-dir

# 验证（105 项，退出码 0 才算通过）
python -m unittest discover -s backend/tests -p "test_*.py"

# 启动
python -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```

> **⚠️ 启动一律用 `python -m uvicorn`**：`conda activate` 后 PATH 前面是环境内的 `Scripts`，其中确实有 `uvicorn.exe`，但若忘记激活，裸 `uvicorn` 会命中 `D:\anaconda3\Scripts\uvicorn.exe`（base 的 3.12.7，**缺 playwright**，PDF 导出直接失败）。模块方式不依赖 PATH 顺序，最稳。

- 环境内版本（实测）：Python **3.13.18**、fastapi **0.162.2**、uvicorn **0.54.0**、pydantic **2.14.3**、httpx **0.28.1**、playwright **1.64.1**。
- Chromium 复用系统缓存 `C:\Users\HP\AppData\Local\ms-playwright\chromium-1248`（playwright 1.64.1 对应），**无需重新下载**；如需换盘，先设 `PLAYWRIGHT_BROWSERS_PATH`。
- 编辑器解释器已在 `.vscode/settings.json` 固定为 `D:\anaconda3\envs\ai-career\python.exe`，用于消除 Pylance 的 `reportMissingImports` 假报错（该文件被 `.gitignore` 忽略）。
- 实测：该环境下全量 **105 项**测试 `OK`，真实 PDF 渲染 1 页正常，`pip check` 无损坏依赖。
- 项目内残留的 `.venv`（13 MB）仅作历史备份，**不再使用**；确认无需要后可删除。


## 存储与 Provider

- **存储**：账号 / 岗位 / 自评 / 简历 / 面试 / 下载留痕分别持久化到 `backend/.data/*.json`，临时文件 + `fsync` + `os.replace` 原子替换；**不建数据库、不写 ORM、不引入迁移框架**（§6.5）。部署/重启须保留 `.data/`（取证锚点）。
- **LLM / 语音 / PDF**：`LLM_PROVIDER=mock`、`VOICE_PROVIDER=mock`、`PDF_ENGINE=playwright`；真实凭证仍为 `YOUR_` 占位，RealProvider 未激活；切换见 §7.2 / §8.4。
- **推荐（D4）**：规则算法（技能交集 + 熟练度加权），`RECOMMEND_ALLOWED_ROLES=teacher`、`RECOMMEND_DOWNLOAD_LIMIT=50`（§9.2）。
- **usage 导出（D5）**：`GET /api/v1/usage/export`，教师 `usage:export`，CSV 仅 5 列元数据白名单，不含音频/转写/简历正文/密钥；`USAGE_EXPORT_ALLOWED_ROLES=teacher`。
- **Q5 三事件（D6-01）**：`AuthService.register` → `register`（按 user_id + event_type 幂等）、`ResumeService.create` → `resume_created`（每份一条）、`InterviewService` 进入 `completed` → `interview_completed`（每场一条）；三处复用 `build_runtime()` 创建的**唯一** `UsageEventStore`，写入异常只记 `usage_event_write_failed`（不含敏感内容），**不阻断**注册/简历/面试。`q5_three_events_recorded` 按「三类型齐全」判定；**T-11 已关闭**。

## 依赖状态（D3 已解决，D5 复核无回退）

D3 通过阿里镜像安装核心依赖 + Chromium；D5/D6/D7 环境确认 `python -m pip check` → `No broken requirements found.`（0）、`import fastapi, pydantic, httpx, playwright` → `ok`（0）。**T-07 / T-08 已完成**；D7 全量回归 **105 项**、OpenAPI 19 路径、HTTP 层四组、真实 PDF、前端 10 项静态资源、三事件端到端 CSV 退出码均 0（`docs/测试与证据登记.md` §13）。

## 约束

- 本期**不建数据库、不写 ORM 模型、不引入迁移框架**；未填任何真实密钥 / 账号 / 连接串；日志不打印密码、令牌、密钥、JD 原文、学生名单、简历正文或音频内容。
- 「每个师生」范围、企业下载方授权链依赖 T-02（Q6）；「整洁规范」「接近真实面试」「时间要求」判据依赖 T-02（Q8）；**上线（≤D6）前须给出书面判据，未到位即对应验收项按不通过记录**。
- 团队事实为 1 真人 + AI 辅助（T-10），AI 不是第二个人；外网发布与电脑/手机双端验证由项目负责人按 T-05 / **T-12** 执行。
- 题库测评依赖附录1，本期不纳入；五类交付物与 10+ 真人取证属 D6–D21；前端 P3 页面已在 D6-01 完成，**浏览器端 E2E 自动化不在本期范围**。
