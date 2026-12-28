import { useState, useEffect, useCallback, useRef } from 'react'
import FernlyDashboard from './components/ui/FernlyDashboard'
import { motion, AnimatePresence } from 'motion/react'

import type { StateResponse, Message, DraftResponse } from './types'

/* ---------- API ---------- */

function jsonBody(payload: object): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }
}

async function fetchState(): Promise<StateResponse> {
  const res = await fetch('/api/state')
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as { error?: string }).error || `상태 로드 실패(${res.status})`)
  return data as StateResponse
}

async function fetchCollect(): Promise<{ ok: boolean; account_status: Record<string, string>; account_counts: Record<string, { processed: number; duplicates: number; failures: number }> }> {
  const res = await fetch('/api/collect', jsonBody({}))
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as { error?: string }).error || `수집 실패(${res.status})`)
  return data as { ok: boolean; account_status: Record<string, string>; account_counts: Record<string, { processed: number; duplicates: number; failures: number }> }
}

async function fetchTelegramTest(): Promise<{ ok: boolean; error?: string; message?: string }> {
  const res = await fetch('/api/telegram/test', jsonBody({}))
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as { error?: string }).error || `텔레그램 테스트 실패(${res.status})`)
  return data as { ok: boolean; error?: string; message?: string }
}

async function fetchDraftFromBody(account: string, message_id: string): Promise<DraftResponse> {
  const res = await fetch('/api/draft-from-body', jsonBody({ account, message_id }))
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as { error?: string }).error || `초안 생성 실패(${res.status})`)
  return data as DraftResponse
}

async function fetchApproveCancel(path: '/api/approve' | '/api/cancel', account: string, message_id: string, usage_date: string): Promise<{ ok: boolean; status: string | null }> {
  const res = await fetch(path, jsonBody({ account, message_id, usage_date }))
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error((data as { error?: string }).error || `예약 ${path.slice(5)} 실패(${res.status})`)
  return data as { ok: boolean; status: string | null }
}

/* ---------- 메인 앱 ---------- */

