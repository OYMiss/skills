---
name: latency-breakdown
description: >-
  End-to-end, source-level and probe-level latency breakdown methodology for
  distributed storage systems, KV engines, RPC stacks, and distributed
  filesystems (e.g., LeoFS, JuiceFS, CephFS, Lustre, HDFS, DAOS, TiKV, MetaKV).
  Use when asked to break down request or filesystem operation latency into
  concrete function-level stages with exact timestamps, zero black boxes,
  overhead verification, and auditable reports.
---

# 全链路延迟拆解（Latency Breakdown）标准方法论

本技能把一次请求或文件系统操作（如 KV `GET/PUT`，或 POSIX 目录/文件的 `create / stat / remove`）按**真实执行时序**拆解到具体的源码文件、函数调用链和微秒级耗时，做到**无黑箱、口径严谨、保留系统特有功能阶段、可复核可回滚**。

---

## 一、核心原则（必须遵守）

1. **用请求级单调时钟实测，拒绝黑箱与拍脑袋推测**
   - 优先使用同机 `clock_gettime(CLOCK_MONOTONIC)`（用户态约 20 ns/次）或 eBPF `bpf_ktime_get_ns()`（与 `CLOCK_MONOTONIC` 同源时钟域），在关键函数边界连续打点。
   - **严禁跨机器直接相减时间戳**（NTP/PTP 仍有微秒级偏差）。跨机网络与轮询剩余项必须由**两端各自的同机时间差**相减得到：
     ```text
     wire_and_poll = (客户端收到回复回调 - 客户端发包完成) - (服务端发出回复 - 服务端收到请求回调)
     ```
   - 明确标出 `wire_and_poll` 的边界：包含物理网络 RTT、载荷传输、两端轮询/唤醒等待及进回调前的传输层分发，**不包含**上层 RPC 框架解包、协议解码或业务逻辑。
   - 若某层因内核模块或离线包暂未做源码插桩，可用 eBPF（`kprobe`/`fentry`/`uprobe`）或引擎遥测补齐，但**必须显式标注每一段的测量来源**（`源码打点` / `eBPF 探针` / `引擎遥测` / `逐层消融`），严禁把采样估算伪装成精确打点。

2. **保留系统原生的「功能阶段名」，同时标注「归属大类」**
   - 很多关键延迟来自**系统特有的架构开销**（如 TiKV 的 `snapshot_lease_check` 与 `cli_wake`、DAOS 的 `srv_ult_sched` 与 `cli_obj_kv_complete`、FUSE 的内核-用户态 upcall、CephFS 的 MDS cap/lock、Lustre 的 LDLM 锁、HDFS 的 NameNode EditLog sync）。
   - **绝不为了强行对齐而抹平系统特有阶段**。明细表必须保留每个系统真实的阶段名与函数调用链，并在紧邻列标注其归属的统一协议栈层级（`归属大类`），对非共有开销额外标注 `<系统> 特有`。

3. **统一层级映射参考**
   - **KV / RPC 视角（L1–L5）**：
     - `L1 物理网络` | `L2a 传输封装` | `L2b 唤醒/轮询` | `L3 RPC 协议` | `L4 应用封装/调度` | `L5 存储引擎`
   - **分布式文件系统视角（F0–F6）**：
     - `F0 应用与内核 VFS`（syscall 入口、路径解析 `path_lookupat`、dcache/icache）
     - `F1 FUSE / 客户端内核桥接`（FUSE upcall 队列、`/dev/fuse` 读写、内核↔用户态上下文切换；内核态客户端如 CephFS kclient / Lustre llite 记为 `0` 或内核态桥接耗时）
     - `F2 客户端元数据逻辑与缓存`（句柄管理、属性/目录缓存检查、对象/分片路由、事务编排）
     - `F3 传输与网络往返（含轮询/唤醒）`（序列化、socket/RDMA 发送、跨机往返、线程唤醒/轮询）
     - `F4 元数据服务端调度与协议`（收包解码、线程池/协程调度、RPC 派发、会话与权限校验）
     - `F5 锁、事务与一致性/日志`（LDLM/MDS cap 锁、PD TSO、1PC/2PC、Raft 共识、DTX、EditLog/Journal `fsync`）
     - `F6 底层元数据存储引擎`（RocksDB、VOS、Ceph OSD/BlueStore、Lustre ldiskfs、NameNode 内存树）

