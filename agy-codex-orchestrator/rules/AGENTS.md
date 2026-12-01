# AGY × Herdr-Core 子终端编排规则

1. 处理实质任务前，读取 `codex-orchestrator` skill：
   `~/.gemini/config/plugins/codex-orchestrator/skills/codex-orchestrator/SKILL.md`。
2. 默认将实质任务（实现、调试、测试、研究、分析等）委托给 **`herdr-core` (`hc`)** 托管的交互式 **Codex** 或 **Claude Code** 终端。
   AGY 主会话负责澄清需求、编写简报、调用 `hc` 派发与等待、验收结果并汇报。
3. **禁止调用 AGY 内置的 `invoke_subagent`**。所有子代理统一通过 `hc run --bg --name <角色名> ...` 启动，默认挂载在当前 `$HC_TERMINAL_ID` 下，在 Herdr 中形成整齐的父子树与 Tab。
4. **首次新建子终端前须征得用户同意**，并询问默认使用的 Agent（Codex / Claude Code）及模型配置；同一上下文中遇到配置或方向不明确时，适当向用户确认。
5. **长任务等待至少 30 分钟（1800 秒）**：使用 `hc wait <角色名> --timeout 1800` 或 `hc wait --children all --timeout 1800`，禁止 `sleep` 轮询；超时后继续 `hc wait`，不重发任务、不杀进程。
6. **复用已有子终端**：同一项目或角色的后续任务通过 `hc send <角色名> ...` 复用现有终端；不同任务或不同分工角色经用户同意后用新 `--name <角色名>` 启动，**不因上下文（context）太长主动新建会话**。
7. 用户明确要求“你自己做 / 不用外部终端”时，按指定范围由 AGY 直接处理。