function App() {
  const [state, setState] = useState<StateResponse | null>(null)
  const [maskMode, setMaskMode] = useState(true)
  const [collecting, setCollecting] = useState(false)
  const [collectStatus, setCollectStatus] = useState('')
  const [selectedMessage, setSelectedMessage] = useState<Message | null>(null)
  const [draftResult, setDraftResult] = useState<DraftResponse | null>(null)
  const [loadingDraft, setLoadingDraft] = useState(false)
  const [roadmapOpen, setRoadmapOpen] = useState(false)
  const collectAbortedRef = useRef(false)

  // 쿼리 파라미터로 상세 자동 열기
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const account = params.get('account')
    const id = params.get('id')
    if (account && id && state) {
      const found = state.messages.find((m) => m.account === account && m.message_id === id)
      if (found) setSelectedMessage(found)
    }
  }, [state])

  // 상태 로드
  const loadState = useCallback(async () => {
    try {
      const data = await fetchState()
      setState(data)
    } catch (err) {
      console.error('상태 로드 실패:', err)
    }
  }, [])

  useEffect(() => { loadState() }, [loadState])

  // 수집
  const doCollect = useCallback(async () => {
    if (collecting) return
    collectAbortedRef.current = false
    setCollecting(true)
    setCollectStatus('수집 중…')
    try {
      const data = await fetchCollect()
      const parts: string[] = []
      for (const [acc, st] of Object.entries(data.account_status || {})) {
        const counts = data.account_counts?.[acc] || {}
        parts.push(`${acc}: ${st} (처리 ${counts.processed || 0}, 중복 ${counts.duplicates || 0}, 실패 ${counts.failures || 0})`)
      }
      setCollectStatus(parts.length > 0 ? `수집 완료 — ${parts.join(' · ')}` : '수집 완료')
      await loadState()
    } catch (err) {
      setCollectStatus((err as Error).message)
    } finally {
      setCollecting(false)
    }
  }, [collecting, loadState])

  // 텔레그램 테스트
  const doTelegramTest = useCallback(async () => {
    try {
      const data = await fetchTelegramTest()
      if (data.ok) {
        setCollectStatus(data.message || '테스트 텔레그램 알림 발송 완료')
        await loadState()
      } else {
        setCollectStatus(`테스트 알림 실패: ${data.error || '알 수 없는 오류'}`)
      }
    } catch (err) {
      if ((err as Error).message.includes('키링') || (err as Error).message.includes('등록되지')) {
        setCollectStatus('텔레그램 토큰이 키링에 등록되지 않았어요. `python -B -m mailbot auth-telegram` 실행 필요')
      } else {
        setCollectStatus((err as Error).message)
      }
    }
  }, [loadState])

  // 드로어 → 초안 생성
  const doDraft = useCallback(async () => {
    if (!selectedMessage) return
    setLoadingDraft(true)
    try {
      const data = await fetchDraftFromBody(selectedMessage.account, selectedMessage.message_id)
      setDraftResult(data)
    } catch (err) {
      setCollectStatus((err as Error).message)
      setDraftResult(null)
    } finally {
      setLoadingDraft(false)
    }
  }, [selectedMessage])

  // 클립보드 복사
  const doCopy = useCallback(async () => {
    if (draftResult?.draft?.text) {
      try {
        await navigator.clipboard.writeText(draftResult.draft.text)
        setCollectStatus('초안이 클립보드에 복사됐어요.')
      } catch {
        setCollectStatus('자동 복사가 안 됐어요. 표시된 초안을 직접 선택해 복사해 주세요.')
      }
    } else if (selectedMessage) {
      const text = `[${selectedMessage.account}] ${selectedMessage.sender}: ${selectedMessage.subject}`
      try {
        await navigator.clipboard.writeText(text)
        setCollectStatus('선택한 메일 정보가 클립보드에 복사됐어요.')
      } catch {
        setCollectStatus('복사가 안 됐어요.')
      }
    }
  }, [draftResult, selectedMessage])

  // 예약 승인/취소
  const doApprove = useCallback(async () => {
    if (!draftResult) return
    try {
      const data = await fetchApproveCancel('/api/approve', draftResult.account,
        (draftResult.result as { message_id?: string }).message_id || '', draftResult.usage_date)
      if (data.ok) {
        setDraftResult({ ...draftResult, draft: { ...draftResult.draft!, status: data.status! } })
        setCollectStatus(`예약 승인: ${data.status}`)
        await loadState()
      }
    } catch (err) {
      setCollectStatus((err as Error).message)
    }
  }, [draftResult, loadState])

  const doCancel = useCallback(async () => {
    if (!draftResult) return
    try {
      const data = await fetchApproveCancel('/api/cancel', draftResult.account,
        (draftResult.result as { message_id?: string }).message_id || '', draftResult.usage_date)
      if (data.ok) {
        setDraftResult({ ...draftResult, draft: { ...draftResult.draft!, status: data.status! } })
        setCollectStatus(`예약 취소: ${data.status}`)
        await loadState()
      }
    } catch (err) {
      setCollectStatus((err as Error).message)
    }
  }, [draftResult, loadState])

  return (
    <div style={{ minHeight: '100vh', background: '#ffffff' }}>
      {/* 수집 상태 바 */}
      <AnimatePresence>
        {collectStatus && !collecting && (
          <motion.div
            className="collect-progress-bar visible"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            style={{
              position: 'fixed', bottom: 0, left: 0, right: 0,
              background: '#1b2a23', color: '#fff',
              padding: '8px 16px', fontSize: 12, fontWeight: 600,
              zIndex: 60, display: 'flex', alignItems: 'center',
              justifyContent: 'center', gap: 8,
              boxShadow: '0 -2px 8px rgba(0,0,0,0.1)',
            }}
          >
            <span style={{ flex: 1, textAlign: 'center' }}>{collectStatus}</span>
          </motion.div>
        )}
      </AnimatePresence>

      <FernlyDashboard
        state={state}
        maskMode={maskMode}
        onToggleMask={() => setMaskMode((v) => !v)}
        onCollect={doCollect}
        collecting={collecting}
        collectStatus={collectStatus}
        onTelegramTest={doTelegramTest}
        onOpenDrawer={setSelectedMessage}
        onCloseDrawer={() => { setSelectedMessage(null); setDraftResult(null) }}
        selectedMessage={selectedMessage}
        draftingMessageId={selectedMessage?.message_id ?? null}
        draftResult={draftResult}
        loadingDraft={loadingDraft}
        onDraft={doDraft}
        onCopy={doCopy}
        onApprove={doApprove}
        onCancel={doCancel}
        onOpenRoadmap={() => setRoadmapOpen(true)}
        roadmapOpen={roadmapOpen}
      />
    </div>
  )
}

export default App