4. **文件系统拆解的 4 条必查项**
   - **统计单次 FS 操作触发的 RPC 次数与类型（RPC Fan-out）**：例如一次 `file_create` 可能包含 `lookup + create + open + release` 或 `TSO + prewrite + commit`；必须按真实执行顺序拆清每次子 RPC，不能只看某一次 RPC。
   - **严格区分缓存命中与未命中口径**：`stat` 在热 dcache/entry-timeout 下可能根本不离开内核（~0.5–2 µs）；`create/remove` 与冷 `stat`（唯一新路径或清缓存后）才走完整远端路径。必须在报告开头明确写出缓存设置（如 `entry-timeout`、`attr-timeout`、是否清缓存、是否用唯一路径）。
   - **将关键路径外开销单独列出**：如服务端回包之后的内存/句柄释放（`srv_post_reply_cleanup`）、异步刷盘、后台 GC/compact，绝不混入客户端感知的端到端延迟总和，但可作为附注列出以便分析吞吐与 CPU 成本。
   - **单并发（`q=1`）定位绝对延迟，高并发看排队放大**：先在 `q=1` 下把每微秒的固定软件栈开销拆清，再按需在多并发下观察锁竞争、队列排队与批量合并变化。

---

## 二、标准执行流程（6 步闭环）

### 第 1 步：摸清代码路径与集群现状（只读）
1. 列出待测系统清单、当前运行状态、共享硬件约束（例如多文件系统共用同一组 NVMe 盘时，通过集群管理工具如 `zcluster` 排他切换，**一次只切一个后端，合理排序减少格式化次数**）。
2. 在源码中完整梳理目标操作的调用链（客户端入口 → 内核/FUSE → 客户端 RPC → 网络 → 服务端接收/调度 → 锁/事务/存储 → 回复 → 客户端返回），先画出函数级路径图，再确定打点位置。
3. 确认是否可增量编译/热替换，或更适合用 eBPF 无侵入打点（参考 [references/fs-probe-guide.md](references/fs-probe-guide.md)）。

### 第 2 步：设计低开销打点方案
- **客户端**：在单并发线程使用 `__thread`（TLS）环形缓冲区，热路径零锁、零 `malloc`、零 syscall，退出或结束窗口时统一落盘 CSV。
- **服务端**：
  - 若服务端存在协程/异步任务复用同一 OS 线程（如 Argobots ULT、Tokio async、epoll 事件循环），**严禁把在途时间戳放进 TLS**，必须绑定到**每个请求/RPC 上下文结构体**中，完成后再写入该线程的无锁环形缓冲区。
  - 提供运行时零开销开关（如每 50 ms 用 `CLOCK_MONOTONIC_COARSE` 4 ns vDSO 读取检查控制文件 `/tmp/<sys>_ts_on` 与 `/tmp/<sys>_ts_dump`）。注意 tmpfs/xfs 删后重建同名文件可能复用 inode，触发新一轮前用占位文件确保 inode 变化。
- **内核 / FUSE 侧（eBPF）**：
  - 使用 `bpftrace` 或 libbpf 程序按 `tid` / `req_ptr` 关联 `syscall → VFS → FUSE/kclient → socket/RPC`，使用 `nsecs`（`CLOCK_MONOTONIC`）记录纳秒级分位数与均值。

### 第 3 步：建立未改动基线（Pre-Instrumentation Baseline）
- 在改动任何二进制或加载探针之前，先用**同一压测工具、同一参数、同一目录深度与键/文件名规则**跑 3 轮基准测试，记录 `Mean / P50 / P99 / QPS`。

