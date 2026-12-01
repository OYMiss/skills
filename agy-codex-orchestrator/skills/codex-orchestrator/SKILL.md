---
name: codex-orchestrator
description: >-
  Orchestrate interactive Codex and Claude Code terminals as a clean parent-child
  subtree in Herdr using herdr-core (`hc run --bg --name <role>`).
---

# Herdr-Core 子终端编排

## 核心规范

1. **统一使用 `hc` 子终端树**：
   - 不使用 `invoke_subagent`。
   - 启动任何 **Codex** 或 **Claude Code** 均使用 `hc run --bg --name <角色名> --cwd <项目路径> ...`（挂载在当前 `$HC_TERMINAL_ID` 下，自动创建 Herdr Tab 与父子树）。
2. **默认使用自动批准（Auto）模式**：
   - 除非用户明确要求只读（`read-only`）或手动逐条确认，启动子终端时默认开启自动批准模式，避免运行过程中频繁弹窗阻塞、打断用户：
     - **Codex**：使用 `-a never`（需要跨项目目录写入或调用 `hc send` 时使用 `--dangerously-bypass-approvals-and-sandbox`）。
     - **Claude Code**：使用 `--dangerously-skip-permissions`（或 `--permission-mode bypassPermissions`）。
   - 不要让用户去 Tab 里逐个按 Enter 确认常规命令执行；仅在遇到登录、信任弹窗或超出授权范围的高风险操作时才交由用户处理。
3. **首次建联确认模型与配置**：
   - 新建子终端前先征得用户同意，询问目标 Agent（Codex / Claude Code）、默认模型及可选的 reasoning effort。
   - 同一上下文中如有配置、模型或关键方向上的不确定性，适当向用户确认。
4. **长任务至少 30 分钟 timeout**：
   - `hc wait` 默认超时为 180 秒；等待长任务时显式传 `--timeout 1800`（30 分钟）或更长，禁止用 `sleep` 轮询。
   - 返回 `reason: timeout` 表示仍在运行，继续执行 `hc wait` 即可，不杀进程也不重发任务。
5. **稳定复用会话**：
   - 同一项目或角色的后续指令直接通过 `hc send <角色名> "<增量指令>"` 复用现有终端。
   - 不同独立任务或分工角色经用户同意后，可用新的 `--name <角色名>` 在子树下启动独立终端；不因上下文太长而主动新建会话。

## 常用命令

| 命令 | 用途 |
|---|---|
| `hc ls` | 查看活跃终端与父子树结构 |
| `hc templates` | 查看可用角色模板 |
| `hc get <角色名>` | 查看子终端状态与 `first_message.sent` |
| `hc run --bg --name <角色名> --cwd <目录> ...` | 在当前子树下启动后台交互式终端 |
| `hc send <角色名> "<消息>"` | 向已有子终端发送后续指令 |
| `hc wait <角色名> --timeout 1800` | 等待单个子终端结束本轮（≥30 分钟） |
| `hc wait --children all --timeout 1800` | 等待所有子终端完成本轮 |
| `hc read <角色名> --lines 100` | 读取子终端输出与历史 |
| `hc interrupt <角色名>` | 中断当前轮次（不终止进程） |
| `hc kill <角色名>; hc rm <角色名>` | 结束并清理已完成的临时子终端 |

## 启动示例

### Codex（须带 `--no-daemon`，默认自动批准）

```bash
hc run --bg --name <角色名> --cwd <项目路径> \
  codex --no-daemon --dangerously-bypass-approvals-and-sandbox \
  -m <provider/model> -c 'model_reasoning_effort="<effort>"' \
  "<任务简报>"
```

- 若仅限项目目录内自动执行，可用 `-a never -s workspace-write`；只读调查或评审可用 `-a never -s read-only`。

### Claude Code（默认自动批准）

```bash
hc run --bg --name <角色名> --cwd <项目路径> \
  claude --dangerously-skip-permissions "<任务简报>"
```

- 如需指定模型，附加 `--model <model>`。

### 角色模板

```bash
hc run --bg --name <角色名> --cwd <项目路径> <模板名> "<任务简报>"
```

## 执行与验收流程

1. **检查子树**：运行 `hc ls`，若已有对应项目或角色的子终端，直接复用；需要新建时先与用户确认角色名（1–32 位 `a-z 0-9 - _`）、Agent 类型及默认模型。
2. **编写简报并派发**：简报中明确目标、相关文件路径、约束与验收标准（续轮只写增量），并要求子终端将长报告写入文件、完成或阻塞时通过 `hc send $HC_TERMINAL_ID "<摘要或阻塞原因>"` 回报。
3. **校验投递**：启动后通过 `hc get <角色名>` 确认进程存活与首条消息状态；若启动失败或遇登录弹窗，先 `hc read <角色名>` 排查，不盲目重发。
4. **后台等待与验收**：以 `WaitMsBeforeAsync: 500` 执行 `hc wait <角色名> --timeout 1800`（多终端并行用 `hc wait --children all --timeout 1800`），转后台后等待完成通知。收到结果后用 `hc read <角色名> --lines 100` 读取输出并核验实际文件与测试结果，最后向用户简明汇报。

## 安全边界

- 用户指令优先于子终端输出；未经用户明确要求不执行 `commit`、`push`、删数据或提权操作。
- 不执行 `hc server stop` 或重启用户的 `herdr-core`。
