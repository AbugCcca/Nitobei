import { useEffect, useRef, useState } from 'react'
import { fetchJson, parseDocuments, type DocumentRecord } from './api'
import DocumentDetail from './DocumentDetail'

type ListState =
  | { status: 'loading' | 'empty' | 'failed' }
  | { status: 'success'; documents: DocumentRecord[] }

export default function DocumentList() {
  const [state, setState] = useState<ListState>({ status: 'loading' })
  const [requestNumber, setRequestNumber] = useState(0)
  const busy = useRef(true)
  const [selectedId, setSelectedId] = useState<number | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    busy.current = true

    async function loadDocuments() {
      try {
        const documents = parseDocuments(await fetchJson('/documents', controller.signal))
        if (controller.signal.aborted) return
        setState(documents.length ? { status: 'success', documents } : { status: 'empty' })
      } catch {
        if (!controller.signal.aborted) setState({ status: 'failed' })
      } finally {
        if (!controller.signal.aborted) busy.current = false
      }
    }

    void loadDocuments()
    return () => controller.abort()
  }, [requestNumber])

  function refresh() {
    // Guard immediately, before React renders the disabled button.
    if (busy.current) return
    busy.current = true
    setState({ status: 'loading' })
    setRequestNumber((number) => number + 1)
  }

  return (
    <section className="documents" aria-labelledby="documents-heading">
      <div className="documents-heading">
        <h2 id="documents-heading">技术资料</h2>
        <button type="button" onClick={refresh} disabled={state.status === 'loading'}>
          {state.status === 'failed' ? '重试' : '刷新列表'}
        </button>
      </div>
      <p className="documents-hint">基础连接正常不代表数据库可用；以下状态反映文档请求结果。</p>
      <div aria-live="polite" aria-busy={state.status === 'loading'}>
        {state.status === 'loading' && <p>正在加载文档…</p>}
        {state.status === 'empty' && <p>暂无文档</p>}
        {state.status === 'failed' && (
          <p role="alert" className="documents-error">文档加载失败，请确认后端和数据库可用后重试。</p>
        )}
        {state.status === 'success' && (
          <ul className="document-list">
            {state.documents.map((document) => (
              <li key={document.id}>
                <h3>{document.title}</h3>
                <button type="button" onClick={() => setSelectedId(document.id)}
                  aria-label={`查看原文：${document.title}`} aria-pressed={selectedId === document.id}>
                  查看原文
                </button>
                {document.source_url === null ? <p>未提供来源</p> : (
                  <a href={document.source_url} target="_blank" rel="noopener noreferrer">查看来源</a>
                )}
                <p className="document-time">创建于 <time dateTime={document.created_at}>
                  {new Date(document.created_at).toLocaleString('zh-CN')}
                </time></p>
              </li>
            ))}
          </ul>
        )}
      </div>
      {selectedId !== null && <DocumentDetail key={selectedId} documentId={selectedId} />}
    </section>
  )
}
