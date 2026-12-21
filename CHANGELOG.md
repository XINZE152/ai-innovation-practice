# CHANGELOG

## [魔方风格简历] 2026-12-21 — RESUME-UI-01

- **任务标识**：`RESUME-UI-01`
- **范围**：AI 简历页由两栏表单改为魔方简历式三栏编辑器（模块列表 / 编辑区 / 实时 A4 预览）；新增姓名、电话、邮箱、GitHub、头像、结构化教育经历、实习经历、自我评价、主题色等**可选**字段；模板升级为魔方风格（顶部姓名/联系方式/头像 + 左侧色条章节 + 主题色）。
- **接口**：URL / Method / 权限 / 19 条路径**全部不变**；`docs/api/resumes.md` §9 增加变更记录。模板标识仍为 `fixed_a4_single_page_v1`；新增字段全部可选，旧记录无需迁移、渲染降级到旧字段（7.2）。
- **照片**：头像用 data URL，白名单 `image/png|jpeg|webp` + base64 严格解码 + 解码后 ≤2MB + 魔数校验；仅存本地 JSON，不进日志/审计，不上传外部。
- **新增文件**：`backend/tests/test_resume_ui.py`（T-TEST-20，4 项，登记于 `docs/测试与证据登记.md` §20）；`frontend/static/js/nav.js`（NAV-01，已提交）。
- **改动文件**：`backend/app/schemas/resumes.py`、`backend/app/services/resume_service.py`、`frontend/static/resume.html`、`docs/api/resumes.md`、`docs/测试与证据登记.md`、`CHANGELOG.md`。
- **证据**：`python -m unittest discover -s backend/tests -p "test_*.py"` → `Ran 110 tests ... OK` / 退出码 0（原 106 + 新增 4）；`Ran 4 tests / OK / 0` / `resume_ui_pdf_pages=1`；Playwright 真实浏览器走查 `MAGIC_RESUME_OK` / 0（三栏 8 模块、头像上传、结构化字段保存、预览含姓名/实习/主题色、PDF 下载）；测试登记自检 `未登记: []`。
- **验收口径**：本轮为界面与字段扩展，不改变门禁结论；T-12 / T-13 / 五/3 仍待项目负责人。

## [产品化界面收敛] 2026-12-21 — UI-PROD-01

- **任务标识**：`UI-PROD-01`（配套 `NAV-01` 已先期完成统一导航）。
- **范围**：按用户反馈收敛面向用户的界面——① 企业需求页内置 3 条示例岗位（非实时招聘信息），一键带入 JD 分析，不写盘、不写 usage_event；② 首页删除「系统状态 / 测试看板」（API 路径数 / 测试数 / E2E / Mock 模式），去掉 D6 / Mock Provider 字样；③ 全站清理接口名、字段名、状态机、provider/q8_pending/fixed_a4 等技术暴露文案，保留「需人工核对」合规标注。
- **未新增接口**：`create_app().openapi()` 仍 **19 条路径**（三处 19 断言未改）；未新增 Python 依赖；未新增测试用例（仍 **106 项**，仅改断言）；未改 `backend/.data/` 任何取证数据；后端业务契约（响应字段 `template` / `q8_pending` 等）保持不变，仅前端不再展示。
- **改动文件**：`frontend/static/js/nav.js`（NAV-01）、9 个页面 HTML、`backend/tests/test_e2e_playwright.py`（删状态卡断言、锚点改为「匹配依据」「A4 单页」、删输出字段 `status_api_count`）、`README.md`、`docs/测试与证据登记.md`、`docs/待完成事项.md`、`TodoList.md`。
- **证据**：`python -m unittest discover -s backend/tests -p "test_*.py"` → `Ran 106 tests ... OK` / 退出码 0；Playwright 实测示例岗位一键带入 JD、首页无测试看板、登录后 7 页导航一致；`create_app().openapi()` → 19 条路径。
- **验收口径**：本轮为界面产品化收敛，不改变门禁结论；T-12 / T-13 / 五/3 仍待项目负责人，演示数据不计入真人取证。

## [上线前优化] 2026-11-11 — PRELAUNCH-01

- **任务标识**：`PRELAUNCH-01`
- **范围**：外网穿透指导 + `.env` 固化 + 真实 LLM Provider + 分级超时 + 前端阶段性加载态 / 语音体验 + 一键写入技能自评。
- **未新增接口**：`create_app().openapi()` 仍 **19 条路径**（两处 19 断言未改）。未新增 Python 依赖（复用已在 `requirements.txt` 的 `httpx`）、未引入任何 npm 库、未新增测试用例（仍 **106 项**）、未改 `backend/.data/` 任何取证数据。
- **改动文件**：`backend/app/services/llm_provider.py`、`backend/requirements.txt`（仅注释口径）、`frontend/static/js/api.js`、`frontend/static/skills.html`、`frontend/static/resume.html`、`frontend/static/interview.html`、`docs/api/skills.md`（新增 §5 变更记录）、`docs/决策记录.md`（§7.2 步骤⑤ 更新）、`.env.example`（补 `TOKEN_TTL_SECONDS` 说明）。
- **契约**：`POST /api/v1/skills/analyze` 字段结构、URL、Method、权限、错误码均不变；仅 `provider` 可能返回 `real`、`source` 可能返回 `llm`、`degraded` 可能 `false`、`degraded_reason` 可能 `null`。超时 / 401 / 非 2xx / 响应不可解析一律降级为 `provider=mock` + `degraded=true` + `degraded_reason=real_provider_unavailable`，返回 200 而非 500。
- **回归修复**：`resume.html` 保存成功文案改为「保存成功，已生成简历…」，保留 `test_e2e_playwright.py::wait_for_function` 的「保存成功」断言子串。
- **证据**：`python -m unittest discover -s backend/tests -p "test_*.py"` → `Ran 106 tests ... OK` / 退出码 0；`path_count=19` / 0；`python -m pip check` → `No broken requirements found.` / 0；`node --check` 覆盖 api.js 与 3 个内联脚本 / 0；分级超时 8 例取值 / 0；RealProvider 成功 / 401 / 超时 / 坏 JSON 四情形内联验证 `ALL_ASSERTIONS_OK` / 0；一键写入合并无损验证 `NO_DATA_LOSS_OK` / 0。
- **阻塞（未执行）**：`.env` 的自动改写与只读脱敏核对均被本机安全检查拦截（未获授权），Agent 未重试、未绕过、未代填，也**无法核实该命令是否已落盘**。三项配置改由项目负责人按本轮对话给出的 PowerShell 步骤本地执行，登记为 `T-15`。
- **未做**：未把 `LLM_PROVIDER` 切为 `real`、未填任何真实凭证、未发起外部调用、未部署外网、未生成真人取证数据。

## [初始基线] 2026-11-07 — 启动基线初始化-01

- **任务标识**：`启动基线初始化-01`
- **路径**：方案 **B（延期至 D1–D21）**，经项目负责人书面授权采用；授权原文「我没有选，请生成推荐的方案并采用。」属于用户书面选择，非 Agent 自行裁决；据此解除上一轮 6.4 暂停。
- **变更类型**：首次创建项目基线文件（落盘前工作区仅 6 个既有文件，无 `README.md`、无 `docs/`、无代码）。
- **创建清单**：
  - `README.md`
  - `docs/需求基线.md`
  - `docs/决策记录.md`
  - `docs/待完成事项.md`
  - `docs/执行计划.md`
  - `docs/api/.gitkeep`
  - `.env.example`
  - `.gitignore`
  - `CHANGELOG.md`
  - `frontend/README.md`（前端空包占位说明）
  - `backend/README.md`（后端空包占位说明）
  - 目录：`docs/`、`docs/api/`、`frontend/`、`backend/`
- **本次未做**：未写业务代码、未定架构、未输出接口契约、未建数据库、未填任何密钥 / 账号 / 连接串、未安装依赖、未运行构建或测试、未部署、未调用外部服务；未重新发起 Q2/Q3/Q7 的 6.4 暂停。
- **依据**：`PROJECT_RULES.md` 第 6–18 行（硬约束索引）、第 36–38 行（1.6）、第 40–42 行（1.7）、第 314–381 行（第六章，本轮未触发暂停）、第 462–476 行（第八章）、第 479–481 行（第九章）。（**历史行号按当时 v1.7 记录**；自 v2.0 起一律按章节号引用，行号已废止。）

## [D1 开发启动] 2026-11-07 — D1-01

