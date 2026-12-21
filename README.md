# AI 赋能职业发展和面试指导产品

面向高校人工智能及相关专业师生的职业成长 H5 应用：录入企业人才需求 → AI 分析岗位技能 → 技能自评 → 生成 A4 单页简历 → 语音模拟面试 → 人岗推荐与简历批量下载，全流程留痕可核查。

> 当前为**课程项目**，团队实际构成为 **1 名真人开发者 + AI 辅助工具**（AI 不是第二个人，不计入人数）。LLM 与语音均为 Mock，仅用于打通流程与合规链路。

## 文档入口

- [接口文档](docs/api/)：8 份契约（auth / jobs / skills / profile / resumes / interviews / recommendations / usage），共 19 条路径
- [后端说明](backend/README.md)：目录结构、启动方式、脚本用法
- [前端说明](frontend/README.md)：页面清单与静态资源约定
- [变更记录](CHANGELOG.md)：按任务标识记录的开发日志
- [.env.example](.env.example)：不含真实密钥的配置模板

> 需求基线、执行计划、决策记录、测试与证据登记、待完成事项、取证操作清单、部署清单、交付物模板属**内部过程文档**：仅本地留存，不随本仓库发布（`docs/` 下仅 `docs/api/` 对外）。代码注释中出现的 `docs/决策记录.md` 等引用指向这些本地文档。

## 技术方案

- 后端：Python 3.13 + FastAPI + Pydantic，框架无关业务层 + 适配层，统一响应信封 `{code, message, trace_id, data}`
- 存储：JSON 文件持久化（原子替换 + `fsync`，损坏 fail-closed），**不建数据库 / ORM / 迁移**
- 前端：静态 HTML + 原生 JS，零构建，由 FastAPI `StaticFiles` 同源托管（`frontend/static/`，9 个页面）
- AI：LLM / ASR / TTS 均为 **Mock**（Provider 抽象，可切 real）；推荐为规则算法，不用 LLM
- 简历 PDF：Playwright Chromium 真实渲染，固定 A4 单页；魔方风格三栏编辑器（模块列表 / 编辑 / 实时预览），支持姓名/联系方式/头像/结构化教育/实习/主题色（`RESUME-UI-01`）
- 取证支撑：`usage_event` 三事件埋点 + CSV 导出 + `backend/scripts/verify_q5_evidence.py` 只读核对
- 演示卡片：`skills.html` 的「技能差距 + 4 周学习路线图」；`me.html` 中**仅教师可见**的「人岗推荐看板」。二者均为**规则生成 / 需人工核对**，不调用 AI、不产生评分，不构成五/3 取证证据（首页测试看板已按 `UI-PROD-01` 移除）
- 全站主导航由 `js/nav.js` 统一渲染：未登录显示「首页 / 注册 / 登录」，登录后显示 7 个业务页并隐藏注册登录（`NAV-01`）
- 企业需求页内置 3 条**示例岗位**（非实时招聘信息，仅供演示），可一键带入 JD 分析，不写盘、不写 usage_event（`UI-PROD-01`）

## 配置安全

```powershell
Copy-Item .env.example .env
```

`load_settings()` 对**两项**做 fail-closed 校验：`SESSION_SECRET`、`LLM_API_KEY`。缺失、为空或以 `YOUR_` 开头即拒绝启动（这是设计行为，不是缺陷）。

- Mock 模式：`SESSION_SECRET` 用本机随机值，`LLM_API_KEY` 可用非真实占位值；`LLM_BASE_URL` / `LLM_MODEL` / `STT_API_KEY` / `TTS_API_KEY` 的 `YOUR_` 占位不参与校验
- 切 `LLM_PROVIDER=real` 或 `VOICE_PROVIDER=real` 前，必须替换为真实凭证
- 真实 `.env` 已被 `.gitignore` 忽略，**不得提交**；仓库里只有 `.env.example` 占位模板
- 前端无硬编码密钥，令牌仅存 `sessionStorage`（不写 `localStorage`）

## 设计原则

1. 前后端职责分离，敏感校验一律在后端执行。
2. AI 只给可追溯、可编辑的建议，不替代教师或企业做决定。
3. 匹配结果可解释，学生数据按角色与授权隔离（越权返回 401/403）。
4. 外部 AI / 媒体服务不可用时，岗位、自评、简历等核心数据仍可访问。
5. 语音为 Mock 时必须显式标注「需人工核对」，不得宣称真实 AI 面试。

## 🚀 本地启动（conda / Windows）

前置条件（只需一次）：

- Anaconda 已安装（本机位于 `D:\anaconda3`）
- 项目根目录存在 `.env`（见上一节）

