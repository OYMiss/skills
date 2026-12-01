# AGY Herdr-Core Subtree Orchestrator (Codex / Claude Code)

这是一个用于 **Antigravity (AGY)** 的插件包：让 AGY 主会话直接使用 **`herdr-core` (`hc`)** 原生的子终端树（`hc run --bg --name <角色名>`）启动并管理 **Codex** 或 **Claude Code**，在 Herdr 中自动创建 Tab 并形成整齐的父子树，而不是把子任务塞进 AGY 内置的 `agy-subagents` 列表。

## 目录结构

```text
agy-codex-orchestrator/
├── README.md                                              # 本说明文档（架构、特性、安装与命令速查）
├── plugin.json                                            # AGY 插件元数据
├── rules/
│   └── AGENTS.md                                          # 全局路由规则（默认委托 hc 子树、禁止 invoke_subagent）
└── skills/
    └── codex-orchestrator/
        ├── SKILL.md                                       # 核心 Skill 指令与 hc 子树编排流程
        └── resources/
            ├── brief_template.md                          # AGY 给子终端的任务简报模板
            └── codex_session_preamble.md                  # 协作约定参考
```

## 核心特性

- **原生 `herdr-core` 子树与 Tab**：新开任何 Codex 或 Claude Code 均默认通过 `hc run --bg --name <角色名> ...`（不加 `--no-parent`）挂载在当前 `$HC_TERMINAL_ID` 下，在 Herdr 中自动创建 Tab，形成清晰可控的父子树。
- **首次建联询问默认模型**：首次新建子终端前先向用户确认使用的 Agent（Codex / Claude Code）与默认模型（及可选 effort / 沙箱偏好）；同一上下文中遇到配置或方向不明确时适当向用户确认。
- **长任务至少 30 分钟 timeout**：统一使用 `hc wait <角色名> --timeout 1800` 或 `hc wait --children all --timeout 1800` 阻塞等待结果；超时不杀进程也不重发任务，仅继续 `hc wait`。
- **稳定复用同一会话**：同一项目或角色的后续指令通过 `hc send <角色名>` 复用现有终端；不同任务或分工角色经用户同意后用新 `--name` 挂在子树下，不因上下文（context）太长主动新建会话。

## 前置依赖

- **Antigravity (AGY)**：支持插件目录 `~/.gemini/config/plugins/`
- **herdr-core (`hc`) 与 Herdr 桌面端**：用于创建与管理子树终端及 Tab
- **Codex CLI**（需支持 `--no-daemon`）和/或 **Claude Code CLI**

## 安装方法

将本目录内容复制到 `~/.gemini/config/plugins/codex-orchestrator/`（保留 `plugin.json`、`rules/`、`skills/`）：

```bash
mkdir -p ~/.gemini/config/plugins/codex-orchestrator
cp -R plugin.json rules skills ~/.gemini/config/plugins/codex-orchestrator/
```

## 常用 `hc` 命令速查

| 命令 | 说明 |
|---|---|
| `hc ls` | 查看当前所有活跃终端与父子树 |
| `hc templates` | 查看可用角色模板 |
| `hc run --bg --name <角色名> --cwd <项目> codex --no-daemon -m <model> "<简报>"` | 在子树下新建 Codex 终端并创建 Tab |
| `hc run --bg --name <角色名> --cwd <项目> claude "<简报>"` | 在子树下新建 Claude Code 终端并创建 Tab |
| `hc get <角色名>` | 查看子终端状态与 `first_message.sent` |
| `hc send <角色名> "<指令>"` | 复用当前子终端继续派发任务 |
| `hc wait <角色名> --timeout 1800` | 等待单个子终端结束本轮（至少 30 分钟） |
| `hc wait --children all --timeout 1800` | 等待当前会话下所有子终端完成本轮 |
| `hc read <角色名> --lines 100` | 读取子终端输出与历史 |
| `hc interrupt <角色名>` | 中断当前轮次（不杀死进程） |
| `hc kill <角色名>; hc rm <角色名>` | 结束并移除已完成的临时子终端 |