- **任务标识**：`D1-01`
- **范围**：后端框架定案 + 后端骨架 + R-01 注册登录完整实现（含接口契约）+ R-01 最小测试与登记。R-02/R-03、前端骨架、数据库均不在本轮范围。
- **框架定案**：FastAPI（6.2 五维轻量评判，结论 ✅ 可行，直接采用，未触发 6.4 暂停），见 `docs/决策记录.md` §6；账号存储采用内存字典，理由见 §6.3。
- **新增接口**（契约 `docs/api/auth.md`）：`POST /api/v1/auth/register`、`POST /api/v1/auth/login`、`GET /api/v1/auth/me`。
- **新增文件**：`docs/api/auth.md`、`docs/测试与证据登记.md`、`backend/requirements.txt`、`backend/README.md`（改）、`backend/app/`（main.py、config.py、core/errors.py、core/security.py、schemas/auth.py、services/auth_service.py、api/auth.py 及各 `__init__.py`）、`backend/tests/`（`test_r01_auth.py`、`__init__.py`）。
- **修改文件**：`docs/决策记录.md`（新增 §6）、`docs/待完成事项.md`（D1 状态更新 + T-07）、`README.md`（docs 索引与启动说明）、`CHANGELOG.md`（本节）。
- **验证**：`unittest discover` → 9 tests / OK / 退出码 0；`compileall` → 退出码 0；fail-closed 与依赖缺失命令 → 退出码 1（预期）。`pytest`/`uvicorn` 端到端因依赖未安装无法执行，已如实记录。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。

## [D3 开发] 2026-11-08 — D3-01

- **任务标识**：`D3-01`
- **第一优先：依赖问题已解决**。按顺序尝试 4 种方式并如实记录：默认源（退出码 1）→ 清华镜像（1）→ **阿里镜像（0，成功）** → 代理环境变量探测（存在，值按敏感信息不记录）+ 代理下默认源复跑（0）。版本：`python 3.13.14 / fastapi 0.162.2 / pydantic 2.14.3 / httpx 0.28.1 / pytest 9.2.0 / uvicorn 0.54.0`。追加 `playwright`、`python-multipart`，下载 Chromium（退出码 0）。**走分支 A**。
- **T-07 / T-08 已关闭**：D1/D2 六个接口 `httpx` 端到端、`create_app().openapi()`（15 条路径）、未登录 `/me` → 401 全部真实补跑通过（退出码 0）。**D4 门禁的 HTTP 层验证预计可通过**。
- **OpenAPI 实现修复**：依赖就绪后暴露 `ForwardRef('RegisterRequest') is not fully defined`（`from __future__ import annotations` + 函数内导入 Schema），把 Schema / `Principal` / `Envelope` 提升为模块顶层导入，`UploadFile` 用模块级条件导入。修复后 `openapi()` 生成 15 条路径。未改变任何对外契约。
- **PDF 引擎二选一**：WeasyPrint 安装成功但本机缺 `libgobject-2.0-0`（GTK 原生库）无法加载 → 否决；**采用 Playwright + Chromium**，真实渲染 A4 PDF 成功（`pdf_bytes=36242`、`pdf_pages=1`）。理由见 `docs/决策记录.md` §8.2。
- **第二优先（本轮同时处理二/4、二/5、二/6）**：
  - 二/4 技能自评：`docs/api/profile.md` + `profile_service.py` / `schemas/profile.py` / `api/profile.py` + 6 项测试；技能标签、熟练度 0–4、来源标记（本期只做 `self_assessment`）；契约标注题库测评依赖附录1、本期不纳入。
  - 二/5 AI 简历：`docs/api/resumes.md` + `resume_service.py` / `schemas/resumes.py` / `api/resumes.py` + 6 项测试；固定 A4 单页 HTML+CSS 模板、内容长度约束、渲染前页数估算、Playwright 真实 PDF 导出与 `count_pdf_pages()` 页数实测（1 页 ≤1.5）；契约标注「整洁规范」判据依赖 T-02（Q8）。
  - 二/6 语音面试：`docs/api/interviews.md` + `interview_service.py` / `voice_provider.py` / `schemas/interviews.py` / `api/interviews.py` + 7 项测试；状态机 `created→round_one→round_two→completed`、一面/二面问题分层与追问、Mock ASR/TTS、音频上传按 3.2.1 裁剪后四原则（录音前单独授权 / 音频不进审计 / 临时文件立即删除 / 生产门禁 fail-closed）；契约标注「尽可能接近真实面试」判据依赖 T-02（Q8）。
- **新增接口**：`PUT|GET /api/v1/profile/skills`；`POST /api/v1/resumes`、`GET|PUT /api/v1/resumes/{id}`、`GET /api/v1/resumes/{id}/html`、`POST /api/v1/resumes/{id}/pdf`；`POST /api/v1/interviews`、`GET /api/v1/interviews/{id}`、`POST /api/v1/interviews/{id}/answers`、`POST /api/v1/interviews/{id}/audio`。
- **新增文件**：`docs/api/profile.md`、`resumes.md`、`interviews.md`；`backend/app/services/profile_service.py`、`resume_service.py`、`interview_service.py`、`voice_provider.py`；`backend/app/schemas/profile.py`、`resumes.py`、`interviews.py`；`backend/app/api/profile.py`、`resumes.py`、`interviews.py`；`backend/tests/test_d3_http_e2e.py`、`test_d3_http_modules.py`、`test_d3_profile.py`、`test_d3_resumes.py`、`test_d3_interviews.py`。
- **修改文件**：`README.md`、`backend/README.md`、`CHANGELOG.md`、`.env.example`、`backend/requirements.txt`、`docs/决策记录.md`（§6.5 编号修正 + 新增 §8）、`docs/待完成事项.md`、`docs/执行计划.md`、`docs/测试与证据登记.md`（§9）、`backend/app/config.py`、`core/errors.py`、`core/security.py`、`api/auth.py`、`api/jobs.py`、`api/skills.py`、`main.py`、`services/runtime.py`、`services/storage.py`、`services/auth_service.py`、`tests/helpers.py`。
- **编号修正**：`docs/决策记录.md` 中与 §6.3 重复编号的小节改为 **6.5**，所有引用同步更新；Grep 复核无作为有效引用的旧编号残留（仅保留两处说明修正过程的历史文字）。
- **验证**：全量 `unittest discover` → **56 tests / OK / 退出码 0**；`compileall` → 0；HTTP 层端到端 8 项 → 0；真实 PDF 导出 → `pdf_real_pages= 1 pdf_bytes= 53493`；`Glob **/.data/**` → `No files found`。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。

## [D2 开发] 2026-11-07 — D2-01

- **任务标识**：`D2-01`
- **范围**：依赖就绪性处理 + 存储改 JSON 持久化 + R-02 企业需求录入 + R-03 AI 技能分析（含契约）+ 测试与登记；回补 D1 未完成的二/2、二/3 骨架。
- **D1 偏差补齐（本轮关闭）**：`docs/执行计划.md` D1 行原要求「按字面完整实现二/1、二/2、二/3 骨架」，D1 实际只完成 R-01（二/1）完整实现与契约，二/2、二/3 骨架未做。本轮已补齐 **R-02（二/2）与 R-03（二/3）的完整实现、契约与测试**；D2 计划中的二/4、二/5 顺延后续轮次。
- **依赖就绪性**：默认源与清华镜像 `pip install -r backend/requirements.txt` 均失败（退出码 1），判定依赖仍未就绪。R-01 / R-02 / R-03 的 HTTP 层端到端、`create_app().openapi()`、`require(perm)` 真实路由生效验证均**「待联网补跑」**，登记于 T-07 / T-08；**D4 门禁前必须有一次真实 HTTP 层验证**。业务层 29 项测试全部真实跑通。
- **存储改造**：内存字典 → JSON 文件持久化（`users.json` / `jobs.json`，临时文件 + fsync + `os.replace` 原子替换；文件不存在重建空库、损坏 fail-closed 拒绝启动），不引入数据库 / ORM / 迁移框架，不触发 6.4（理由见 `docs/决策记录.md` §6.5）；`.gitignore` 补 `.data/` 与 `*.json.tmp`。T-07 持久化风险关闭。
- **LLM Provider**：新增 `LLMProvider` / `MockProvider` / `RealProvider`，本期默认 Mock（关键词匹配兜底），真实 Provider 不可用自动切 Mock 并置 `degraded=true`（200，不返回 500）；切换方式见 `docs/决策记录.md` §7.2。`LLM_API_KEY` 仍为 `YOUR_LLM_API_KEY` 占位，RealProvider 未激活。
- **新增接口**（契约 `docs/api/jobs.md`、`docs/api/skills.md`）：`POST /api/v1/jobs`、`GET /api/v1/jobs/mine`、`POST /api/v1/skills/analyze`。
- **新增文件**：`docs/api/jobs.md`、`docs/api/skills.md`、`backend/app/services/storage.py`、`job_service.py`、`llm_provider.py`、`runtime.py`、`backend/app/schemas/common.py`、`jobs.py`、`skills.py`、`backend/app/api/jobs.py`、`skills.py`、`backend/tests/helpers.py`、`test_d2_jobs.py`、`test_d2_skills.py`、`test_d2_storage.py`。
- **修改文件**：`.env.example`、`.gitignore`、`CHANGELOG.md`、`README.md`、`backend/README.md`、`docs/决策记录.md`、`docs/待完成事项.md`、`docs/测试与证据登记.md`、`backend/app/config.py`、`core/errors.py`、`core/security.py`、`schemas/auth.py`、`api/auth.py`、`main.py`、`services/auth_service.py`、`tests/test_r01_auth.py`。
- **验证**：`unittest discover` → 29 tests / OK / 退出码 0；`compileall` → 0；降级验证 → 0；`create_app` 依赖缺失 → 1（预期）；`pip install` ×2 → 1。`Glob **/.data/**` → `No files found`（测试用临时目录，未污染工作区）。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。

