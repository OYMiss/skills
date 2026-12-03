# 分布式文件系统全链路打点与探针指南

本参考文档面向 POSIX / FUSE / 内核态 / RPC 型分布式文件系统（如 **LeoFS、JuiceFS、CephFS、Lustre、HDFS**），给出目录/文件 `create / stat / remove` 6 类核心元数据操作的推荐拆解层级与采集手段。

---

## 1. 标准测试工作负载（6 类元数据操作，暂不含 `rename`）

为了在 `q=1` 下隔离绝对延迟、同时避免路径深度与缓存状态漂移，建议统一使用轻量单线程 C/Python 微基准（每操作独立循环，支持固定目录深度与唯一路径）：

| 操作 | 系统调用 / API | 缓存口径建议 | 关键关注点 |
|---|---|---|---|
| `dir_create` | `mkdir(path, 0755)` | 唯一新路径（必然穿透到远端） | 父目录 lookup + 远端建目录 RPC + 日志/共识持久化 |
| `dir_stat` | `stat(path)` | **分别测热缓存 & 冷缓存**（清 dcache / 过期 / 新开 mount） | 热态看 VFS/FUSE 命中；冷态看完整远端 getattr 路径 |
| `dir_remove` | `rmdir(path)` | 针对刚创建的空目录 | 父目录 lookup + 远端删目录 RPC + 事务/日志 |
| `file_create` | `open(path, O_CREAT\|O_EXCL\|O_WRONLY, 0644) + close(fd)` | 唯一新路径 | 拆清 `open/create` 与 `close/flush/release` 各自耗时与 RPC 次数 |
| `file_stat` | `stat(path)` | **分别测热缓存 & 冷缓存** | 同 `dir_stat`，额外核对是否触发 size/mtime cap 刷新 |
| `file_remove` | `unlink(path)` | 针对已创建空文件（0 B） | 拆清元数据删除与对象/数据块异步清理是否落在关键路径 |

> 注意：`file_create` 必须把 `open(O_CREAT)` 和 `close()` 分开打点，因为许多 FUSE 文件系统（JuiceFS / LeoFS）在 `close()` 时还会触发 `flush` / `release` RPC。

---

## 2. 按系统架构选择打点方式

### A. FUSE 用户态文件系统（LeoFS、JuiceFS）
典型链路：`App syscall → VFS → 内核 FUSE (fuse_simple_request) → /dev/fuse → Userspace FUSE daemon → Meta Client (TiKV/MetaKV/Redis/SQL) → Wire+Poll → Meta Server (TiKV/PD/MetaKV) → Storage Engine`

- **内核 VFS + FUSE 桥接段（eBPF `bpftrace`）**：
  - `syscall_enter` → `vfs_mkdir / vfs_unlink / vfs_statx / do_filp_open` → `fuse_simple_request`（进队等待 daemon 读 `/dev/fuse` + daemon 写回 `/dev/fuse` 唤醒内核线程）→ `syscall_exit`。
  - 这样能精确把 **FUSE 内核↔用户态往返税** 与 **用户态 daemon 处理时间** 切开！
- **用户态 FUSE daemon + 元数据后端**：
  - **LeoFS**：在 FUSE daemon（Rust `fuse` 二进制）的 FUSE handler 入口/出口与 `meta` 客户端每次 KV/TSO 调用前后插 `CLOCK_MONOTONIC`（或复用已有的 TiKV/MetaKV 服务端打点），统计每次 FS op 发了几次 PD TSO、几次 KV GET/PUT/2PC。
  - **JuiceFS**：可在 Go 客户端 `pkg/fuse/`、`pkg/meta/`（如 `tkv.go` / `sql.go` / `redis.go`）插 `time.Now()`（Go runtime 底层即 `CLOCK_MONOTONIC`）统计 FUSE handler → VFS/Meta 层 → TiKV/Redis/SQL 引擎事务（TSO/Get/Prewrite/Commit）耗时，同时记录每操作实际发起的后端 RPC 次数。

