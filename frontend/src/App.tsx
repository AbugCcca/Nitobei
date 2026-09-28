import { useEffect, useState } from 'react'
import { fetchJson } from './api'
import DocumentList from './DocumentList'
import './App.css'

type ConnectionStatus = 'checking' | 'connected' | 'failed'

function App() {
  const [connectionStatus, setConnectionStatus] =
    useState<ConnectionStatus>('checking')

  const [serviceName, setServiceName] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    async function checkBackend() {
      try {
        const data = await fetchJson('/health', controller.signal)
        if (typeof data !== 'object' || data === null ||
            !('status' in data) || data.status !== 'ok' ||
            !('service' in data) || typeof data.service !== 'string') {
          throw new Error('Backend returned an unhealthy status')
        }
        if (controller.signal.aborted) return
        setServiceName(data.service)
        setConnectionStatus('connected')
      } catch (error) {
        if (controller.signal.aborted) return
        console.error('Unable to connect to backend:', error)
        setConnectionStatus('failed')
      }
    }

    checkBackend()
    return () => controller.abort()
  }, [])

  const statusContent = {
    checking: {
      title: '正在检查后端连接',
      description: 'React 正在请求 FastAPI 健康检查接口。',
    },
    connected: {
      title: '前后端连接正常',
      description: `已连接到后端服务：${serviceName}`,
    },
    failed: {
      title: '无法连接后端',
      description: '请确认 FastAPI 服务正在 127.0.0.1:8000 运行。',
    },
  }[connectionStatus]

  return (
    <main className="app">
      <header>
        <p className="eyebrow">EVIDENCE-FIRST TECHNICAL ASSISTANT</p>
        <h1>Nitobei</h1>
        <p className="subtitle">
          带证据引用与质量评测的技术知识助手
        </p>
      </header>

      <section className={`status-card ${connectionStatus}`}>
        <div className="status-dot" />
        <div>
          <h2>{statusContent.title}</h2>
          <p>{statusContent.description}</p>
        </div>
      </section>

      <DocumentList />

      <section className="next-step">
        <h2>当前开发进度</h2>
        <ol>
          <li className="completed">FastAPI 后端启动</li>
          <li className="completed">React 前端启动</li>
          <li className={connectionStatus === 'connected' ? 'completed' : ''}>
            连接前端与后端
          </li>
          <li className="completed">接入 PostgreSQL 数据库并展示文档列表</li>
        </ol>
      </section>
    </main>
  )
}

export default App