```powershell
# 1) 创建并激活环境（Python 3.13）
conda create -n ai-career python=3.13 -y
conda activate ai-career

# 2) 安装依赖（默认源不可达时用阿里镜像；--no-cache-dir 避免写 C 盘 pip 缓存）
python -m pip install -r backend/requirements.txt -i https://mirrors.aliyun.com/pypi/simple/ --no-cache-dir

# 3) 首次导出 PDF 前安装 Chromium（本机已有缓存可跳过）
python -m playwright install chromium

# 4) 配置 .env（填 SESSION_SECRET；Mock 模式见「配置安全」；已存在则跳过本步）
Copy-Item .env.example .env

# 5) 启动
python -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```

启动完成后：

| 入口 | 地址 |
| --- | --- |
| 网页首页 | http://127.0.0.1:8000/ |
| 接口文档（OpenAPI） | http://127.0.0.1:8000/docs |
| 未登录校验（应返回 401） | http://127.0.0.1:8000/api/v1/auth/me |

停止服务：在终端按 `Ctrl+C`。

### 常见问题

- **Pylance 报「无法解析导入 fastapi / uvicorn」**：编辑器解释器没选对。`Ctrl+Shift+P` → `Python: Select Interpreter` → 选 `ai-career`（本机路径 `D:\anaconda3\envs\ai-career\python.exe`），再 `Developer: Reload Window`。代码本身没问题。
- **启动即报 `ConfigurationError: 敏感配置 SESSION_SECRET 缺失或仍为占位值`**：`.env` 还是模板原样。按「配置安全」填值；这是 fail-closed 的预期行为。
- **裸 `uvicorn ...` 跑起来但依赖版本不对 / PDF 报错**：说明命中了 PATH 里另一个 Python（本机是 `D:\anaconda3\Scripts\uvicorn.exe`，base 环境缺 playwright）。**统一用 `python -m uvicorn`**，或先 `conda activate ai-career` 确认 `where python` 指向环境内的解释器。
- **`Executable doesn't exist ... chromium`**：conda 环境里的 playwright 版本与已有浏览器不匹配，执行 `python -m playwright install chromium`。注意这一步默认下载到 `C:\Users\HP\AppData\Local\ms-playwright`（约 150 MB）；如需改到其他盘，先设置 `PLAYWRIGHT_BROWSERS_PATH`。
- **打开 `/docs` 是白屏**：FastAPI 默认从 `cdn.jsdelivr.net` 加载 Swagger UI，该域名在部分网络不可达。本项目已改为**本地自托管**（`frontend/static/vendor/swagger-ui/`），正常应能直接打开；若仍白屏，先确认这两个文件存在，再不行就直接看 `/openapi.json`（机器可读，包含全部 19 条接口）。
- **端口被占用**：换 `--port 8001`，或结束占用进程。启动失败时先看终端报错，不要先改代码。

## 本地开发约定

```powershell
# 全量测试（105 项单元 + 1 项浏览器 E2E = 106 项，退出码 0 才算通过）
python -m unittest discover -s backend/tests -p "test_*.py"

# 只跑某一组
python -m unittest discover -s backend/tests -p "test_d7_risk_check.py" -v

# 只跑浏览器 E2E：自动起 uvicorn（随机端口）+ headless Chromium，
# 走完注册/登录/简历/PDF/面试全链路，截图写入 docs/证据/（该目录不入库）
python -m unittest discover -s backend/tests -p "test_e2e_playwright.py" -v

# 取证证据核对（只读）
python backend/scripts/verify_q5_evidence.py
python backend/scripts/verify_q5_evidence.py --user-id usr_xxx --user-id usr_yyy
```

- 测试全部使用临时目录，**不写 `backend/.data/`**；本地自测产生的数据不得计入五/3 取证
- `backend/.data/` 是运行期数据目录，已被 `.gitignore` 忽略；重启/迁移必须保留。演示种子脚本写入**独立子目录**（如 `backend/.data/demo`），与根级真实取证文件物理隔离
- 接口或状态机有任何改动，先跑全量再提交；证据（命令 + stdout + 退出码）登记到内部文档 `docs/测试与证据登记.md`（本地留存，不入库）
- 不新增数据库 / ORM / 迁移框架；不写附录1 模块（爬虫、题库、画像、标杆库、教师端全班学情、学校端）

## 现场演示前准备（防白板 / 断网兜底）

```powershell
# 1) 注入演示种子数据（--data-dir 必填，脚本拒绝写入真实取证根目录）
python backend/scripts/seed_demo_data.py --data-dir backend/.data/demo

# 只读体检 / 重建
python backend/scripts/seed_demo_data.py --data-dir backend/.data/demo --check
python backend/scripts/seed_demo_data.py --data-dir backend/.data/demo --reset
```

脚本运行结束会打印一组 PowerShell 环境变量命令（7 个数据路径），逐行粘贴后再启动服务即可看到 5 个账号、3 个岗位、3 份简历与 3 场已完成面试。演示账号统一为 `demo_*`，密码 `Demo2026pass`。

> **⚠️ 演示数据不是取证证据**：`demo_*` 是自动化账号，不是真人用户；演示目录下的 `usage_events.json` 不构成 Q5 证据三件套，**不得用于五/3 验收**。真实取证文件仍在 `backend/.data/*.json`（根级），`verify_q5_evidence.py` 默认只读该路径。