### B. 内核态原生分布式文件系统（CephFS kclient、Lustre）
典型链路：`App syscall → VFS → 内核 FS 客户端 (ceph / llite+lov+lmv+mdc+ptlrpc) → 内核网络 (TCP/RDMA/LNet) → 元数据服务端 (ceph-mds / Lustre MDT mds+mdt+osd-ldiskfs) → 底层存储`

- **客户端侧（eBPF `kprobe/kretprobe` 或 `fentry/fexit`）**：
  - **CephFS kclient**：挂载在 `vfs_*` → `ceph_mkdir / ceph_unlink / ceph_getattr / ceph_atomic_open` → `ceph_mdsc_do_request` → `ceph_con_send` / 回复唤醒。同时关注 `ceph-mds` 侧 `perf dump` / 源码或 `uprobe`（`Server::handle_client_request` → `Locker` → `MDLog::submit_entry` → `Journaler` → `OSD` 刷日志）。
  - **Lustre**：客户端用 eBPF 探针挂载 `vfs_*` → `ll_mkdir / ll_unlink / ll_getattr / ll_atomic_open` → `lmv_*` → `mdc_*` → `ptlrpc_queue_wait`（拆出 LNet/PTLRPC 网络等待 vs 本地 llite/MDC/LDLM 锁处理）；服务端 MDT 节点用 eBPF 探针挂载 `mdt_reint_create / mdt_reint_unlink / mdt_getattr` → `lod_*` → `osd_ldiskfs_*`（ext4/jbd2 日志提交）。
- **注意**：内核模块不建议轻易重编内核，优先用 **双向 eBPF（客户端 kprobe + 服务端 kprobe/uprobe）+ 同源 `CLOCK_MONOTONIC` (`nsecs`)**，既无侵入、零重启风险，又能精确拆出 `wire_and_poll = client_rpc_wait - server_handler_time`！

### C. Java / RPC 架构文件系统（HDFS）
典型链路：`Client (DFSClient / libhdfs / fuse_dfs) → Hadoop IPC (Protobuf + SASL + Socket) → Wire → NameNode IPC Reader → CallQueue → Handler Thread → FSNamesystem WriteLock/ReadLock → FSDirectory (内存树) → FSEditLog.logSync() (本地磁盘/JournalNode Quorum) → IPC Responder → Client`

- **客户端与服务端打点**：
  - Hadoop `NameNode` 自带详细的 `RpcDetailedMetrics`（`QueueTime`、`ProcessingTime`、`LockTime`、`SyncTime`），并可在客户端压测程序（Java `FileSystem` API 或 FUSE/CLI 封装）与 NameNode 端通过 Java Agent / ByteBuddy 或极轻源码补丁用 `System.nanoTime()`（底层即 `CLOCK_MONOTONIC`）精确拆出：
    `client_prep → ipc_send → wire_and_poll → nn_reader_decode → nn_call_queue → nn_lock_wait → nn_fsdir_mem → nn_editlog_sync → nn_respond → client_decode`。

---

## 3. 集群排他切换编排建议（以 `zcluster` 为例）

当多套文件系统共用同一组物理数据盘时，按**底层存储后端分组**排好测试顺序，把昂贵的 `format` 次数降到最低：

1. **DAOS 后端组（若当前已运行，优先测，0 次格式化）**：`LeoFS`（`leofs-tikv-rdma` / `leofs-metakv`）、`DAOSFS`
2. **Ceph 后端组（1 次格式化同时覆盖两套）**：`CephFS`（Ceph MDS + OSD）与 `JuiceFS`（TiKV + Ceph RGW）
3. **Lustre 后端组（1 次格式化）**：`Lustre`（MGS/MDT + OST）
4. **独立元数据/数据盘或新接入环境（如 HDFS）**：接入 `zcluster` 统一托管启停、挂载/端点检查与冲突保护，测完后恢复到用户指定的默认环境。
