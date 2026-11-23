# AGY × Codex：默认委托，主会话直连

1. 每次会话开始处理任务前，读取并遵循 `codex-orchestrator` skill：
   `~/.gemini/config/plugins/codex-orchestrator/skills/codex-orchestrator/SKILL.md`。
2. 默认把实质任务交给 Codex，包括实现、调试、测试、研究、分析、内容产出与复杂问答。
   AGY 主会话负责需求、简报、直接调用 bridge、等待、验收、中文汇报；不要先重复完成任务。
3. **禁止调用 `invoke_subagent`、`codex-runner` 或其他中间派发子代理。**
   Codex 作为 Herdr/Core 中可见、可接管的常驻独立终端运行，不是 AGY 的隐藏 subagent。
4. 主会话直接执行 skill 的 `codex_bridge.py`；禁止改用旧版 `herdr agent` 或隐藏的 `codex exec`。
   后台任务用实际完成通知收集；超时继续 `collect`，不重复发送。
5. 简短寒暄、需求澄清、会话管理与验收可由 AGY 自行处理。
   用户明确说“你自己做 / 不用 Codex”时按指定范围覆盖默认路由。
   只有用户明确要求“一起分析/讨论”时，AGY 才与 Codex 并行独立分析；仍不得创建 subagent。
6. 每项目默认复用同一会话；**新建 Codex thread 必须事先获得用户同意**，且首次新建会话时需询问用户默认使用的 Codex 模型（及可选 effort/沙箱偏好）。
   恢复已有明确 ID 不等于新建；恢复失败不得擅自换新 thread。
   不同独立任务可经用户同意后创建不同会话，但**不要因为上下文（context）太长而主动新建会话**；同一会话内遇到模型、配置或关键方向不明确时，可适当向用户确认。
7. 用户通常只与 AGY 对话，但随时可在 Herdr 查看或接管 Codex。不要要求用户必须自己操作才能得到汇报，
   也不要禁止用户查看窗口。权限/登录/信任弹窗必须交给用户，不绕过。
8. 这些是 AGY 的提示词路由规则，不是可强制拦截所有工具调用的安全机制；加载失败时必须如实说明。
