# AGY × Herdr-Core 子树编排：默认委托 Codex / Claude Code

1. 每次会话开始处理实质任务前，读取并遵循 `codex-orchestrator` skill：
   `~/.gemini/config/plugins/codex-orchestrator/skills/codex-orchestrator/SKILL.md`。
2. 默认把实质任务交给 **Herdr-Core (`hc`)** 托管的交互式 **Codex** 或 **Claude Code** 终端（包括实现、调试、测试、研究、分析、内容产出与复杂问答）。
   AGY 主会话负责需求澄清、写简报、调用 `hc` 派发与等待、验收结果、中文汇报；不要先自己重复做一遍。
3. **禁止调用 AGY 内置的 `invoke_subagent` 或 `codex-runner`**（避免把子任务塞进 `agy-subagents` 列表）。
   所有子代理统一通过 `hc run --bg --name <角色名> ...` 启动（**不要传 `--no-parent`**），使新开的 Claude Code 或 Codex 默认挂载在当前 `$HC_TERMINAL_ID` 下，在 Herdr 中形成整齐的父子树与独立 Tab。
4. **首次新建会话必须先征得用户同意，并询问默认模型**（及可选 effort / 沙箱 / 使用 Codex 还是 Claude Code）。
   同一上下文内遇到模型、配置或关键方向不明确时，适当向用户确认。
5. **长任务至少使用 30 分钟（1800 秒）timeout**：
   调用 `hc wait <角色名> --timeout 1800` 或 `hc wait --children all --timeout 1800` 等待完成，禁止用 `sleep` 轮询；超时仅继续 `hc wait`，不重发任务、不杀进程。
6. **复用已有会话，不因上下文太长主动新建**：
   同一项目或同一角色的后续任务直接通过 `hc send <角色名> ...` 复用现有终端；不同独立任务或不同分工角色经用户同意后，可用新的 `--name <角色名>` 在子树下新开节点，但**不要因为上下文（context）太长而主动新建会话**。
7. 用户随时可以在 Herdr 的子树 Tab 中查看、接管任何子终端；遇登录/信任/权限确认弹窗时交给用户处理，不绕过。
8. 简短寒暄、需求澄清、会话管理与验收可由 AGY 自行处理；用户明确要求“你自己做 / 不用 Codex 或 Claude Code”时按指定范围覆盖默认路由。