### 第 4 步：3 轮交替采集（OFF vs ON）与严格自检
每套系统、每种操作均满足以下 4 条验收红线：
1. **3 轮重复**：每轮先热身（排除建连、冷页表与冷元数据缓存干扰），再采集稳定窗口（建议单操作 ≥ 5,000–50,000 次样本，或持续 ≥ 5 秒）。
2. **打点开销校验**：同二进制关闭打点（OFF）与开启打点（ON）交替测试，确认端到端额外开销 `<= 0.5 µs` 或 `<= 2%`；并与未改动基线核对无异常回退。
3. **数量严格闭合**：校验 `客户端采集请求数 == 服务端各节点/target 采集数之和`（多 RPC 操作按 `op数 × RPC扇出` 精确核对），丢包/漏采率为 0。
4. **耗时严格闭合**：同机内相邻阶段首尾相连（`sum(stages) == end_to_end`，逐请求误差 `0 ns`）；跨机 `wire_and_poll` 由两端同机差值算出，各段均值之和与端到端实测差 `< 0.1 µs`（仅外层循环/校验差异，且需明确说明）。

### 第 5 步：安全清理与环境恢复
- 测试结束后立即清理临时测试目录、容器、`/tmp` 控制文件与临时 git 分支。
- 若安装了插桩版 RPM/二进制，**必须恢复原版包、原版配置文件与 systemd unit**，并通过集群管理工具（如 `zcluster refresh` / `zcluster status`）验证集群回到健康状态。
- 归档所有补丁（`*.patch`）、eBPF 脚本（`*.bt`）、原始统计 JSON（`aggregate.json`）和复现命令。

### 第 6 步：产出可审计的全链路拆解报告
每套系统、每种操作（或同类操作分组）必须输出：
1. **宏观横向对比表**：各系统 6 种操作（如 `dir_create / dir_stat / dir_remove / file_create / file_stat / file_remove`）的端到端延迟、单次操作 RPC 次数、以及核心瓶颈归因。
2. **全链路函数级明细表**（严格按执行时序排列，表格单元格内用纯文本便于网页渲染）：
   - `序号与阶段名` | `归属大类` | `所在端 / 线程` | `起点打点 → 终点打点（源码/探针位置）` | `经过的关键函数调用链` | `这部分函数具体在干什么` | `Mean (µs)` | `P50 / P99 (µs)`
3. **根因核对清单**：用具体函数名与微秒数字回答“A 为什么比 B 慢了 X µs？具体慢在哪 3–5 个代码位置？”。

---

## 三、常见陷阱与避坑指南

- **RPM 构建复用旧 tarball**：如 DAOS `scons rpms` 会复用未删除的 `daos-*.tar.gz` 或只打包 `git archive HEAD`；编完 RPM 后**必须用 `nm -D` 或 `strings` 验证目标符号已进入安装后的共享库/二进制**。
- **重装包覆盖集群配置**：`dnf remove + install` 会把 `/etc/*` 配置改成 `.rpmsave` 并覆盖自定义 systemd unit（如 `AmbientCapabilities`）。升级/回滚前必须先备份 `/etc/<sys>` 与 systemd unit，优先用 `rpm -Uvh --replacepkgs --oldpackage` 并在安装后立即还原配置与 `systemctl daemon-reload`。
- **FUSE / VFS 缓存误导**：`stat` 若命中内核 dcache 或 FUSE `entry-timeout` / `attr-timeout`，测到的只是内存查表而非远端元数据路径；测真实全链路时必须明确设置冷/热两种场景并分别报告。
- **tmpfs inode 复用**：删除 `/tmp/ts_dump` 后立即 `touch` 同名文件常得到相同 inode，导致服务端误判“已 dump 过”；创建新触发文件前需用不同文件名或占位文件保证 inode 递增。
- **不把异步/后台路径混入同步延迟**：只把阻塞客户端返回的代码段计入关键路径，回包后清理（`post_reply_cleanup`）单独列附注。