## [D4 开发] 2026-11-08 — D4-01

- **任务标识**：`D4-01`
- **范围**：二/7 人岗推荐 / 定制简历 / 批量下载完整实现（含契约）+ **D4 门禁 16 条逐条判定** + 五类回归。前端骨架、附录1 模块、数据库 / ORM / 迁移框架均不在本轮范围。
- **环境确认（任务一.4）**：`python -m pip check` → `No broken requirements found.`（0）；`import fastapi, pydantic, httpx, playwright` → `ok`（0）。**D3 阿里镜像装的依赖仍可用、无回退**，无需重试 4 种安装方式。
- **推荐算法 6.1 轻量评判**：规则算法（技能标签交集 + 熟练度加权）✅ 可行，直接采用、不按 6.4 暂停；理由与五维对比见 `docs/决策记录.md` §9.2。Q2/Q3/Q7 维持已确认、未重新评判。
- **新增接口**（契约 `docs/api/recommendations.md`）：`POST /api/v1/recommendations/query`、`POST /api/v1/recommendations/custom-resume`、`POST /api/v1/recommendations/download`。
- **实现口径**：岗位技能复用 R-03 `MockProvider`（离线规则）；匹配度公式 `0.6*交集覆盖率 + 0.4*熟练度加权`；时间区间筛选（Q8 临时口径，默认不淘汰）；定制简历复用二/5 A4 模板、不编造经历；批量下载 zip（HTML 简历 + manifest）、逐份校验 `export_authorized`（默认 false，未授权排除）、单包 ≤50、写 `usage_event` 留痕（与 Q5 取证链不同用途、同一存储）。
- **统一错误信封修复**：D4 Schema 移除 `max_length/ge/le`（校验下沉到 service，避免规则分叉）；`create_app()` 增加 `RequestValidationError` 全局处理器，把框架原生 422 转成 `E_INVALID_PARAM` 统一信封。修复后超 50 人正确返回 `E_TOO_MANY_STUDENTS`。未改变 D1–D3 成功契约。
- **二/4 自评字段扩展（向后兼容）**：新增 `export_authorized`（默认 false）、`available_period`（Q8 临时口径）；旧数据缺失由 `_meta()` 归一，D3 六项自评测试全量回归通过。
- **新增文件**：`docs/api/recommendations.md`、`backend/app/services/recommendation_service.py`、`backend/app/schemas/recommendations.py`、`backend/app/api/recommendations.py`、`backend/tests/test_d4_recommendations.py`（12 项）、`backend/tests/test_d4_http_recommendations.py`（3 项）。
- **修改文件**：`README.md`、`CHANGELOG.md`、`.env.example`（补 `RECOMMEND_ALLOWED_ROLES` / `RECOMMEND_DOWNLOAD_LIMIT` / `USAGE_EVENTS_FILE`）、`backend/README.md`（见下）、`docs/决策记录.md`（§9）、`docs/待完成事项.md`（D4 状态 + D5 前判据硬要求）、`docs/执行计划.md`（**§1.1 门禁 16 条判定表 + §1.1.1 风险明细**，D4 行加门禁结论引用）、`docs/测试与证据登记.md`（§10）、`backend/app/config.py`、`core/errors.py`、`core/security.py`、`main.py`、`schemas/profile.py`、`services/profile_service.py`、`services/auth_service.py`、`services/resume_service.py`、`services/runtime.py`、`tests/helpers.py`、`tests/test_d3_http_e2e.py`（OpenAPI 15→18）、`tests/test_d3_http_modules.py`。
- **门禁结论**：功能通过 3 / 功能通过字面验收待判据 6 / 不通过 7；7 条不通过均为方案 B 时间轴 D5–D21 后续里程碑（前端 / 交付物 / 取证 / 答辩 / 观测），非本轮后端功能缺陷。详见 `docs/执行计划.md` §1.1。
- **验证**：环境确认 0；全量 `unittest discover` → **71 tests / OK / 0**；`compileall` → 0；`create_app().openapi()` → **18 条路径 / 0**；HTTP 层 `test_d3_http_e2e`(5) + `test_d3_http_modules`(3) + `test_d4_http_recommendations`(3) → 0；真实 PDF → `pdf_bytes=47135 / pdf_pages=1 / within_limit=True / 0`。`Glob **/.data/**` → 未创建。
- **顺手核查**：编号引用无错误（§6.3/§8.3/§8.4 均正确）；`.env.example` 已含 D3/D4 全部非凭证开关；T-01/T-02/T-09 在 D4 结束时仍未确认，已标注「D5 前必须给出判据，否则对应验收项按不通过记录」。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。

## [D5 开发] 2026-11-08 — D5-01

- **任务标识**：`D5-01`
- **范围**：前端骨架搭建 + 后端部署就绪（清单，不实际部署）+ usage_event 导出接口 + 排期重排 + 两处事实变更 + D5 门禁状态更新。
- **两处事实变更（不得回避）**：
  - **T-10 团队构成**：项目负责人确认「只有 1 个真人，AI 兼前后端」。五/1 字面「2 人组队」不再成立，登记 `docs/待完成事项.md` T-10（状态「已变更（1 真人 + AI）」）。**AI 是开发工具，不是第二个人、不计入人数**；README / 执行计划 / 需求基线 / backend README / frontend README 均按事实标注，未把 AI 写成第二个团队成员；答辩主动如实说明，评审方若要求严格 2 人则该项记不通过。
  - **排期重排**：原「D5 上线 / D5–D6 取证 / D6 封存」因 1 真人 + 前端未搭建不可执行，改为：前端骨架 + 核心页面 **≤D5**、上线 **≤D6**、首场取证（≥6 人）**≤D7**、补齐 ≥12 + 封存 **≤D8**、回访观测点 **D20**（D6 上线 + 14 天，落在 D21 内）、终稿答辩 **D21**（T-01 待确认）；回访窗口 **D9–D21**。更新 `docs/执行计划.md` §0/§1/§2、`docs/需求基线.md` §4（+ D5-01 口径注脚）、`docs/决策记录.md` §11。**五/3 与 Q5 三件套不删减、仅顺延**。
