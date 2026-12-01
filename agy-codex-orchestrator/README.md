# AGY Herdr-Core Subtree Orchestrator

面向 **Antigravity (AGY)** 的轻量编排插件，通过 `herdr-core` (`hc`) 原生子终端树启动并管理交互式 **Codex** 与 **Claude Code** 终端，在 Herdr 中自动形成清晰的父子树与独立 Tab。

## 目录结构

```text
agy-codex-orchestrator/
├── README.md
├── plugin.json
├── rules/
│   └── AGENTS.md
└── skills/
    └── codex-orchestrator/
        └── SKILL.md
```

## 核心特性

- **原生 `hc` 子树与 Tab**：通过 `hc run --bg --name <角色名> ...` 启动子终端，自动挂载在当前 `$HC_TERMINAL_ID` 下，用户可在 Herdr Tab 中实时查看或接管。
- **首次建联确认模型**：新建子终端前先向用户确认使用的 Agent（Codex / Claude Code）与默认模型；同一上下文内遇到关键配置或方向不明确时适当向用户确认。
- **长任务至少 30 分钟 timeout**：统一使用 `hc wait <角色名> --timeout 1800` 或 `hc wait --children all --timeout 1800` 等待完成；超时后继续 `hc wait`，不重发也不杀进程。
- **稳定复用会话**：同一项目或角色的后续任务通过 `hc send <角色名>` 复用现有终端；不同任务或分工角色经用户同意后用新 `--name` 启动，不因上下文太长主动新建会话。

## 安装方法

```bash
mkdir -p ~/.gemini/config/plugins/codex-orchestrator
cp -R plugin.json rules skills ~/.gemini/config/plugins/codex-orchestrator/
```
