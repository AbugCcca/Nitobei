import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import DocumentDetail from './DocumentDetail'
import DocumentList from './DocumentList'

const record = { id: 4, title: 'Note', source_url: null, created_at: '2026-09-28T15:31:44Z' }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('renders exact content as text, never HTML', async () => {
  const content = '  <img src=x onerror="alert(1)">\n<script>alert(1)</script>  '
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ ...record, content })))
  const { container } = render(<DocumentDetail documentId={4} />)
  expect(screen.getByText('正在加载原文…')).toBeTruthy()
  await screen.findByText('Note')
  expect(container.querySelector('pre')?.textContent).toBe(content)
  expect(container.querySelector('img, script')).toBeNull()
})

test.each([null, ''])('distinguishes null content from an empty string (%s)', async (content) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ ...record, content })))
  const { container } = render(<DocumentDetail documentId={4} />)
  await screen.findByText('Note')
  expect(screen.queryByText('该记录尚无正文') !== null).toBe(content === null)
  expect(container.querySelector('pre') !== null).toBe(content === '')
})

test('404 is distinct from service failure', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({}, 404)))
  render(<DocumentDetail documentId={4} />)
  expect(await screen.findByText('文档不存在（404）。')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('503 retries successfully', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(json({}, 503))
    .mockResolvedValueOnce(json({ ...record, content: 'Recovered' })))
  render(<DocumentDetail documentId={4} />)
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: '重试原文' }))
  expect(await screen.findByText('Recovered')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

test.each([{ ...record }, { ...record, content: 123 }, { ...record, id: 8, content: 'Wrong' }])(
  'rejects invalid detail responses', async (body) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(body)))
    render(<DocumentDetail documentId={4} />)
    expect(await screen.findByRole('alert')).toBeTruthy()
  },
)

test('switching from the list aborts and ignores a late previous response', async () => {
  let finishOld!: (response: Response) => void
  let oldSignal: AbortSignal | undefined
  vi.stubGlobal('fetch', vi.fn((url: string, options: RequestInit) => {
    if (url.endsWith('/documents')) return Promise.resolve(json([record, { ...record, id: 3, title: 'Other' }]))
    if (url.endsWith('/4')) {
      oldSignal = options.signal as AbortSignal
      return new Promise<Response>((resolve) => { finishOld = resolve })
    }
    return Promise.resolve(json({ ...record, id: 3, title: 'Other', content: 'Current body' }))
  }))
  const { container } = render(<DocumentList />)
  fireEvent.click(await screen.findByRole('button', { name: '查看原文：Note' }))
  expect(screen.getByText('正在加载原文…')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看原文：Other' }))
  await screen.findByText('Current body')
  expect(oldSignal?.aborted).toBe(true)
  await act(async () => finishOld(json({ ...record, content: 'Stale body' })))
  expect(container.querySelector('pre')?.textContent).toBe('Current body')
  expect(screen.queryByText('Stale body')).toBeNull()
})