- **前端技术栈定案（6.1 轻量评判，不暂停）**：候选 A 静态 HTML + 原生 JS + fetch（零构建）/ B Vue3+Vite / C React+Vite，按 6.2 五维对比后 **✅ 可行 —— 采用 A**（本机有 Python+FastAPI 无 Node 构建链、Q3 H5 单套页面、单服务无 CORS、1 真人+AI 构建链越少越好）；写入 `docs/决策记录.md` §10。与 Q2/Q3/Q9 无实质冲突，不按 6.4 暂停、不重新评判 Q2/Q3/Q7。
- **前端新增文件（10 个）**：`frontend/static/index.html`、`register.html`、`login.html`、`me.html`、`jobs.html`、`skills.html`、`profile.html`、`css/app.css`、`js/api.js`、`js/auth.js`。P1（注册/登录/企业需求）+ P2（技能分析/技能自评）+ 我的页已完成；**P3 `resume.html` / `interview.html` 留 D6**，导航用不可点占位、不建死链。
- **前端安全**：无硬编码密钥、无 `innerHTML` 拼接用户数据（全用 `textContent`/`escapeHtml`）、令牌仅 `sessionStorage`（不写 localStorage / URL / 日志）、统一信封 + 401 跳登录；Grep 复核通过。
- **后端部署就绪**：`main.py` 增加 `_attach_frontend()`（`app.mount("/static", ...)` + `app.mount("/", ..., html=True)`，均在所有 API 路由之后注册以保证 `/api/v1/*` 优先）；`config.py` 新增 `FRONTEND_DIR` / `USAGE_EXPORT_ALLOWED_ROLES`；`.env.example` 补齐并确认覆盖 `SESSION_SECRET`/`LLM_API_KEY`/`STT_API_KEY`/`TTS_API_KEY`/`RECOMMEND_*`/`PDF_ENGINE`/`VOICE_PROVIDER`/`USAGE_EVENTS_FILE`/`FRONTEND_DIR`；产出 `docs/部署清单.md`（环境变量、生产启动、fail-closed、`.data/` 持久化、静态路径、T-05 判据、HTTPS、上线检查表）。**未实际外网部署**（项目负责人执行）。
- **usage_event 导出**：新增 `GET /api/v1/usage/export`（教师 `usage:export`、CSV），契约 `docs/api/usage.md`（2.1.1 完整模板），实现 `usage_service.py` / `api/usage.py` / `runtime.py` 接入（复用 recommendations 的**同一** UsageEventStore 实例）。导出只含 5 列元数据白名单（event_id/event_type/user_id/timestamp/result），不含音频/转写/简历正文/密钥，含 CSV 公式注入防护与 BOM。**如实登记 T-11**：Q5 三事件埋点尚未接入，当前 CSV 不构成 Q5 完整证据链，响应 `q5_three_events_recorded=false`；D7 首场取证前必须补齐。
- **新增文件**：`frontend/static/`（10 个前端文件）、`docs/api/usage.md`、`docs/部署清单.md`、`backend/app/services/usage_service.py`、`backend/app/api/usage.py`、`backend/tests/test_d5_usage.py`（7 项）、`backend/tests/test_d5_http.py`（3 项）。
- **修改文件**：`README.md`、`CHANGELOG.md`、`backend/README.md`、`frontend/README.md`、`.env.example`、`docs/执行计划.md`（§0/§1 D5–D8/§1.1 四/1+五/1/§1.1.2 状态变化表/§2 D9–D21）、`docs/需求基线.md`（§4 + 口径注脚）、`docs/待完成事项.md`（D5 状态表 + T-10 + T-11 + T-01/02/05/06 复查）、`docs/决策记录.md`（§10/§11）、`docs/测试与证据登记.md`（§11）、`backend/app/main.py`、`config.py`、`core/security.py`、`services/runtime.py`、`tests/test_d3_http_e2e.py`（OpenAPI 18→19）。
- **门禁状态变化**：四/1「不通过」→「**部分达成（待双端验证与完整页面）**」（证据路径：`frontend/static/` + `test_d5_http.py::test_01` GET / 与 /static/js/api.js 200）；五/1 结论字面不变但登记 T-10 前提变更；其余 14 条不变。`docs/执行计划.md` §1.1.2 给出与 D4 对比表。汇总：功能通过 3 / 功能通过字面验收待判据 6 / 不通过 6 / 部分达成 1。
- **验证**：环境确认 `pip check` + `import` → 0（依赖无回退）；全量 `unittest discover` → **81 tests / OK / 0**（71 + 10 新增）；`create_app().openapi()` → **19 条路径 / 0**；HTTP 层四组 `test_d3_http_e2e`(5)+`test_d3_http_modules`(3)+`test_d4_http_recommendations`(3)+`test_d5_http`(3) → 0；真实 PDF → `pdf_bytes=47135 / pdf_pages=1 / within_limit=True / 0`；前端静态资源 `GET /`=200、`/static/js/api.js`=200、`app.css`=200、API 优先 401；`compileall` → 0；`Glob **/.data/**` → 未创建。
- **修复记录**：`test_d5_usage.py::test_01` 初版把 `resume` 列为禁用子串，但 `resume_batch_download` 是合法事件类型名，属测试断言过宽；改为检查真正的敏感内容标识并保留「严格 5 列」结构断言，重跑 7 项 OK。冒烟脚本首版用 `t1`/`s1`（2 字符）不满足 `ACCOUNT_RE` 3–64 导致登录失败，属测试数据问题，核对规则后改用合法账号复跑通过。均非产品代码缺陷。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。

## [D6 开发] 2026-11-08 — D6-01

- **任务标识**：`D6-01`
- **范围**：补 Q5 三事件埋点（关闭 T-11）+ 补 P3 前端页面（`resume.html` / `interview.html`）+ 后端侧上线就绪确认 + 回归 + 门禁更新。**未实际外网部署**、未填真实凭证、未做浏览器端 E2E。
- **Q5 三事件埋点（T-11 关闭）**：
  - 新增 `backend/app/services/usage_events.py`：`UsageEventStore` 从 `recommendation_service.py` **迁出**（避免 `recommendation_service → resume_service → …` 的循环导入），并新增 `record_event()`（失败不阻断）与 `find()`（register 幂等）；`Q5_EVENT_TYPES` / `EVENT_FIELDS` 为唯一枚举来源。
  - 写入点：`AuthService.register` → `register`（按 `user_id + event_type` 去重）；`ResumeService.create` → `resume_created`（每份一条）；`InterviewService.answer` 使状态机进入 `completed` → `interview_completed`（每场一条）。
  - **单实例**：`build_runtime()` 创建唯一 `UsageEventStore` 并注入 auth / resumes / interviews / recommendations / usage_export，避免多个 `JsonKVStore` 缓存同一文件互相覆盖。
  - **失败不阻断**：写入异常只记 `usage_event_write_failed event_type=...`（不含账号/简历/音频/转写/密钥），业务响应保持不变。
  - **判定口径收紧**：`q5_three_events_recorded` 由 `any(...)` 改为 `all(...)`（三类型齐全才 true），只出现一两类时仍为 `false`，不夸大证据完整度。
- **P3 前端页面（新增 2 个）**：`frontend/static/resume.html`（title / summary / skills 多值 / projects 可增删 / education；`<iframe srcdoc>` 预览；PDF 从 `content_base64` 解码为 Blob 下载并展示 `pdf_pages` / `page_limit`；`E_RESUME_TOO_LONG` 直接展示服务端 `message`）、`frontend/static/interview.html`（状态机与轮次展示、`next_question` 驱动作答、音频上传前必须勾选 consent、展示 `transcript` / `degraded`、`production_enabled=false` 标注「Mock：需人工核对」、完成后只列 questions / answers 不做评分）。`index.html` 导航由不可点占位改为可点链接，首页新增两个快捷入口并更新提示文案。
- **文档**：`docs/api/usage.md` 头部标注 D6-01 更新（三事件已接入、`event_types` 枚举扩展、flag 判定改「齐全」，列结构不变、按 2.2.1 属向后兼容故不新增变更记录小节）；`docs/待完成事项.md` 新增 D6 状态表、T-11 关闭（含写入点 / 用例 / 退出码 / 端到端依据）、新增 **T-12**（上线执行与双端验证，待项目负责人）、T-01/T-02/T-05/T-06 复查为「D6 结束仍未确认」；`docs/执行计划.md` 新增 §1.1.3（四/1 → 待双端验证（页面已齐））与 D6 行说明（外网交付物本轮未达成）；`docs/部署清单.md` 新增 §0.1 逐项确认表、静态路径表更新、上线检查表标注后端侧已完成项；`docs/需求基线.md` §4 增补三事件与 D6 进展；`docs/决策记录.md` 新增 §12（迁出理由、幂等策略、失败不阻断、flag 口径、6.1 判断）；`docs/测试与证据登记.md` 新增 §12；`README.md` / `backend/README.md` / `frontend/README.md` / `.env.example` 同步。
- **验证**：环境 `pip check`（0）+ `import fastapi,pydantic,httpx,playwright`（0）；全量 `unittest discover -s backend/tests -p "test_*.py" -v` → **89 tests / OK / 0**；`create_app().openapi()` → **19 条路径 / 0**（未新增接口）；HTTP 层四组 5+3+3+3 全 OK / 0；真实 PDF → `pdf_bytes=53493 / pdf_pages=1 / within_limit=True / 0`；前端静态资源 10 项全部 200 / 0；三事件端到端 → `register 201 / resume 201 / interview 201（6 次作答 completed）/ export 200 / rows=4 / types=3 / flag=True / my_events=3 / all_rows_5_cols=True / 0`；`compileall` → 0。
- **门禁状态变化**：四/1 由「部分达成（待双端验证与完整页面）」→「**待双端验证（页面已齐）**」，**未写成功能通过**（电脑/手机双端验证属 T-12）；其余 15 条结论不变。汇总：功能通过 3 / 待判据 6 / 不通过 6 / 待双端验证 1。
- **修复记录（非产品缺陷）**：D4/D5 测试原假设「usage_events 只有下载留痕」（`count()==0/1`），埋点接入后注册即写 `register`；已改为按 `event_type` 精确过滤（`test_d4_recommendations.py::_download_events`、`test_d5_usage.py` 断言、`test_d5_http.py` 注释）。`test_d6_frontend.py` 初次把注释里的「不用 innerHTML / 不写 localStorage」判为违规，改为正则匹配实际赋值/访问后 3 项 OK。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。
## [D7 取证前准备] 2026-11-08 — D7-01

