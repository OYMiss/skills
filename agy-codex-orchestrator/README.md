# AGY Codex Orchestrator

这是一个用于 **Antigravity (AGY)** 的插件包：让 AGY 主会话通过 `herdr-core`（`hc`）与 `codex_bridge.py` 直接管理并派发任务给一个**可见、常驻、可人工接管**的交互式 Codex 终端，而不是隐藏的 `invoke_subagent` 或一次性 `codex exec`。

## 目录结构

```text
agy-codex-orchestrator/
├── README.md                                              # 本说明文档（架构、特性、安装与命令速查）
├── plugin.json                                            # AGY 插件元数据
├── rules/
│   └── AGENTS.md                                          # 全局路由规则（默认委托 Codex、禁止 subagent）
└── skills/
    └── codex-orchestrator/
        ├── SKILL.md                                       # 核心 Skill 指令与接单流程
        ├── resources/
        │   ├── brief_template.md                          # AGY 给 Codex 的任务简报模板
        │   └── codex_session_preamble.md                  # 首次连接/恢复终端时发送给 Codex 的协作约定
        └── scripts/
            ├── codex_bridge.py                            # 核心桥接工具（Python 3.9+ 标准库实现）
            └── test_codex_bridge.py                       # bridge 单元测试
```

## 核心特性

- **可见且可接管的常驻终端**：每个项目绑定一个在 Herdr 桌面端可见的交互式 Codex 终端，AGY 负责写简报、派发、等待与验收，用户随时可查看或直接接管操作。
- **首次建联询问默认模型**：首次为项目新建 Codex 会话时，AGY 会先向用户确认默认使用的 Codex 模型（及可选的 reasoning effort / 沙箱模式）；同一上下文中遇到模型、配置或关键方向不明确时，也会适当向用户确认。
- **长任务至少 30 分钟 timeout**：`codex_bridge.py` 的 `run` 与 `collect` 默认 `--timeout 1800`（30 分钟），最大支持 `3600` 秒（60 分钟）；超时不会杀掉 Codex 也不会重发任务，仅通过 `collect` 继续收集结果。
- **稳定复用同一会话**：每项目默认复用同一会话；不同独立任务经用户同意后可创建不同会话，但不会因为上下文（context）太长或轮数较多而主动建议或轮换新会话。

## 前置依赖

- **Antigravity (AGY)**：支持插件目录 `~/.gemini/config/plugins/`
- **herdr-core (`hc`) 与 Herdr 桌面端**：用于创建并展示可见的交互式终端（`hc run --bg --no-parent -- codex --no-daemon ...`）
- **Codex CLI**：本地已安装并完成登录/配置
- **Python 3.9+**：`codex_bridge.py` 仅使用 Python 标准库，无需额外 pip 依赖

## 安装方法

将本目录内容复制到 `~/.gemini/config/plugins/codex-orchestrator/`（保留 `plugin.json`、`rules/`、`skills/`）：

```bash
mkdir -p ~/.gemini/config/plugins/codex-orchestrator
cp -R plugin.json rules skills ~/.gemini/config/plugins/codex-orchestrator/
```

> 注意：`SKILL.md` 与 `rules/AGENTS.md` 中的默认路径指向 `~/.gemini/config/plugins/codex-orchestrator/...`，安装到该路径即可直接生效；若安装到其他路径，同步修改 `SKILL.md` 与 `rules/AGENTS.md` 中的脚本引用路径即可。

## 常用 Bridge 命令速查

记 `BRIDGE=~/.gemini/config/plugins/codex-orchestrator/skills/codex-orchestrator/scripts/codex_bridge.py`：

| 命令 | 说明 |
|---|---|
| `python3 $BRIDGE status --dir <项目路径>` | 查看当前项目绑定的终端状态、thread ID、pending 状态 |
| `python3 $BRIDGE list` | 查看全局项目会话索引 |
| `python3 $BRIDGE run --new --title <标题> --model <模型> --dir <项目路径> --prompt-file <简报.md>` | 经用户同意并确认模型后，新建可见 Codex 会话并派发任务（默认 `--timeout 1800`） |
| `python3 $BRIDGE run --dir <项目路径> --prompt-file <简报.md>` | 复用当前项目已绑定的 Codex 会话继续派发 |
| `python3 $BRIDGE collect --dir <项目路径> --timeout 1800` | 不重发任务，继续等待并收集正在运行的任务结果 |
| `python3 $BRIDGE show --dir <项目路径>` | 在 Herdr 桌面中显示已绑定的 Codex 终端 tab |
| `python3 $BRIDGE reopen --dir <项目路径>` | 原终端已退出且无 pending 时，按已记录 thread ID 恢复终端 |
| `python3 $BRIDGE archive --dir <项目路径>` | 解绑当前项目与终端的关联（保留历史与旧终端） |
| `python3 $BRIDGE resolve --dir <项目路径> --note <核验记录>` | 人工核实异常/不确定状态后，经用户同意清除 pending 锁 |

## 运行单元测试

```bash
python3 -m unittest discover -s skills/codex-orchestrator/scripts -p "test_*.py"
```
