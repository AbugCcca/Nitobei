# Day 02：恢复 Docker 并完成最小运行验证

日期：2026-09-27（America/New_York；本次启动日志为 UTC 2026-09-28）。

## 本阶段目标与范围

核对真实仓库和环境，恢复 Docker 引擎，运行官方 hello-world。停在 Docker 验证检查点，本阶段没有创建 PostgreSQL、数据库表或新的业务代码。

## 接手时的实际状态

- 工作目录为 `~/developer/nitobei`，分支 `main`，工作区干净。
- 最近提交依次为 `4f1eeb1`、`32387cf`、`31aae86`，与交接记录一致。
- 已阅读 `docs/day-01.md`、后端健康接口和前端连接代码，原有内容保持不变。
- 仓库文件清单及上级路径检查未发现 `AGENTS.md`。
- macOS 26.5.1，Build 25F80，arm64；Python 3.12.14、Node.js 24.21.0、npm 11.19.0。
- Docker Desktop 应用版本 4.92.0；Docker CLI/Engine 29.8.0；Compose v5.5.1。这是不同组件的版本号。
- 8000 和 5173 端口没有发现监听进程，本阶段未启动前后端。
- 首次沙箱内检查出现 Docker socket 权限拒绝和 Desktop 日志写入权限错误；通过正式权限请求在沙箱外重查，不能把沙箱限制当成引擎故障。
- 重查时 Desktop 状态无法取得，`docker info` 提示 daemon 未运行；引擎日志最新记录仍为 9 月 21 日。后续登录辅助程序日志不代表引擎已经启动。

## 原因、最小恢复步骤与证据

1. 旧日志既记录过 Rosetta 安装失败（VZErrorDomain Code=1），也记录过取消安装（Code=9）。不能把旧的取消记录直接当成本轮的新错误。
2. 旧日志中确实出现过 GUI 提交 `desktop.useVirtualizationFrameworkRosetta=false`，但接手时 `settings-store.json` 没有 `UseVirtualizationFrameworkRosetta` 字段，尚不能证明关闭已持久化。
3. 执行 `docker desktop start --timeout 45` 启动已安装的 Desktop。命令返回成功只说明启动请求成功，还需检查 Server 和真实容器。
4. 本次 UTC 03:24:32 的错误界面日志返回 `Rosetta installation failed`，具体为 Code=1：`Internal Virtualization error. Failed to install Rosetta.`。这能定位 Rosetta 安装环节，尚不能确定 Apple 安装服务的更深层原因。
5. UTC 03:24:40 的 GUI 日志记录 `Disable Rosetta` 操作；随后引擎收到 `UseVirtualizationFrameworkRosetta=false`，保存配置并继续启动。自动界面读取工具当时超时；本记录以实际日志和配置为依据，不将该点击归为代理执行。
6. 同次日志明确出现 `Rosetta for Linux is disabled`、`VM has started`，并在 UTC 03:24:41 转为 `starting -> running`。
7. 重新读取配置，确认 `UseVirtualizationFrameworkRosetta` 为 `false`；再用 CLI 和容器验证成功。

恢复过程没有升级 macOS、安装 Rosetta、重装 Docker、清除 Docker 数据或修改 shell 补全配置。当前 ARM64 测试无需 Rosetta；未来如需运行 AMD64 镜像，应单独验证兼容性。

模块清单 `https://desktop.docker.com/modules/4.92/modules.json` 的 HTTP 403 本次仍出现。它未阻止此次引擎启动及 Docker Hub 镜像下载，可能仍影响模块发现或更新；没有将它标记为已修复，也没有将它当成本次引擎启动的唯一根因。

## 验证记录

可能阻塞的诊断通过 Python `subprocess.run(..., timeout=...)` 限时运行：常规检查 10–20 秒，Desktop 启动 45 秒，首次镜像下载和运行 90 秒。超时表示检查未完成，不自动证明服务损坏。

| 检查 | 实际结果 |
| --- | --- |
| `docker info` | 退出码 0；正常显示 Server 29.8.0，Linux/aarch64 |
| `docker compose version` | 退出码 0；v5.5.1 |
| 测试前 `docker ps -a` | 空清单；`docker info` 显示 0 个容器、0 个镜像 |
| `docker run --rm hello-world` | 成功从 Docker Hub 下载 ARM64 镜像；输出 `Hello from Docker!`；退出码 0 |
| `docker image inspect hello-world --format '{{.Os}}/{{.Architecture}}'` | `linux/arm64` |
| 实验后 `docker ps -a` | 空清单，自动清理生效 |
| 最后 `docker info` 摘要 | Server=29.8.0，Containers=0，Images=1 |

首次下载的镜像索引摘要：`sha256:5e23090353324d887c48ad5e5c56d294eab81588df9605b07d1afe895f9cc8f8`。本轮未更改应用代码，因此没有重复执行前端 lint/build；本阶段检查聚焦 Docker。

## 小型故障实验：容器命令写错

```bash
docker run --rm --pull=never hello-world /nitobei-missing-command
docker run --rm --pull=never hello-world
docker ps -a
```

- 第一条刻意覆盖镜像默认命令，执行不存在的路径，返回 `no such file or directory`，退出码 **127**，符合预期。
- 第二条恢复镜像默认命令，使用已缓存镜像，重新输出问候语，退出码 **0**。
- 第三条确认没有留下测试容器。此时引擎仍正常，镜像仍在本机。
- 实验说明：容器进程无法启动不等于引擎不可连接。若今后拉取镜像失败，应先看 `docker info`，再区分镜像名称、仓库认证、网络和限流等原因，不盲目重装。

## 核心知识点与执行链路

- **镜像（image）**：创建容器所用的只读模板，包含程序及所需文件。下载一次后可重复创建容器。
- **容器（container）**：从镜像创建的隔离运行实例，具有自己的进程和可写层。同一镜像可以创建多个容器。
- **Desktop、引擎和 CLI**：macOS 上 Desktop 管理 Linux 虚拟机，引擎在其中管理容器；终端的 Docker CLI 向引擎发送请求。CLI 能显示版本不代表引擎已运行。
- **`docker run --rm hello-world`**：`run` 创建并启动容器；`--rm` 自动删除退出的容器及其可写层，不删除镜像；`hello-world` 是镜像名，未指定标签时默认 `latest`。本例没有挂载持久化卷。
- **`--pull=never`**：只使用本机镜像，不尝试下载；适合把本次故障实验与网络问题分开。
- **镜像名后的命令**：用于覆盖默认命令，因此不存在的路径会造成 127 错误。
- **执行链路**：终端 CLI → 本机 Docker socket → Linux 虚拟机中的引擎 → 获取镜像（首次下载，后续可复用）→ 创建容器 → 执行程序 → 输出返回终端 → 自动清理容器。
- **本次无新增业务语法**：限时检查使用 Python 的 `subprocess.run` 启动命令，`capture_output=True` 收集输出，`returncode` 检查退出码，`timeout` 防止无限等待；这些临时检查没有加入应用代码。

## 官方参考

- [Desktop 设置与 Rosetta 选项](https://docs.docker.com/desktop/settings-and-maintenance/settings/)
- [Desktop 日志命令](https://docs.docker.com/reference/cli/docker/desktop/logs/)
- [运行容器、覆盖命令和退出码](https://docs.docker.com/engine/containers/run/)

## 下一步

本阶段 Docker 最小运行标准已满足。下一轮仅用 Docker Compose 启动 PostgreSQL，说明端口和持久化卷，配置被忽略的真实凭据与可提交的 `.env.example`，验证就绪及持久化；暂不建立应用数据库连接和表。