- **任务标识**：`D7-01`
- **范围**：取证前风险排查（6 项）+ 取证工具准备（后端脚本 + 操作清单）+ D8 交付物模板（4 份）+ 回归 + 门禁更新。**未执行取证**（T-12 未完成）、未填真实凭证、未外网部署、未做浏览器端 E2E。
- **前置结论（不伪造取证）**：T-12 仍为「待执行（项目负责人）」。客观证据：`backend/.data/` 目录**不存在**（无任何真实 JSON 数据）；`verify_q5_evidence.py` 对默认路径返回**退出码 2**；根目录 `.env` 仍为占位副本（7 处 `YOUR_`），`load_settings()` 抛 `ConfigurationError` 并 **fail-closed** 拒绝启动。故 **D7 取证未执行**。
- **取证前风险排查（6/6 通过，新增 `backend/tests/test_d7_risk_check.py`）**：
  - ① 三事件端到端：注册 → 简历 → 面试（6 次作答进 `completed`）→ 教师导出，该用户 3 条事件齐全、CSV 严格 5 列、`flag=true`；
  - ② 前端全链路：`/`、`/register.html`、`/login.html`、`/resume.html`、`/interview.html`、`/static/js/api.js`、`/static/css/app.css` 全 200，匿名 `/api/v1/auth/me` 仍 401（API 优先于静态挂载）；
  - ③ API 链路契约：`me 200 / resumes 201 / html 200 / audio 200 / interviews 201 / answers 200 / get 200`，四响应均 `code=OK` 且有 `trace_id`；
  - ④ 数据持久化：六个文件（users/jobs/profile/resumes/interviews/usage_events）重启后均可读回；把 `usage_events.json` 改为结构不合法 → `build_runtime()` 抛 `StorageCorruptedError`（不静默重建）；
  - ⑤ 音频合规：`consent=false` → 403 `E_AUDIO_CONSENT_REQUIRED`；`consent=true` → 200 且 `degraded=true`、`temp_file_purged=true`、`audio_tmp/` 残留 0；`production_gate.production_enabled=false`（`mock`）；
  - ⑥ 权限边界：匿名访问 `/auth/me`、`/resumes`、`/usage/export` 均 401；学生访问 `/recommendations/{query,custom-resume,download}` 与 `/usage/export` 均 403。
- **取证工具（新增）**：`backend/scripts/verify_q5_evidence.py` —— 只读核对每位用户三事件是否齐全，输出汇总表 + 每类事件首次时间（UTC），**退出码 0 齐全 / 1 缺项 / 2 文件不存在或损坏**；支持 `--usage-events`、可重复 `--user-id`、`--json`；复用 `UsageEventStore`（不另写解析逻辑），不打印音频 / 转写 / 简历正文 / 密钥。配套 `backend/tests/test_d7_verify_script.py`（7 项，含「文件 SHA-256 不变 + 目录不新增文件」的只读校验）。
- **取证操作清单（新增 `docs/取证操作清单.md`）**：首场前 8 项检查、每人 9 步操作与截图命名规范（`D7_<日期>_U<编号>_<步骤>_<端>.png`，文件名只含 U 编号）、事后三件套对齐、异常处置 7 条、禁止事项 6 条（不得编造用户 / 不得用测试账号冒充真人 / 不代签 / 不改数据凑数 / 不宣称真实 AI / 不写敏感内容）、记录表模板。**并纠正一处口径**：任务书「至少 3 题」不足以保证状态进入 `completed`（状态机一面 3 题 + 二面 3 题，且可能追加追问），唯一判定标准是接口返回 `state == "completed"`。
- **D8 交付物模板（新增 4 份，只给框架不填数据）**：`docs/交付物模板/项目测试报告.md`（范围 / 环境 / T-TEST-01～17 清单 / 汇总 / 缺陷 / 结论 / 1 真人 + AI 分工说明）、`精益画布.md`（9 模块 + 证据来源列 + 填写纪律）、`宣传视频脚本.md`（90 秒 7 段分镜 + 60 秒压缩版 + 素材清单 + Mock 标注要求）、`PPT大纲.md`（12 页 + 素材清单 + 预设问答）。
- **文档**：`docs/执行计划.md` 新增 **§1.1.4 D7 状态变化表**（四/1 与五/3 均**未前进**：五/3 明确写「D7 取证未执行，原因 T-12 未完成」）与 D7 行说明；`docs/待完成事项.md` 新增 D7 状态表、T-12 补 D7 复核的客观证据、新增 **T-13**（D8 补齐 ≥12 用户 + 封存，依赖 T-12）、T-01/T-02/T-05/T-06 复查为「D7 结束仍未确认」；`docs/测试与证据登记.md` 新增 **§13**（含 T-TEST-16/17 登记与修复记录）；`docs/需求基线.md` §4 增补 D7 进展与「D7 节点逾期」如实记录；`README.md` / `backend/README.md` 同步（目录树、测试数、脚本用法）。
- **验证**：环境 `pip check`（0）+ `import`（0）；全量 `unittest discover -s backend/tests -p "test_*.py" -v` → **102 tests / OK / 0**（D6 89 + 6 + 7）；`create_app().openapi()` → **19 条路径 / 0**（未新增接口）；HTTP 四组 5+3+3+3 全 `OK` / 0；真实 PDF → `pdf_bytes=53493 / pdf_pages=1 / within_limit=True / 0`；前端 10 项全 200 / 0；三事件端到端 → `answers=6 / state=completed / rows=4 / types=3 / flag=True / my_events=3 / all_rows_5_cols=True / 0`；`compileall` → 0；脚本自检：真实路径退出码 **2**、造数路径输出汇总表退出码 **1**（缺项）、脚本测试 7 项 `OK` / 0。
- **门禁状态变化**：**无前进**。四/1 维持「待双端验证（页面已齐）」，五/3 维持「不通过（D7 取证未执行）」；汇总与 D6 相同：功能通过 3 / 待判据 6 / 不通过 6 / 待双端验证 1。**未把「工具就绪」写成「取证完成」，未把模板写成交付物**。
- **修复记录（均为测试代码问题，非产品缺陷）**：`JobService` 无 `by_creator`（在 `JobStore` 上）→ 改 `jobs.store.by_creator`；test_03 断言了另一场面试 → 抽出 `_drive()` 对同一 `interview_id` 作答至 `completed`；`metadata.bytes` 是字节数非音频内容 → 断言改为 `audio/transcript/api_key/content/path` 不出现；另修 `test_04` 返回值触发的 `DeprecationWarning` 与 `VerifyScriptTests` 缺 `super().setUp()`。
- **证据与改动总结**：见本轮对话输出（按 1.6、1.7 与第五章模板）。

## [规则集本土化] 2026-11-08 — D7-02

