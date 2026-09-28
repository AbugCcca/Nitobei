# Day 03：用 Compose 启动 PostgreSQL 并验证持久化

日期：2026-09-27（America/New_York）。

## 本阶段目标与现场检查

只运行 PostgreSQL，验证重建容器后数据保留，清理独立测试表，保留数据库和命名卷。

- 接手时 `main` 工作区干净，最近提交为 `d25c2f4`，已阅读 `docs/day-02.md`。
- 未发现已有 Compose、`.env` 或 `.env.example`；Docker 容器和卷清单均为空，5432 无监听进程。
- Docker Engine 29.8.0 可连接，Compose v5.5.1。沙箱内 Docker socket 访问被拒绝后，通过正式权限请求重查和执行。
- 新增 `compose.yaml`、占位符模板 `.env.example`、本篇记录，以及被忽略的本地 `.env`。
- 未安装 SQLAlchemy、Alembic 或 PostgreSQL 客户端依赖；未修改 FastAPI、React，也未创建 `documents` 表。

## 版本与最小配置

使用官方 `postgres:18-bookworm`：PostgreSQL 18 是受支持的稳定主版本，支持周期至 2030 年 11 月；官方镜像提供 ARM64，可在当前 Apple Silicon 环境原生运行。固定 18 避免 `latest` 将来跨主版本变化，`bookworm` 固定 Debian 系列。这个标签仍会更新补丁版本，并非不可变摘要；本次实际拉取的是 **18.6（Debian 18.6-1.pgdg12+2），linux/arm64**。

本次镜像摘要：`postgres@sha256:3725f4e2499eef5134592b3b4ab79a543ed7f8e533b05b5b637af926630f6650`。

配置只包含一个服务 `db`：

- `name: nitobei` 固定 Compose 项目名，默认生成 `nitobei-db-1` 容器和 `nitobei_postgres_data` 命名卷。
- `127.0.0.1:5432:5432` 表示本机回环地址的 5432 转发到容器内 5432，不绑定局域网地址。
- `postgres_data:/var/lib/postgresql` 将命名卷挂载到容器路径。PostgreSQL 18 官方镜像的数据目录是 `/var/lib/postgresql/18/docker`，不能直接照搬旧版镜像的挂载路径。
- `environment` 从项目根目录 `.env` 取得数据库名、用户名和密码；`${VAR:?message}` 会在变量缺失或为空时阻止启动。
- 健康检查运行 `pg_isready`，每 5 秒检查一次，单次超时 5 秒，启动宽限 10 秒，连续失败阈值 12 次。它判断服务是否接受连接，不代表应用查询、密码或业务功能已通过验证；本轮另用 `psql` 完成真实读写。
- 健康检查中的 `$$POSTGRES_USER` 用双美元符号避开 Compose 的提前插值，让容器里的 shell 再读取自己的环境变量。

## 凭据处理

真实值仅保存在 `.env`；密码由 Python `secrets.token_hex(32)` 生成，文件以排他创建方式写入，权限为 `0600`（只有当前用户可读写），没有输出密码。已有 `.gitignore` 的 `.env` 规则生效，`.env.example` 例外允许提交，其中只含 `REPLACE_WITH_...` 占位符。

Compose 会将这些变量传给容器。不要分享未脱敏的 `docker compose config` 或完整 `docker inspect` 输出，它们可能包含密码；配置检查使用 `docker compose config --quiet`，状态检查仅展示所需字段。

官方镜像只在空数据目录首次启动时根据这些变量初始化数据库和用户；之后改 `.env` 并重建容器不会自动更改已有数据库密码或名称。当前初始化账号具备管理权限，仅用于本地开发；将来接入应用和部署时再单独设计应用账号权限。

## 验证过程与结果

1. `docker compose config --quiet` 通过。
2. `docker compose up -d --wait --wait-timeout 90 db` 成功，容器状态为 `healthy`。
3. 检查实际端口仅为 `127.0.0.1:5432`，挂载类型为 `volume`，卷名为 `nitobei_postgres_data`。
4. 用镜像内自带的 `psql`，经 `db` 服务地址建立 TCP 连接，读取版本和数据目录，并执行下面的测试 SQL。

