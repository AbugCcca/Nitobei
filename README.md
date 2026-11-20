# Nitobei

**中文** · [English](README.en.md)

Nitobei 是我正在做的一个技术资料库。现在可以通过 API 导入一份文本笔记，存进 PostgreSQL，再到网页里浏览列表、点开原文。

我想逐步把它做成能检索资料、回答问题并给出原文出处的工具。目前先做到文档的导入、保存和阅读；搜索和 AI 问答还没有实现，网页也还没有上传入口。

## 现在的样子

文档列表会显示标题、来源链接和创建时间，点击「查看原文」后在列表下方展开正文。

![Nitobei 文档列表：两条本地演示记录，以及刷新列表和查看原文按钮](docs/screenshots/overview.jpg)

正文保留空行、缩进和中文，按纯文本展示，不解析 Markdown 或 HTML。

![展开的文档原文，展示空行、缩进和中英文文本](docs/screenshots/document-detail.jpg)

这两张图来自本地运行的应用，拍摄于 2026-10-02，使用当时已有的演示记录。新数据库从空列表开始。界面顶部「带证据引用与质量评测」写的是后续方向；绿色连接提示只检查 API 是否响应，不代表数据库一定可用。[截图说明](docs/screenshots/README.md)

## 做到这里，几个具体的选择

**先把小文本的导入做完整。** 目前只接受不超过 1 MiB 的 UTF-8 `.txt`，支持带 BOM 的文件，拒绝空白内容和错误编码。去掉开头的 BOM 后，保留原来的换行和空格。标题和正文放在同一笔事务里，提交成功才返回 `201`。这个阶段用同步处理，没有引入任务队列。[导入实现](backend/nitobei/documents.py) · [开发记录](docs/day-08.md)

**浏览标题时，不把所有正文一起取回来。** 列表查询只读取元数据，点开文档才请求那一篇的正文。连续打开两篇文档时，会取消前一次请求并忽略迟到的结果，避免第一篇的内容显示到第二篇下面。[详情组件](frontend/src/DocumentDetail.tsx) · [对应测试](frontend/src/DocumentDetail.test.tsx)

**数据库断开和“没有文档”是两种状态。** `/health` 检查 API，`/ready` 检查数据库连接。开发记录里做过停掉 PostgreSQL 的实验：`/health` 仍返回 `200`，原文请求返回 `503`，页面显示失败；恢复数据库后点击重试，同一个 API 进程就能读回正文。[故障与恢复记录](docs/day-09.md)

项目从前后端连通开始，逐步加入了[数据库持久化](docs/day-03.md)、[表结构迁移](docs/day-05.md)、[文档列表](docs/day-07.md)、[文本导入](docs/day-08.md)和[原文阅读](docs/day-09.md)。各阶段的实现、验证和遗留问题都留在 [docs/](docs/) 里。

## 本地运行

需要 Python 3.12、Node.js 24 和 Docker Compose。已验证的环境是 Apple Silicon Mac 和 Ubuntu 24.04；其他平台尚未验证。只有 PostgreSQL 在容器里，API 和前端在本机运行。

### 快速开始（make）

常用命令都写在 [Makefile](Makefile) 里，`make help` 可以看到全部。克隆仓库后：

```bash
make setup     # 建 .venv 并安装前后端依赖（装了 uv 就用 uv）
make env       # 生成 .env，数据库密码随机生成；已有 .env 时不覆盖
make db-up     # 启动 PostgreSQL
make migrate   # 执行数据库迁移
make api       # 终端一：启动 API
make web       # 终端二：启动前端
make check     # 不需要数据库的测试、lint 和构建
make test-all  # 包括 PostgreSQL 集成测试的完整测试
```

下面是每一步的手动做法和说明。

### Ubuntu 24.04 的准备

Ubuntu 24.04 自带 Python 3.12。另外需要：