- **任务标识**：`D7-02`
- **范围**：把 `PROJECT_RULES.md` 从「另一后端项目 v1.7」裁剪重写为**本项目 v2.0**；不改任何业务代码，不新增依赖。
- **问题**：原文件虽经 Q9 判定「裁剪后适用」，正文仍大量绑定另一仓库实体——`MySQL / SQLAlchemy / migrations/<domain>/ / scripts/check_migrations.py`、`backend-ci.yml` 与 6 个 job 白名单、`tests/` 273 文件基线、`GatewayCallRecord / GenerationAuditEvent / ai_voice_*`、`pyproject.toml / uv.lock`、Node 版 `process.env`、Express 与微信小程序示例。照它执行会得出与本项目事实相反的结论（例如「必须同批提交迁移 SQL」）。
- **主要变更**：
  1. **新增第零章「本项目事实基线」**：Python 3.13（conda `ai-career`）、FastAPI 0.162.2 + Pydantic 2.14.3、**JSON 文件存储（无数据库/ORM/迁移）**、静态前端零构建、Playwright PDF、Mock Provider、**unittest 102 项**、**无 CI**、19 条接口路径。规则与事实冲突时以事实为准。
  2. **7.2 由「数据库迁移强制」改为「数据文件结构变更」**：JSON 结构/字段/集合变更须兼容旧文件、**不得静默重建空库**（损坏必须 fail-closed）、同批更新契约、写明回滚、`JsonKVStore` 单实例约束；并声明「若引入数据库须先按第六章评判」。
  3. **7.1 由「测试文件与 CI 登记」改为「测试登记」**：去掉 Ruff/pytest 双处登记与 job 白名单，改为「新增/修改测试必须登记到 `docs/测试与证据登记.md`（T-TEST-xx）、登记前本地跑通退出码 0、不得写 `backend/.data/`、不得用 skip 掩盖失败」，并给出未登记测试的差集自检命令。
  4. **3.2.1 语音专项本土化**：改为本项目四条——密钥只在 `.env`、`audit_metadata` 只写白名单元数据、`AudioVault.purge` + `cleanup_expired(AUDIO_RETENTION_SECONDS)`、`production_gate()` fail-closed 且前端须标「Mock 语音，需人工核对」。
  5. **2.4 去 Node/SQL 残留**：依赖清单指向 `backend/requirements.txt`（明确本项目无 `pyproject.toml`/`uv.lock`）；示例换成注册请求体 + 统一信封；补「`JsonKVStore` 同文件只能一个实例」的踩坑约束。
  6. **2.1 / 2.1.1 补本项目硬约束**：契约以 `docs/api/*.md` 为准、OpenAPI 由代码生成、改接口须同步 19 条路径断言、Schema 必须模块顶层导入（避免 `ForwardRef` 破坏 OpenAPI）。
  7. **3.2 / 第四章 / 第五、六章示例本土化**：`process.env`→`.env`；`config/production.env`→`./.env.example`；orders/payments/express 示例→本项目接口；改动总结模板新增「0. 任务标识」小节；第四章补「本地生成值不等于真实凭证」。
  8. **第八章纠偏**：删除「禁止 `cd A && ...`」（与本项目实际执行环境冲突），改为「只读检索优先文件工具；构建/测试/安装等命令场景允许必要的前置 `cd`」；新增「**不伪造证据、不伪造数据**」（不编造真人用户、不用测试账号充数、不把工具就绪写成取证完成）。
  9. **引用方式统一为章节号**：废止行号引用，并同步修正 `docs/api/` 8 份契约、`docs/决策记录.md`（5 处）、`docs/待完成事项.md`、`docs/测试与证据登记.md`、`docs/api/interviews.md` 共 14 处引用；`CHANGELOG.md` 的历史条目保留原文并加注「历史行号按 v1.7 记录」。
- **未改动**：1.6 证据契约、1.7 任务标识、第六章评判框架（6.1–6.5）、第九章未完成事项规则、第八章其余约束，保持 v1.7 语义。
- **验证**：`wc -l PROJECT_RULES.md` → 502 行；章节结构 `## 零 … ## 十` 完整；`grep -rn "PROJECT_RULES.md.*第 [0-9]"` → 仅剩 `CHANGELOG.md` 一条历史记录（已加注）；业务代码与测试**零改动**，故未重跑 102 项（上一轮 D7-01 与 conda 迁移复跑均为 `Ran 102 tests / OK / 0`）。

## [离线文档与图标] 2026-11-08 — D7-03

- **任务标识**：`D7-03`
- **现象**：本地启动后 `GET /docs` 打开为**整页空白**（浏览器白屏），日志本身正常（`/`、静态资源 200，匿名 `/api/v1/auth/me` 401）。
- **根因**：FastAPI 默认 `/docs` 的 Swagger UI 资源来自 `cdn.jsdelivr.net`；本机 `curl` 该域名返回 `000`（不可达），同机 `registry.npmmirror.com` 返回 `200`。页面 HTML 正常返回，但 JS/CSS 拉不到 → 白屏。
- **处置**：
  1. 从 `swagger-ui-dist@5.34.1`（npmmirror 镜像）下载资源并入库：`frontend/static/vendor/swagger-ui/{swagger-ui-bundle.js, swagger-ui.css, LICENSE, swagger-ui-bundle.js.LICENSE.txt}`（共 1.9 MB，Apache-2.0，保留 LICENSE 合规）。
  2. `backend/app/main.py`：`FastAPI(docs_url=None, redoc_url=None)`，新增 `_attach_docs()` 注册 `/docs`（`get_swagger_ui_html` 指向本地 JS/CSS）与 `/favicon.ico`（307 → `/static/favicon.svg`）；两条路由 `include_in_schema=False`，**OpenAPI 仍 19 条路径**；vendor 资源缺失时返回极简说明页（含 `/openapi.json` 链接），不返回 500。
  3. 新增 `frontend/static/favicon.svg`，9 个页面的 `<head>` 补 `rel="icon"`，消除 `/favicon.ico` 404 噪音。
  4. `APP_VERSION` 0.6.0 → 0.7.0。
- **验证**：`python -m unittest discover -s backend/tests -p "test_d7_docs_offline.py" -v` → `Ran 3 tests / OK / 0`，stdout：`docs: 200 / js_bytes=1685697 / css_bytes=187576`、`pages=9 / svg=200 / ico=307`、`paths=19`；全量 `discover -p "test_*.py"` → **`Ran 105 tests` / `OK` / 退出码 0**。`/docs` HTML 已不含 `jsdelivr` / `unpkg` / `cdn.`。
- **文档同步**：`docs/测试与证据登记.md` 新增 §13.16（T-TEST-18 登记 + 资源清单）；`docs/部署清单.md` §5 静态路径表补 `/docs`、`/openapi.json`、vendor 资源、favicon；`README.md` 常见问题补「/docs 白屏」处置、测试数 102→105；`backend/README.md`、`PROJECT_RULES.md` 第零章/7.1 基线同步为 18 文件 / 105 项。
- **边界**：不新增业务接口、不改任何契约与状态机；`create_app().openapi()` 仍 19 条路径。

## [D8 暴露面收敛与验收复核] 2026-11-08 — D8-01

