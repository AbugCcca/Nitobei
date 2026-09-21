# Day 01：建立前后端连接

## 本阶段目标

让 React 首页请求 FastAPI 的健康接口，并显示连接结果。

## 已完成

- 创建 Python 虚拟环境，安装 FastAPI 和 Uvicorn。
- 实现 GET /health，返回 status 和 service。
- 使用 Vite 创建 React + TypeScript 前端。
- 将示例页面替换为 Nitobei 首页。
- 使用 fetch 请求后端，显示 checking、connected、failed 三种状态。
- 配置 CORS，允许 localhost:5173 和 127.0.0.1:5173。
- 配置 Git 忽略规则，排除依赖、构建产物和本地环境文件。

## 数据流

页面加载 → 发起 GET /health → FastAPI 返回 JSON → React 更新状态 → 页面显示连接结果。

## 核心知识点

- 虚拟环境：隔离项目使用的 Python 依赖。
- React 组件：描述页面如何显示。
- useState：保存状态，更新状态会触发重新渲染。
- useEffect：在组件渲染后执行请求等副作用。
- async/await：让异步请求按容易阅读的顺序表达。
- TypeScript：在开发和构建时检查类型，不会自动验证服务器实际返回的数据。
- CORS：浏览器根据后端声明，决定是否允许前端读取跨来源响应；它不是身份认证。
- /health 返回 200：该接口能够正常响应，不代表未来的数据库一定可用。
- / 返回 404：后端没有定义根路径，不代表整个服务故障。
- .gitignore：忽略未跟踪文件，不会自动移除已经被 Git 跟踪的文件。

## 验证记录

- 后端运行时，前端显示绿色“前后端连接正常”。
- 停止后端并刷新页面，前端显示红色“无法连接后端”。
- 重启后端并刷新页面，恢复正常。
- npm --prefix frontend run lint：通过。
- npm --prefix frontend run build：通过。
- 恢复开发后，重新启动前后端，确认连接正常。
- 检查指定依赖目录、构建产物和 .env：未被 Git 跟踪，忽略规则生效。

## 已有提交

- 31aae86 feat: initialize FastAPI health endpoint
- 32387cf feat: connect React frontend to FastAPI

## 下一步

先检查 Docker Desktop 和 PostgreSQL 的安装情况，再确定数据库运行方式。暂不加入模型 API、检索或用户系统。