- **Docker**：按 [Docker 官方说明](https://docs.docker.com/engine/install/ubuntu/) 用 apt 源安装 `docker-ce` 和 `docker-compose-plugin`，不要用 snap 版。装好后把自己加进 docker 组，重新登录后生效，之后不用 `sudo`：

  ```bash
  sudo usermod -aG docker "$USER"
  ```

- **Node.js 24**：推荐用 [nvm](https://github.com/nvm-sh/nvm) 安装：`nvm install 24`。
- **uv**（可选）：比 venv 加 pip 快，`make setup` 会优先使用它。

如果终端默认是 conda 的 Python，不用退出 conda：所有命令都直接调用 `.venv/bin/python`，不受影响。

### 1. 安装依赖

```bash
git clone https://github.com/AbugCcca/Nitobei.git
cd Nitobei

python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m pip install --no-deps -e .
npm --prefix frontend ci
```

已有本地副本和虚拟环境的话，可以直接复用。后续命令都在仓库根目录执行。

### 2. 配置并启动数据库

```bash
cp -n .env.example .env
chmod 600 .env
```

打开 `.env`，替换 `POSTGRES_DB`、`POSTGRES_USER` 和 `POSTGRES_PASSWORD` 三个占位值。数据库名、用户名可以分别用 `nitobei`、`nitobei_app`；密码自行设置，包含空格或 `$` 时按模板说明加单引号。保留 `127.0.0.1:5432` 的主机和端口设置，`.env` 不提交到 Git。

启动 Docker 后执行：

```bash
docker compose up -d --wait --wait-timeout 90 db
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m alembic current
```

最后一条命令应显示 `(head)`。数据库使用命名卷保存数据；已有数据卷时，修改 `.env` 不会重建用户或更换数据库密码。

### 3. 启动 API 和前端

第一个终端：

```bash
.venv/bin/python -m uvicorn nitobei.main:app --app-dir backend --reload
```

第二个终端：

```bash
npm --prefix frontend run dev -- --port 5173 --strictPort
```

打开 [文档页面](http://localhost:5173/) 或 [交互式 API 文档](http://127.0.0.1:8000/docs)。新数据库的页面会显示「暂无文档」。

前端目前固定请求 `127.0.0.1:8000`，后端 CORS 允许 `localhost:5173` 和 `127.0.0.1:5173` 的 GET 请求，所以请保留这些端口。后端根路径 `/` 返回 `404` 是正常的，API 文档在 `/docs`。

### 4. 导入第一篇笔记

仓库附了一份[示例文本](examples/transaction-notes.txt)，可以直接上传：

```bash
curl --fail-with-body -i http://127.0.0.1:8000/documents/import \
  --form-string 'title=PostgreSQL transaction notes' \
  --form 'file=@examples/transaction-notes.txt;type=text/plain'
```

成功后会返回 `201` 和包含 `id`、`title`、`source_url`、`created_at` 的 JSON。打开前端，点击「刷新列表」，再点击这篇笔记的「查看原文」，就能看到文件里的内容。

也可以在 `/docs` 中展开 `POST /documents/import` → **Try it out**，填写 `title`、选择 `.txt` 文件后执行。每次成功导入都会新增一条记录，目前没有去重或删除功能。

使用完，在两个终端按 `Ctrl+C`，再运行 `docker compose stop db`。这会保留数据库；`docker compose down -v` 则会删除数据卷。

## 代码和接口

```text
React + TypeScript + Vite
          │ HTTP / JSON
          ▼
       FastAPI
          │ SQLAlchemy 2 + psycopg 3
          ▼
    PostgreSQL 18
```

数据库结构由 Alembic 管理。`documents` 表目前只有 `id`、`title`、`source_url`、`created_at`、`content` 五个字段，正文允许为空，兼容只保存标题和来源的记录。

| 接口 | 用途 |
| --- | --- |
| `POST /documents/import` | 上传 `title` + `file`，保存文本，成功返回 `201` |
| `POST /documents` | 用 JSON 创建标题和可选来源链接，不含正文 |
| `GET /documents` | 按 ID 升序返回元数据列表，不带正文 |
| `GET /documents/{id}` | 读取一篇文档及其正文；不存在时返回 `404` |
| `GET /health` | 检查 API，不访问数据库 |
| `GET /ready` | 执行 `SELECT 1`，成功返回 `200`，数据库检查失败返回 `503` |

来源链接只保存为元数据，不会抓取网页；文本上传接口不接收来源链接。文件超过 1 MiB 返回 `413`，扩展名不支持返回 `415`，标题或文本不合法返回 `422`。1 MiB 限制针对文件内容，不是整个 HTTP 请求。

代码入口：[API 路由](backend/nitobei/documents.py) · [数据库配置](backend/nitobei/database.py) · [迁移](backend/migrations/versions/) · [文档列表](frontend/src/DocumentList.tsx) · [原文阅读](frontend/src/DocumentDetail.tsx)

## 验证

不需要运行 PostgreSQL 的检查（等同于 `make check`）：

```bash
.venv/bin/python -m pytest -q
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

默认会跳过 PostgreSQL 集成测试。配置好 `.env`、启动本地数据库后，可以跑完整后端测试：

```bash
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -q
```

集成测试会创建随机命名的临时数据库，结束后删除这些测试库，需要当前数据库账号有建库权限。请使用本地开发实例。

测试覆盖了文本字节大小边界、中文和换行保存、提交失败时不返回成功，以及前端的空列表、加载失败、重试和快速切换文档。完整的阶段验证结果和实际停库实验见 [Day 09](docs/day-09.md)。

## 接下来

- [ ] 在网页里上传文本，完成浏览器内的导入和阅读流程。
- [ ] 用 PostgreSQL 全文检索做第一版搜索，配一组固定问题检查能否找对原文。
- [ ] 检索可用后，再接入模型回答问题，展示可核对的原文引用，记录质量和成本。

目前适合本地开发和演示：没有账户或权限系统，也没有编辑、分页、PDF/OCR、网页抓取、CI 或部署流程。先把已有的文本流程做好，再逐步增加这些能力。

## 开发与许可

我使用 ChatGPT 和 Codex 辅助开发，阶段记录保留在 [docs/](docs/)。

原创代码采用 [MIT License](LICENSE)，© 2026 Xi Qiao。第三方依赖与资源的说明见 [Third-party notices](THIRD_PARTY_NOTICES.md)。