- **任务标识**：`D8-01`
- **范围**：公开仓库暴露面收敛（T-14）+ T-12 判定与分支选择 + D8 回归复核 + 答辩口径文档 + 门禁与待完成事项更新。**未外网部署、未填真实凭证、未做真人取证**。
- **T-12 判定（分支 B）**：D8 开始时与结束时 T-12 均为「待执行（项目负责人）」。客观证据：`backend/.data/` 不存在；`verify_q5_evidence.py` 退出码 **2**；无 uvicorn 进程、8000 端口无监听（80/443 由无关软件 Steam++ Accelerator 占用）；`.env` 仍为 Mock 口径。故 D8 补齐与封存**无法执行**，按约定走**分支 B**：五/3 如实记**不通过**（原因具体化为「D8 补齐未执行」），并产出 `docs/答辩口径.md`。**D8 节点（≤D8 24:00）逾期，如实登记于 T-13。**
- **暴露面收敛（T-14，关闭）**：`git rm --cached` 移除 17 项内部文档（3 份 `AI*.docx`、`PROJECT_RULES.md`、`AGENTS.md`、`CLAUDE.md`、`docs/需求基线.md`、`docs/执行计划.md`、`docs/决策记录.md`、`docs/待完成事项.md`、`docs/测试与证据登记.md`、`docs/取证操作清单.md`、`docs/部署清单.md`、`docs/交付物模板/`×4）；`.gitignore` 新增「内部过程文档与评估材料」段（`AI*.docx` / `PROJECT_RULES.md` / `AGENTS.md` / `CLAUDE.md` / `/docs/*.md` / `/docs/交付物模板/`）——**只忽略不删除，本地文件全部保留**。跟踪文件 **109 → 92**，`git ls-files` 复核无残留。README 文档入口收敛为 `docs/api/` 8 份契约 + 模块说明 + `CHANGELOG.md` + `.env.example`。
- **未消除的暴露（如实告知）**：首版提交 `be85c5c` 在 Git 历史中**仍含这 17 个文件**；本轮未重写历史、未 force push。
- **答辩口径（新增 `docs/答辩口径.md`）**：16 条逐条口径 + 五/3 专项说法（结论句 / 已完成 vs 缺口 / 补救四步 / 禁止说法）+ 五/1「1 真人 + AI」口径 + 本地演示脚本 + 12 条预设问答 + 证据索引 + 3 句保底话术。
- **验证**：`pip check`（0）+ `import`（0）；全量 `unittest discover -s backend/tests -p "test_*.py"` → **105 tests / OK** / 退出码 **0**；`create_app().openapi()` → **19** 路径 / `APP_VERSION` 0.7.0 / 退出码 0；`verify_q5_evidence.py` 默认路径 → **退出码 2**（无数据，符合预期）。**未新增测试用例**，前两项由既有用例覆盖并同时通过。
- **门禁状态变化**：**无前进**。四/1 维持「待双端验证（页面已齐）」；五/3 维持「不通过」（原因由「D7 取证未执行」更新为「D8 补齐未执行」）；五/2 维持不通过（交付物仍为模板）。汇总与 D7 相同：功能通过 3 / 待判据 6 / 不通过 6 / 待双端验证 1。**未把「本轮无退步」写成「本轮有进展」。**
- **文档**：`docs/待完成事项.md`（D8 状态表 + T-14 + T-12/T-13 的 D8 复核记录）、`docs/执行计划.md`（**§1.1.5 D8 状态变化表** + D8 行说明）、`docs/测试与证据登记.md`（**§14**）、`README.md`（文档入口收敛）、`.gitignore`、本文件。以上 docs 除 `docs/api/` 外**均为本地留存、不入版本库**。
- **证据与改动总结**：见本轮对话输出（按项目规则 1.6、1.7 与第五章模板）。

## [浏览器 E2E] 2026-11-08 — E2E-01

- **任务标识**：`E2E-01` ｜ 新增 `backend/tests/test_e2e_playwright.py`（T-TEST-19）。
- **范围**：首次真实 Chromium 浏览器点击 E2E；**未改任何业务代码、契约、前端 HTML/JS/CSS**（元素均已具备 id，动态项目输入框用结构选择器定位，未新增 `data-testid`）。
- **实现**：`setUpClass` 起真实 `uvicorn` 子进程（随机空闲端口，同时托管 `frontend/static/` 与 `/api/v1/*`）+ `chromium.launch(headless=True)`；`tearDownClass` 关闭浏览器、终止服务、清理临时数据/日志/PDF。
- **链路与点击**：`/`（首页 200）→ `/register.html` `#submit-btn` → `/login.html` `#submit-btn`（`wait_for_url("**/jobs.html")`，前端既有逻辑跳 jobs 页，再回首页验证登录态）→ `/resume.html` `#add-skill-btn`×2 / `#add-project-btn` / `#save-btn` / `#pdf-btn` → `/interview.html` `#start-btn` / `#answer-btn`×6 至 `completed`。
- **数据隔离**：7 个数据文件 + 音频目录经环境变量指向 `TemporaryDirectory`；密钥动态生成、LLM/VOICE 强制 mock；`backend/.data/` 复核仍不存在。下载的 PDF（58,696 B，`%PDF-` 头）存临时目录并随清理删除。
- **Q5 验证**：浏览器内 `GET /auth/me` 取 `user_id` → **直接读**临时 `usage_events.json` 断言 `{register, resume_created, interview_completed}` 各一条、5 列白名单 → `UsageEventStore` 交叉解析 → `verify_q5_evidence.py --usage-events …` **退出码 0**。
- **截图（3 张，本地留存不入库）**：`docs/证据/E2E_截图_登录成功.png`、`E2E_截图_简历预览.png`、`E2E_截图_面试完成.png`；`.gitignore` 新增 `/docs/证据/`。
- **验证**：`playwright 1.64.1` + `chromium-1248`（本机已有，未重新下载到 C 盘）；`pip check` 0、`compileall` 0；E2E 单跑 `Ran 1 test / OK / 0`；**既有 105 项 `OK / 0`（无变化）**；全量 discover `Ran 106 tests / OK / 0`。
- **边界（重要）**：E2E 用测试账号 `e2e_demo_01`、跑在 `127.0.0.1` headless，**不是真人、不是外网发布**；截图与事件只证明技术链路可跑通，**不计入五/3 取证、不替代 T-12 / T-13，门禁结论不变**（四/1 待双端验证、五/3 不通过）。
- **文档**：`docs/测试与证据登记.md` §15（T-TEST-19、命令原文与退出码、截图清单、隔离与清理复核）、`docs/待完成事项.md`（E2E-01 状态与「不得计为取证」口径）、`docs/答辩口径.md`（新增 Q13）、`README.md`（测试数 105→106 与 E2E 运行方式）、`.gitignore`。

## [演示防翻车 批次 1] 2026-11-09 — CODE-REVIEW-01-B1

- **任务标识**：`CODE-REVIEW-01-B1` ｜ 依据《项目优化清单与实施方案》批次 1（#1 / #4 / #3 / #5 / #6）。**未改后端业务代码、未新增 HTTP 路由、未新增测试用例**（总数仍 106）。
- **#1 演示种子数据**：新增 `backend/scripts/seed_demo_data.py`。强制 `--data-dir`（缺省拒绝、拒绝真实取证根目录 `backend/.data`、拒绝仓库根目录及其祖先）；`--check` 只读体检、`--reset` 仅在有 `DEMO_SEED_MARKER.json` 时删除脚本自己生成的 6 个 JSON（不递归删目录）。**严格走 service 层**：`build_runtime(load_settings(env=…))` 全脚本只调一次 → `auth.register/login` + `tokens.verify` 还原 `Principal` → `jobs.create` / `profile.put` / `resumes.create` / `interviews.create|answer`。造 5 账号（教师/3 学生/校友）+ 3 岗位 + 3 自评 + 3 简历 + 3 场 `completed` 面试，11 条 usage_event 全部落在演示目录。
- **隔离与红线**：`demo_*` 账号显式标注**不是真人**；演示目录写 `DEMO_SEED_MARKER.json`；真实取证文件仍在 `backend/.data/*.json`（根级，复核**不存在**）；`verify_q5_evidence.py` 默认路径仍退出码 **2**，五/3 结论不变。脚本打印 PowerShell 5.1 可用的 7 个数据路径环境变量命令。
- **#4 断网/超时兜底**：`frontend/static/js/api.js` 加入 `AbortController` + 8s 超时、`navigator.onLine` 离线判定、`E_OFFLINE / E_NETWORK / E_TIMEOUT` 三类网络错误与顶部可恢复提示条（`showNetworkBanner` / `hideNetworkBanner`，只用 `textContent`）、成功请求自动收起；**只有真 401 才 `redirectToLogin()`**。`frontend/static/js/auth.js::initNav` 改为：真 401 才 `clearToken()` + 跳转；网络类错误**保留令牌与当前页面**，仅在导航栏提示「网络暂不可用（登录态已保留）」。所有页面「提交中…」的禁用态不再可能永久悬挂。
- **#3 错误提示强化**：`frontend/static/css/app.css` 为 `.msg-error` / `.msg-ok` 增加红/绿底色、左边框、加粗与状态符号；新增 `.net-banner` 顶部提示条样式。未改任何 id 与提示文案。
- **#5 / #6 文案与空状态**：`me.html` 删除「简历与面试页面将在 D6 上线」过时表述，补齐 AI 简历 / 模拟面试的导航与快捷入口；`jobs.html` / `profile.html` / `skills.html` 空列表改为带「去录入 / 去添加 / 去粘贴 JD」一键跳转的空状态卡（`app.css` 新增 `.empty-state` / `.empty-action`）。
- **E2E 回归增强**：`backend/tests/test_e2e_playwright.py` 在原有用例末尾追加**断网断言**（不新增用例）：`context.set_offline(True)` 后调用 `initNav(true)`，断言 `E_OFFLINE`、令牌长度不变、URL 仍 `/interview.html`、出现「登录态」提示；恢复网络后提示条自动收起。
- **验证（全绿）**：前端安全自检 `test_d6_frontend.py` 3 项 `OK / 0`；E2E `Ran 1 test / OK / 0`，stdout 含 `offline_code=E_OFFLINE / offline_token_kept=true / offline_url_kept=true`；**全量 `Ran 106 tests / OK / 退出码 0`**；种子脚本注入 0、`--check` 0、拒绝路径退出码 2、`--reset` 重建 0。
- **文档**：`README.md`（现场演示前准备、断网兜底、修正两处过时表述）、`CHANGELOG.md`（本节）、`docs/测试与证据登记.md` §16、`docs/待完成事项.md`（批次 1 状态与 T-12 证据口径细化）、`docs/答辩口径.md`（Q14 演示数据口径）。

