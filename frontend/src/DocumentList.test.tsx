import { StrictMode } from 'react'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import App from './App'
import DocumentList from './DocumentList'

const document = {
  id: 3, title: 'Example document', source_url: 'https://example.com/',
  created_at: '2026-09-28T15:31:44Z',
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('renders titles, safe source links, local times, and missing sources', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json([
    document, { ...document, id: 4, title: 'No source', source_url: null },
  ])))
  const { container } = render(<DocumentList />)
  expect(screen.getByText('正在加载文档…')).toBeTruthy()
  expect(await screen.findByText('Example document')).toBeTruthy()
  const link = screen.getByRole('link', { name: '查看来源' })
  expect(link.getAttribute('href')).toBe(document.source_url)
  expect(link.getAttribute('rel')).toBe('noopener noreferrer')
  expect(screen.getByText('未提供来源')).toBeTruthy()
  expect(container.querySelector('time')?.dateTime).toBe(document.created_at)
  expect(container.querySelector('time')?.textContent).toBe(new Date(document.created_at).toLocaleString('zh-CN'))
})

test('an empty successful response is distinct from failure', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json([])))
  render(<DocumentList />)
  expect(await screen.findByText('暂无文档')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('503 keeps health separate and retry recovers', async () => {
  let attempts = 0
  vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(
    url.endsWith('/health') ? json({ status: 'ok', service: 'nitobei' }) :
      ++attempts === 1 ? json({ detail: 'Database unavailable' }, 503) : json([document]),
  )))
  render(<App />)
  expect(await screen.findByRole('alert')).toBeTruthy()
  expect(await screen.findByText('前后端连接正常')).toBeTruthy()
  expect(screen.queryByText('暂无文档')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '重试' }))
  expect(await screen.findByText('Example document')).toBeTruthy()
  expect(attempts).toBe(2)
})

test('failed refresh removes old results and duplicate clicks cannot overlap', async () => {
  let finish!: (response: Response) => void
  const fetch = vi.fn().mockResolvedValueOnce(json([document])).mockImplementationOnce(
    () => new Promise<Response>((resolve) => { finish = resolve }),
  )
  vi.stubGlobal('fetch', fetch)
  render(<DocumentList />)
  await screen.findByText('Example document')
  const refresh = screen.getByRole('button', { name: '刷新列表' })
  fireEvent.click(refresh)
  fireEvent.click(refresh)
  expect(fetch).toHaveBeenCalledTimes(2)
  expect((refresh as HTMLButtonElement).disabled).toBe(true)
  expect(screen.queryByText('Example document')).toBeNull()
  await act(async () => finish(json({}, 503)))
  expect(await screen.findByRole('alert')).toBeTruthy()
})

test.each([
  [{ ...document, source_url: 'javascript:alert(1)' }],
  [{ ...document, created_at: 'not-a-date' }],
  [{ ...document, id: '3' }],
  { documents: [] },
])('rejects malformed payloads instead of rendering them', async (body) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(body)))
  render(<DocumentList />)
  expect(await screen.findByRole('alert')).toBeTruthy()
  expect(screen.queryByRole('link')).toBeNull()
})

test('network errors show failure', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Network failure')))
  render(<DocumentList />)
  expect(await screen.findByRole('alert')).toBeTruthy()
})

test('cleanup aborts requests and stale StrictMode responses cannot replace current data', async () => {
  let finishOld!: (response: Response) => void
  const signals: AbortSignal[] = []
  const fetch = vi.fn((_url: string, options: RequestInit) => {
    signals.push(options.signal as AbortSignal)
    return signals.length === 1
      ? new Promise<Response>((resolve) => { finishOld = resolve })
      : Promise.resolve(json([document]))
  })
  vi.stubGlobal('fetch', fetch)
  const { unmount } = render(<StrictMode><DocumentList /></StrictMode>)
  await screen.findByText('Example document')
  expect(signals[0].aborted).toBe(true)
  await act(async () => finishOld(json([{ ...document, title: 'Stale document' }])))
  expect(screen.queryByText('Stale document')).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
  unmount()
  expect(signals[1].aborted).toBe(true)
})