**断网兜底**：所有请求带 8 秒超时；离线 / 断网 / 超时会在页面顶部显示可恢复提示，**保留登录态、不跳登录页**（只有服务端真 401 才会清令牌并跳转）。恢复网络后重新点击即可继续，提示条自动收起。

### 一键启动（推荐现场使用）

```powershell
# 在项目根目录、已激活 ai-career 环境的 PowerShell 窗口执行
.\start_demo.ps1

# 若想指定起始端口
.\start_demo.ps1 -Port 8010
```

脚本依次完成：① 注入 / 体检演示种子数据；② 打印并设置 7 个演示数据环境变量（**仅当前终端**，不写系统）；③ 启动 uvicorn。默认端口 `8000`，**若被占用会自动向后找空闲端口并打印实际地址**（本机 8000 常被 VS Code 端口转发占用）。按 `Ctrl+C` 停止服务，关闭窗口即丢弃环境变量。

> 若提示「无法加载文件，因为在此系统上禁止运行脚本」，先执行 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force` 再运行。

### 两张演示卡片如何验证

| 卡片 | 位置 | 操作 |
| --- | --- | --- |
| ② 技能差距 + 4 周路线图 | `/skills.html` | 先在 `/profile.html` 保存几条自评 → 回技能分析页粘贴含 Python / FastAPI / SQL / Docker 的 JD（或从 `/jobs.html` 点示例岗位的一键带入）→ 点「分析」，卡片显示交集（绿）、差集（红）与 4 周计划 |
| ① 教师端推荐看板 | `/me.html` | 用**教师账号**登录（如 `demo_teacher`）→ 页面底部出现看板 → 选岗位 → 点「查询推荐」→ 显示候选人、匹配依据与双色技能标签；可选「生成定制简历预览」 |

> 两张卡片均为**规则生成 / 需人工核对**，不调用 AI、不产生评分、不写 usage_event、不构成五/3 取证证据。教师看板仅 `role=teacher` 可见，学生登录看不到。首页原「系统状态 / 测试看板」已按 `UI-PROD-01` 移除，19 条路径的验证仍由后端测试断言覆盖。

## 项目状态

已完成（D1–D7）：

| 阶段 | 内容 |
| --- | --- |
| D1 | 框架定案 FastAPI、后端骨架、注册登录（R-01） |
| D2 | JSON 文件持久化、企业需求录入（R-02）、岗位技能分析（R-03） |
| D3 | 技能自评（二/4）、AI 简历 + 真实 PDF（二/5）、语音面试状态机 + 音频合规（二/6） |
| D4 | 推荐 / 定制简历 / 批量下载（二/7）+ 下载留痕 |
| D5 | 前端骨架与 P1/P2 页面、usage_event 导出、部署就绪清单 |
| D6 | Q5 三事件埋点（register / resume_created / interview_completed）、P3 页面 `resume.html` / `interview.html` |
| D7 | 取证前风险排查 6 项、取证脚本与操作清单、4 份交付物模板 |

最近一次全量验证：**110 项测试通过（109 项单元 + 1 项 Playwright 浏览器 E2E）/ OpenAPI 19 条路径 / 真实 PDF 1 页 / 前端资源 200 / 三事件 CSV `q5_three_events_recorded=true`**，退出码均为 0（详细记录见内部文档 `docs/测试与证据登记.md` §13–§15、§19–§20，本地留存）。

> **E2E 口径**：浏览器 E2E 用测试账号 `e2e_demo_01` 跑在 `127.0.0.1` 随机端口，证明的是技术链路可跑通，**不是真人取证、不是外网发布**，不计入五/3。

尚未完成（阻断验收，非"后续优化"）：

- **T-12 外网发布 + 电脑/手机双端验证**：未执行。未完成则「电脑手机均能操作」只能记「待双端验证」，不能记功能通过
- **T-13 ≥12 名真人用户取证 + 证据封存**：未执行。缺知情同意书（T-06）、外网地址（T-05），故「外网发布 + 10+ 真人用户」仍为不通过
- 五类交付物终稿、答辩排期（T-01）、Q6/Q8 书面判据（T-02/T-09）
- 附录1 模块、数据库 / ORM / 迁移：本期不做

门禁现状（16 条）：功能通过 3 / 功能通过但字面验收待判据 6 / 不通过 6 / 待双端验证 1。逐条判定见内部文档 `docs/执行计划.md` §1.1（本地留存）。

## 团队与范围

- **1 名真人开发者 + AI 辅助工具**：前后端、测试、文档均由同一人完成，AI 仅作开发辅助（代码生成、排查建议、文档整理）
- 课程要求若为「2 人组队、分工明确」，在当前事实下**不成立**，答辩主动如实说明，不虚构第二人
- 语音与大模型为 Mock，演示与答辩口径须与页面标注一致（「Mock 语音，需人工核对」）