## [UI 美化与交互 批次 2] 2026-11-09 — CODE-REVIEW-01-B2

- **任务标识**：`CODE-REVIEW-01-B2` ｜ 覆盖《项目优化清单与实施方案》#7 / #8 / #9 / #10 / #18。**未改任何 HTML id、未改报错与核心按钮文案、未改后端业务代码、未新增测试用例**（总数仍 106）。
- **#7 主题升级**：`frontend/static/css/app.css` 重写设计令牌（科技蓝 `#2563eb` 主色 + 深灰文字 + 浅灰背景、统一 `--radius` / `--radius-sm`、两级阴影、过渡曲线）；`.card` 加轻微阴影与 hover 层次；`.hero` 改为蓝色渐变 + 白色标题 + 悬浮式快捷入口；标题 25px / 正文 15px / 行高 1.7，容器与卡片留白加大。零构建、无外部字体与 CDN。
- **#8 按钮反馈与 Loading**：新增 `frontend/static/js/ui.js`（`setLoading` / `attachCounter`，全部 DOM 操作只用 `createElement` / `textContent`，保留按钮原文案）；全局按钮加 `:hover` 阴影、`:active` 缩放、`:focus-visible` 轮廓；纯 CSS `.spinner` 转圈动画（含 `prefers-reduced-motion` 降级）。所有表单提交按钮（注册 / 登录 / 企业需求 / 技能分析 / 技能自评 / 保存简历 / 提交作答）改为 Loading 态，另覆盖「导出 PDF」「开始一面」。7 个页面引入 `ui.js`。
- **#10 移动端**：新增 `@media (max-width: 600px)`：`.row` 强制单列、导航 `overflow-x:auto; white-space:nowrap` 且 9 个入口均可横滑、输入框/按钮触控区 ≥44px、容器与卡片留白收紧；`resume.html` 预览 iframe 由写死 `520px` 改为 `60vh / min 320px / max 520px`。
- **#9 字数统计**：`jobs.html` / `skills.html`（JD `0 / 20000`，不足 30 字提示）、`resume.html`（简介 `0 / 400`）、`interview.html`（作答 `0 / 4000`）右下角显示实时字数；`ui.js` 用 `.field-wrap` + `.char-counter` 实现，不改 textarea 的 id / name / maxlength / 值。
- **#18 一键启动**：新增根目录 `start_demo.ps1`（UTF-8 BOM，PowerShell 5.1 语法校验通过）：注入/体检演示数据 → 打印并设置 7 个 `$env:` 变量（仅当前进程）→ 启动 uvicorn。默认 `--port 8000`，**端口占用自动向后避让并打印实际地址**；`-Port` 可指定起始端口；修正中文输出编码。
- **端到端实测**：本机 `8000` 被 VS Code 端口转发占用 → 脚本自动改用 `8001`；`GET /` 200、`POST /api/v1/auth/login`（`demo_teacher`）返回 `code=OK`、`GET /api/v1/usage/export` 200（`row_count=11`），证明环境变量确实指向演示目录；验证后已停止服务，**无残留进程**。
- **验证（全绿）**：前端安全自检 `Ran 3 tests / OK / 0`（含 10 项静态资源 200 与敏感串扫描）；**E2E `Ran 1 test / OK / 0`**（`q5 三事件齐全 / pdf_bytes=58696 / offline_token_kept=true`），并重生成 `docs/证据/E2E_截图_{登录成功,简历预览,面试完成}.png`；**全量 `Ran 106 tests / OK / 0`**。另用一次性 Playwright 脚本在 375×812 视口实测：导航 `overflowX=auto / whiteSpace=nowrap / 9 个链接`、无横向溢出、`.row` 为 `column`、输入框高度 44px。
- **文档**：`README.md`（一键启动使用说明）、`CHANGELOG.md`（本节）、`docs/测试与证据登记.md` §17、`docs/待完成事项.md`（批次 2 状态）。
- **边界**：批次 2 只提升观感与交互，**不产生任何验收证据**；门禁结论不变（四/1 待双端验证、五/3 不通过）。

## [功能对标 ①②③ 落地] 2026-11-09 — FEATURE-GAP-01

- **任务标识**：`FEATURE-GAP-01` ｜ 依据《功能对标与优化清单》第五部分推荐，对标 4 个 GitHub AI 求职项目的 README（只读，未引用源码）。**未新增后端路由（仍 19 条）、未改任何现有 HTML id 与关键文案、未新增测试用例（仍 106）、未改后端业务代码**。
- **① 教师端推荐看板**：`me.html` 底部新增 `#teacher-board`，由 `Auth.me()` 判 `role=teacher` 才 `removeAttribute('hidden')`。`GET /jobs/mine` 填岗位下拉 → `POST /recommendations/query` 渲染候选人（姓名 + `match_score` + 绿色 `matched_skills` / 红色 `missing_skills` 标签 + 导出授权/时间段）→ `#board-algo` 直接显示 `algorithm.name / formula / provider / period_filter_applied / q8_pending`（透明度）；可选 `POST /recommendations/custom-resume` 用 `iframe.srcdoc` 隔离渲染服务端模板 HTML。
- **② 技能差距 + 4 周路线图**：`skills.html` 分析结果卡下方新增 `#gap-card`（`.span-2`）；把 `POST /skills/analyze` 的技能名与 `GET /profile/skills` 的 `skill_name` 在前端做大小写无关集合运算，渲染交集/差集；差集按前端固定 4 周模板生成模拟计划。分析结果用 `sessionStorage` 缓存（键 `career_last_jd_skills`），**全程未用 localStorage**；所有 DOM 用 `createElement` + `textContent`。
- **③ 首页系统状态看板**：`index.html` 新增 `#system-status-card`，`fetch('/openapi.json')` 动态取路径数（实测 19 条），静态登记「106 项测试 / E2E Passing / Mock Provider 演示版」，底部注「最近一次本地回归时间：2026-11-09（D9）」。
- **样式**：`css/app.css` 新增 `.status-* / .gap-* / .board-* / .card[hidden] / .board-frame[hidden]` 系列，沿用既有设计令牌；`textarea` 增加 `padding-bottom` 避免字数统计压字；手机端状态网格 2 列、差距双列改单列。
- **红线遵守**：三张卡片均带「规则生成 / 需人工核对」标记；无 `innerHTML` 赋值、无 localStorage 实际访问、无占位/形似密钥串；Mock 标注未删；看板不触发 `/recommendations/download`，不写任何 usage_event。
- **E2E 取证扩展**（`backend/tests/test_e2e_playwright.py`，**仍是 1 个用例**）：新增断言 `#status-api-count` 实时为「19 条」、状态卡含标注；新步骤在 `skills.html` 保存自评 + 分析 JD → 断言 4 周路线图 4 条、交集/差集非空 → 截图 `E2E_截图_技能差距.png`；注册 `e2e_teacher_01` 教师并创建演示岗位 → 断言 `#teacher-board:not([hidden])`、`#board-algo` 含 `q8_pending`、双色标签存在、定制简历 iframe `srcdoc` 非空且模板名正确 → 截图 `E2E_截图_教师看板.png`。原有三张截图同时重新生成。
- **验证（全绿）**：E2E `Ran 1 test / OK / 0`，stdout 含 `status_api_count=19 条 / gap_roadmap_weeks=4 / teacher_job_id / board_candidates=1`；**全量 `Ran 106 tests / OK / 0`**；前端安全自检 3 项 `OK / 0`；`create_app().openapi()` 仍 **19 条路径**。
- **截图**：`docs/证据/E2E_截图_{登录成功,简历预览,面试完成,技能差距,教师看板}.png`（本地留存不入库）。
- **边界**：本批次不产生任何验收证据，演示/E2E 数据不计入五/3；门禁结论不变（四/1 待双端验证、五/3 不通过）。
