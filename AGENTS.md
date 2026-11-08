# AI 编码规则入口

本文件供 Codex 使用。开始任何代码修改前，必须先阅读项目根目录的 `PROJECT_RULES.md`，并将其中规则视为本项目的强制约束。

同时阅读与当前任务相关的 `README.md`、`docs/执行计划.md`、`docs/决策记录.md` 以及模块内文档（`backend/README.md`、`frontend/README.md`）。

只读审查、规则/文档整理和不涉及接口的局部修复，按实际范围读取证据并执行匹配验证，不强制套用完整编码工作流；只有任务触发 `PROJECT_RULES.md` 的高风险评估或批准边界时才暂停请求用户选择。

工具调用约定见 `PROJECT_RULES.md` 第八章。

## 完成声明与证据

任何“已完成”“已修复”“已通过”“已验证”的声称，必须附随：所执行命令的原文、完整 stdout/stderr、退出码。缺少任一要素的完成声明，视为未完成。详见 PROJECT_RULES.md 1.6。

任何改动的总结必须写明任务标识，详见 PROJECT_RULES.md 1.7。

先读 PROJECT_RULES.md 文件头的「硬约束索引」，按任务定位小节，不需要通读全文。

规则正文统一维护在：`PROJECT_RULES.md`