```sql
BEGIN;
CREATE TABLE public.nitobei_persistence_probe (
    id integer PRIMARY KEY,
    note text NOT NULL
);
INSERT INTO public.nitobei_persistence_probe
VALUES (1, 'survives-container-recreation');
COMMIT;
SELECT id, note FROM public.nitobei_persistence_probe ORDER BY id;
```

这里创建的是隔离命名的普通测试表，不是会话结束就消失的 `TEMP TABLE`。`PRIMARY KEY` 保证 id 唯一且非空，`NOT NULL` 禁止空值；`INSERT` 写入记录，`COMMIT` 提交事务，`SELECT` 读回记录。创建前不使用 `IF NOT EXISTS`，避免遇到同名已有表时误把它当成自己的测试数据。

5. 执行 `docker compose up -d --force-recreate --no-deps --pull never --wait --wait-timeout 90 db`。这会替换容器，复用现有镜像及命名卷，不删除卷。
6. 对比重建前后容器 ID、卷名和 SQL 结果，全部通过：

| 检查项 | 重建前 | 重建后 |
| --- | --- | --- |
| 容器 ID（前 12 位） | `2859793c83f6` | `bb7490b7809f` |
| 命名卷 | `nitobei_postgres_data` | `nitobei_postgres_data` |
| 查询结果 | `1\|survives-container-recreation` | `1\|survives-container-recreation` |
| 健康状态 | healthy | healthy |
| 端口 | 127.0.0.1:5432 | 127.0.0.1:5432 |

7. 确认记录保留后，执行 `DROP TABLE public.nitobei_persistence_probe;`，并用 `to_regclass(...) IS NULL` 确认表已不存在。最终 `public` 中的表数量为 0，数据库、容器和卷保留；没有执行 `down -v`。

验证用 `psql -X -w -v ON_ERROR_STOP=1 -At`：忽略个人 psql 配置、不等待密码交互、遇到 SQL 错误立即返回失败、输出便于比较的纯文本行。密码通过容器已有环境变量传给 `PGPASSWORD`，没有写入命令字面量。诊断命令设 20 秒超时，首次拉取及启动总限时 240 秒，重建总限时 120 秒。

## 小型故障实验与数据流

仅对子进程设置空的 `POSTGRES_PASSWORD`，再运行 `docker compose config --quiet`：返回退出码 **1**，提示 `Set POSTGRES_PASSWORD in .env`，符合预期。没有更改磁盘 `.env`，也没有影响运行中的数据库。

执行链路：Compose 读取 YAML 和 `.env` → Docker 创建容器并挂载命名卷 → PostgreSQL 首次初始化 → `psql` 发送 SQL → PostgreSQL 将提交的数据写入卷 → 新容器重新挂载同一卷并读回数据。

**容器**是运行 PostgreSQL 的可替换实例，重建后 ID 改变；**命名卷**保存数据库文件，独立于该容器存续，因此记录仍在。不要把业务数据只留在容器可写层。持久化也不等于备份：误删表、删除卷或磁盘损坏仍可能丢失数据。

如果数据库未就绪，`up --wait` 会失败，可用 `docker compose ps`、`docker compose logs --tail 100 db` 定位。端口冲突应检查占用进程；SQL 连接失败应区分服务状态和凭据；持久化失败应检查卷名、挂载位置及事务是否提交，不通过删除卷来碰运气。

## 日常使用与阶段边界

在项目根目录执行：

```bash
docker compose up -d --wait --wait-timeout 90 db
docker compose ps
docker compose exec db sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -X -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

进入 psql 后用 `\q` 退出。需要暂时停止时用 `docker compose stop db`，之后用上述 `up` 命令启动。不要使用删除卷的选项；本轮验证完成后数据库保持运行。

本轮仅检查 Compose、数据库实际读写、容器重建、测试表清理及暂存凭据。前后端代码未变，因此不重复运行前端 lint/build。下一阶段才建立后端数据库连接。

## 官方参考

- [PostgreSQL 版本支持政策](https://www.postgresql.org/support/versioning/)
- [官方 PostgreSQL 镜像：变量、架构与 PGDATA](https://hub.docker.com/_/postgres)
- [Docker PostgreSQL 指南](https://docs.docker.com/guides/postgresql/)
