import { useEffect, useRef, useState } from 'react'
import { fetchJson, HttpError, parseDocumentDetail, type DocumentDetailRecord } from './api'

type DetailState =
  | { status: 'loading' | 'missing' | 'failed' }
  | { status: 'success'; document: DocumentDetailRecord }

// The parent keys this component by ID so selection changes reset all state.
export default function DocumentDetail({ documentId }: { documentId: number }) {
  const [state, setState] = useState<DetailState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const busy = useRef(true)

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const document = parseDocumentDetail(
          await fetchJson(`/documents/${documentId}`, controller.signal), documentId,
        )
        if (!controller.signal.aborted) setState({ status: 'success', document })
      } catch (error) {
        if (!controller.signal.aborted) {
          setState({ status: error instanceof HttpError && error.status === 404 ? 'missing' : 'failed' })
        }
      } finally {
        if (!controller.signal.aborted) busy.current = false
      }
    }
    void load()
    return () => controller.abort()
  }, [documentId, attempt])

  function retry() {
    if (busy.current) return
    busy.current = true
    setState({ status: 'loading' })
    setAttempt((value) => value + 1)
  }

  return (
    <section className="document-detail" aria-labelledby="detail-heading" aria-busy={state.status === 'loading'}>
      <h2 id="detail-heading">文档原文 · ID {documentId}</h2>
      <div aria-live="polite">
        {state.status === 'loading' && <p>正在加载原文…</p>}
        {state.status === 'missing' && <p role="status">文档不存在（404）。</p>}
        {state.status === 'failed' && <p role="alert" className="documents-error">原文加载失败，请重试。</p>}
        {state.status === 'success' && <>
          <h3>{state.document.title}</h3>
          {state.document.content === null ? <p>该记录尚无正文</p> :
            <pre className="document-content">{state.document.content}</pre>}
        </>}
      </div>
      {(state.status === 'failed' || state.status === 'missing') &&
        <button type="button" onClick={retry}>重试原文</button>}
    </section>
  )
}
