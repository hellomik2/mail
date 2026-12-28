import { useState, useEffect, useCallback, useRef } from 'react'
import {
  LayoutDashboard,
  Bell,
  MessageSquare,
  FileText,
  RefreshCw,
  ShieldCheck,
  Eye,
  EyeOff,
  Clock,
  Users,
  CheckCircle2,
  AlertTriangle,
  Paperclip,
  ChevronRight,
  X,
  Copy,
  Check,
  Mail,
  Send,
} from 'lucide-react'
import { motion, AnimatePresence } from 'motion/react'
import '../../styles/fernly.css'
import type { StateResponse, Message, DraftResponse, Account } from '../../types'

interface ApproveCancelResponse {
  ok: boolean
  status: string | null
}

/* ---------- 헬퍼 ---------- */

function maskIfNeeded(text: string, maskMode: boolean): string {
  if (!maskMode || !text) return text || ''
  return text
    .replace(/[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})/g, '***@$1')
    .replace(/\b\d{6}-\d{7}\b/g, '******-*******')
    .replace(/\b\d{3}-\d{2}-\d{5}\b/g, '***-**-*****')
    .replace(/\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b/g, '****-****-****-****')
    .replace(/\b01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}\b/g, '010-****-****')
    .replace(/\b\d{12,}\b/g, '************')
}

function formatRelativeTime(iso: string | null): string {
  if (!iso) return '-'
  const d = new Date(iso)
  const diff = Date.now() - d.getTime()
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return '방금 전'
  if (mins < 60) return `${mins}분 전`
  const hrs = Math.floor(mins / 60)
  if (hrs < 24) return `${hrs}시간 전`
  return d.toLocaleDateString('ko-KR', { month: 'short', day: 'numeric' })
}

function categoryBadgeClass(category: string): string {
  if (category === '작업 필요') return 'work'
  if (category === '답장 필요') return 'reply'
  if (category === '확인 필요') return 'check'
  if (category === '광고성·스팸') return 'ad'
  return ''
}

function accountInitial(id: string): string {
  return id.slice(0, 2).toUpperCase()
}

/* ---------- 잠긴 뷰 (LockedView) ---------- */

interface LockedViewProps {
  open: boolean
  onClose: () => void
}

function LockedView({ open, onClose }: LockedViewProps) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="locked-view-overlay"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
        >
          <motion.div
            className="locked-view-card"
            initial={{ opacity: 0, scale: 0.96, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 8 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="locked-view-head">
              <div className="locked-view-title">
                <Mail size={16} />
                2호 · 카톡 매물 정리 에이전트
              </div>
              <button className="locked-view-close" onClick={onClose} aria-label="닫기">
                <X size={16} />
              </button>
            </div>
            <div className="locked-view-body">
              <div className="locked-badge">
                <AlertTriangle size={12} />
                미구현 · 다음 확장
              </div>
              <div className="locked-roadmap-steps">
                <div className="roadmap-step">
                  <div className="roadmap-step-num">1</div>
                  <div className="roadmap-step-content">
                    <div className="roadmap-step-title">로컬 PC 카톡 화면 읽기</div>
                    <div className="roadmap-step-desc">
                      로컬 PC 화면의 카카오톡 매물 대화방을 OCR/구조화해 매물 객체(부동산 유형, 면적, 가격, 위치, 연락처)로 추출
                    </div>
                  </div>
                  <span className="roadmap-step-status">미구현</span>
                </div>
                <div className="roadmap-step">
                  <div className="roadmap-step-num">2</div>
                  <div className="roadmap-step-content">
                    <div className="roadmap-step-title">빠릿(briefing-app) 매물 구조화</div>
                    <div className="roadmap-step-desc">
                      추출한 매물 객체를 빠릿 내부 포맷으로 정규화하고, 고객용·내부용 구분 태그와 신뢰도 점수를 부여
                    </div>
                  </div>
                  <span className="roadmap-step-status">미구현</span>
                </div>
                <div className="roadmap-step">
                  <div className="roadmap-step-num">3</div>
                  <div className="roadmap-step-content">
                    <div className="roadmap-step-title">pparit.com 하위 고객용·내부용 분리 링크 실시간 갱신</div>
                    <div className="roadmap-step-desc">
                      정규화된 매물 정보를 pparit.com 하위 고객용 공개 링크와 내부용 관리 링크로 분리 생성, 변경 발생 시 실시간 갱신
                    </div>
                  </div>
                  <span className="roadmap-step-status">미구현</span>
                </div>
              </div>
            </div>
            <div className="locked-view-foot">
              <span> local-only · 자동 발송 없음 · C:\dev\briefing / pparit.com 운영 DB 접근 없음</span>
              <button className="drawer-btn primary" onClick={onClose} style={{ flex: 0 }}>
                확인 완료
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

/* ---------- 드릴다운 드로어 ---------- */

interface DrawerProps {
  message: Message | null
  maskMode: boolean
  onClose: () => void
  onDraft: () => void
  onCopy: () => void
  onApprove: () => void
  onCancel: () => void
  draftResult: DraftResponse | null
  loadingDraft: boolean
}

function Drawer({
  message,
  maskMode,
  onClose,
  onDraft,
  onCopy,
  onApprove,
  onCancel,
  draftResult,
  loadingDraft,
}: DrawerProps) {
  if (!message) return null

  const hasHighRisk = message.high_risk_reasons.length > 0 || message.attachment_flag
  const detailSender = maskIfNeeded(message.sender, maskMode)
  const detailSubject = maskIfNeeded(message.subject, maskMode)

  return (
    <div className="drawer-overlay" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <div className="drawer-title">
            <Eye size={14} />
            메일 상세 · {message.account}
          </div>
          <button className="drawer-close" onClick={onClose} aria-label="상세 닫기">
            <X size={14} />
          </button>
        </div>
        <div className="drawer-body">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
            <div className="drawer-field">
              <span className="drawer-field-label">발신자</span>
              <span className="drawer-field-value">{detailSender}</span>
            </div>
            <div className="drawer-field">
              <span className="drawer-field-label">제목</span>
              <span className="drawer-field-value">{detailSubject || '(제목 없음)'}</span>
            </div>
            <div className="drawer-field">
              <span className="drawer-field-label">수신 시각</span>
              <span className="drawer-field-value" style={{ fontFamily: '"SF Mono", Consolas, monospace', fontSize: 12 }}>
                {message.received_at ? new Date(message.received_at).toLocaleString('ko-KR') : '-'}
              </span>
            </div>
          </div>

          <div className="drawer-divider" />

          <div className="drawer-field">
            <span className="drawer-field-label">분류</span>
            <span className={`status-badge ${categoryBadgeClass(message.category).replace('ad', 'unknown')}`}>
              {message.category}
            </span>
          </div>
          <div className="drawer-field">
            <span className="drawer-field-label">하위 유형</span>
            <span className="drawer-field-value">{message.subtype || '-'}</span>
          </div>
          <div className="drawer-field">
            <span className="drawer-field-label">신뢰도</span>
            <span className="drawer-field-value" style={{ fontFamily: '"SF Mono", Consolas, monospace' }}>
              {(message.confidence * 100).toFixed(0)}%
            </span>
          </div>

          <div className="drawer-divider" />

          <div className="drawer-section-title">
            <Eye size={12} /> 분류 근거
          </div>
          <p className="drawer-reason">{message.reason || '-'}</p>

          {hasHighRisk && (
            <>
              <div className="drawer-divider" />
              <div className="drawer-section-title" style={{ color: '#991b1b' }}>
                <AlertTriangle size={12} /> 고위험 차단 사유
              </div>
              {message.high_risk_reasons.length > 0 && (
                <ul className="drawer-reason-list">
                  {message.high_risk_reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              )}
              {message.attachment_flag && (
                <ul className="drawer-reason-list">
                  <li>첨부 파일 존재 · 본문만으로 처리 불가</li>
                </ul>
              )}
            </>
          )}

          <div className="drawer-divider" />

          <div className="drawer-section-title">
            <FileText size={12} /> 초안 후보
          </div>
          {message.draft_eligible ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {message.body_status === 'ready' ? (
                <span className="status-badge ok">
                  <Check size={10} /> 초안 후보 가능 · 임시 본문 있음
                </span>
              ) : message.body_status === 'expired' ? (
                <span className="status-badge auth">
                  <AlertTriangle size={10} /> 임시 본문 만료
                </span>
              ) : (
                <span className="status-badge unknown">
                  <AlertTriangle size={10} /> 임시 본문 없음
                </span>
              )}
              {message.draft_block_reasons.length > 0 && (
                <p style={{ fontSize: 12, color: '#7c2d12', marginTop: 4 }}>
                  보류: {message.draft_block_reasons.join(', ')}
                </p>
              )}
            </div>
          ) : (
            <span className="status-badge unknown">초안 후보 불가</span>
          )}

          {message.body_status === 'ready' && maskMode && (
            <>
              <div className="drawer-divider" />
              <div className="drawer-section-title">
                <EyeOff size={12} /> 마스킹된 미리보기 본문
              </div>
              <div className="drawer-preview">
                {maskIfNeeded('(임시 본문은 마스킹 모드에서 표시되지 않아요. 마스킹 토글을 끄면 확인할 수 있어요.)', true)}
              </div>
            </>
          )}

          {draftResult && (
            <>
              <div className="drawer-divider" />
              <div className="drawer-section-title">
                <FileText size={12} /> 생성된 초안
              </div>
              {draftResult.allowed && draftResult.draft ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div className="drawer-field">
                    <span className="drawer-field-label">상태</span>
                    <span className={`status-badge ${draftResult.draft.status === 'approved' ? 'ok' : 'unknown'}`}>
                      {draftResult.draft.status}
                    </span>
                  </div>
                  {draftResult.draft.template_name && (
                    <div className="drawer-field">
                      <span className="drawer-field-label">템플릿</span>
                      <span className="drawer-field-value" style={{ fontSize: 12 }}>{draftResult.draft.template_name}</span>
                    </div>
                  )}
                  <div className="drawer-preview">{maskIfNeeded(draftResult.draft.text, maskMode)}</div>
                  {draftResult.draft.evidence.length > 0 && (
                    <>
                      <div className="drawer-section-title">
                        <Check size={12} /> 원문 근거
                      </div>
                      {draftResult.draft.evidence.map((e, i) => (
                        <p key={i} style={{ fontSize: 12, color: '#5a8a6f', padding: '3px 0', borderBottom: '1px solid #f0f5f2' }}>
                          · {e}
                        </p>
                      ))}
                    </>
                  )}
                </div>
              ) : (
                <p style={{ fontSize: 12, color: '#7c2d12' }}>초안을 만들 수 없어요: {draftResult.reasons.join(', ')}</p>
              )}
            </>
          )}
        </div>

        {message.body_status === 'ready' && message.draft_eligible && (
          <div className="drawer-actions">
            {loadingDraft ? (
              <button className="drawer-btn primary" disabled>
                <RefreshCw size={12} style={{ marginRight: 4, animation: 'spin 1s linear infinite' }} />
                초안 생성 중…
              </button>
            ) : (
              <button className="drawer-btn primary" onClick={onDraft}>
                <FileText size={12} style={{ marginRight: 4 }} />
                초안 생성
              </button>
            )}
            <button className="drawer-btn" onClick={onCopy}>
              <Copy size={12} style={{ marginRight: 4 }} />
              클립보드 복사
            </button>
            {draftResult && draftResult.draft && draftResult.draft.status === '초안' && (
              <>
                <button className="drawer-btn danger" onClick={onApprove}>
                  예약 승인
                </button>
                <button className="drawer-btn outline" onClick={onCancel}>
                  예약 취소
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

/* ---------- 칸반 카드 ---------- */

interface KanbanCardProps {
  message: Message
  maskMode: boolean
  onClick: () => void
}

function KanbanCard({ message, maskMode, onClick }: KanbanCardProps) {
  const sender = maskIfNeeded(message.sender, maskMode)
  const subject = maskIfNeeded(message.subject, maskMode)
  const hasHighRisk = message.high_risk_reasons.length > 0 || message.attachment_flag
  const isDone = message.visibility === 'none' || message.category === '광고성·스팸'

  let cls = 'kanban-card'
  if (hasHighRisk && message.category !== '광고성·스팸') cls += ' highrisk'
  else if (message.category === '답장 필요') cls += ' reply-ready'
  else if (message.category === '확인 필요') cls += ' checking'
  else if (isDone) cls += ' done'

  const tags: Array<{ label: string; cls: string }> = []
  if (message.category === '작업 필요') tags.push({ label: '작업', cls: 'work' })
  if (message.category === '답장 필요') tags.push({ label: '답장', cls: 'reply' })
  if (message.category === '확인 필요') tags.push({ label: '확인', cls: 'check' })
  if (hasHighRisk && message.category !== '광고성·스팸') tags.push({ label: '고위험', cls: 'highrisk' })
  if (message.attachment_flag) tags.push({ label: '첨부', cls: 'attach' })
  if (isDone && message.category !== '광고성·스팸') tags.push({ label: '완료', cls: 'done' })
  if (message.category === '광고성·스팸') tags.push({ label: '광고성·스팸', cls: 'ad' })

  return (
    <div className={cls} onClick={onClick} role="button" tabIndex={0}>
      <div className="kanban-card-sender">{sender}</div>
      <div className="kanban-card-subject">{subject || '(제목 없음)'}</div>
      <div className="kanban-card-meta">
        {tags.map((t) => (
          <span key={t.label} className={`kanban-tag ${t.cls}`}>{t.label}</span>
        ))}
      </div>
      <div className="kanban-card-time">{formatRelativeTime(message.received_at)}</div>
    </div>
  )
}

/* ---------- 계정 헬스 카드 ---------- */

interface HealthCardProps {
  account: Account
  health: { last_status: string; last_success_at: string | null } | undefined
}

function HealthCard({ account, health }: HealthCardProps) {
  const status = health?.last_status || 'unknown'
  const statusCls = status === 'ok' ? 'ok' : status === 'auth_stopped' ? 'auth' : status === 'error' ? 'err' : 'unknown'
  const statusLabel = status === 'ok' ? '정상' : status === 'auth_stopped' ? '인증 끊김' : status === 'error' ? '오류' : status === 'deferred' ? '지연' : status === 'no_new' ? '새 메일 없음' : '알 수 없음'

  let avatarCls = 'biz'
  if (account.id === 'worua19') avatarCls = 'worua'
  else if (account.id === 'ollegim') avatarCls = 'ollegim'

  return (
    <div className="team-card">
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
        <div className={`team-avatar ${avatarCls}`}>{accountInitial(account.id)}</div>
        <div className="team-info">
          <div className="team-name">{account.id}</div>
          <div className={`team-status ${statusCls}`}>
            <span className="team-status-dot" />
            {statusLabel}
          </div>
          <div style={{ fontSize: 11, color: '#8aa89c', marginTop: 2 }}>
            {account.address}
          </div>
        </div>
      </div>
      <div className="team-bottom">
        <span>{account.provider === 'gmail' ? 'Gmail' : 'Naver'} · 허용 {account.allowed_count}명</span>
        {health?.last_success_at ? (
          <span style={{ fontFamily: '"SF Mono", Consolas, monospace' }}>
            {formatRelativeTime(health.last_success_at)}
          </span>
        ) : (
          <span>실행 기록 없음</span>
        )}
      </div>
      {account.allowed_count > 0 && (
        <div className="allowed-senders">
          {Array.from({ length: Math.min(account.allowed_count, 3) }).map((_, i) => (
            <span key={i} className="allowed-pill">허용 발신자 {i + 1}</span>
          ))}
          {account.allowed_count > 3 && (
            <span className="allowed-pill">+{account.allowed_count - 3}명 더</span>
          )}
        </div>
      )}
    </div>
  )
}

/* ---------- 텔레그램 알림 카드 ----------
 * LiveNotificationFeed의 message 카드와 동일한 비주얼.
 * delivery 카드의 4단계 진행 바 포함.
 */

interface TgNotification {
  id: number
  account: string
  message_id: string
  event_type: string
  tier: number
  status: string
  preview_masked: string
  error_type: string | null
  sent_at: string | null
}

interface NotificationCardProps {
  n: TgNotification
  maskMode: boolean
  onCopyCliphandle: () => void
}

const TG_STEPS = ['수집', '분류', '안전검사', '텔레그램 발송']

function NotificationCardInner({ n, maskMode, onCopyCliphandle }: NotificationCardProps) {
  const sentTime = n.sent_at ? formatRelativeTime(n.sent_at) : '대기 중'
  const tierLabel = n.tier === 1 ? '즉시 알림' : n.tier === 2 ? '무음 요약' : '기타'

  // progress: sent → 모두 done, failed → 수집까지, pending → 수집만
  let stepStates: Array<'done' | 'current' | 'pending'> = ['pending', 'pending', 'pending', 'pending']
  if (n.status === 'sent') stepStates = ['done', 'done', 'done', 'done']
  else if (n.status === 'failed') stepStates = ['done', 'done', 'done', 'pending']

  return (
    <div className={`notification-card tier-${n.tier}`}>
      <div className="notification-card-header">
        <span className="notification-account">{n.account}</span>
        <span className={`notification-tier t${n.tier}`}>{tierLabel}</span>
        <span className="notification-time">{sentTime}</span>
      </div>
      <div className="notification-actions">
        <button className="copy-btn" onClick={onCopyCliphandle} title="알림 내용을 클립보드에 복사">
          <Copy size={10} /> 복사
        </button>
      </div>
      <div className="notification-body">
        <code>{n.account}</code> · {maskIfNeeded(n.preview_masked, maskMode) || '(내용 없음)'}
      </div>
      {n.event_type === 'auth_stopped' && (
        <div className="notification-body" style={{ background: '#fef3e7', borderColor: '#fcd9a8', color: '#7c2d12' }}>
          <strong>계정 인증 끊김</strong> · 6시간 쿨다운 적용 중
        </div>
      )}
      <div className="notification-progress">
        {TG_STEPS.map((step, i) => (
          <div key={step} className={`progress-step ${stepStates[i]}`} title={step} />
        ))}
      </div>
      <div className="notification-foot">
        <span className={`notification-status ${n.status}`}>
          {n.status === 'sent' ? '발송 완료' : n.status === 'failed' ? '발송 실패' : '대기 중'}
        </span>
        {n.error_type && (
          <span className="notification-error">{n.error_type}</span>
        )}
      </div>
    </div>
  )
}

/* ---------- 메인 대시보드 ---------- */

interface FernlyDashboardProps {
  state: StateResponse | null
  maskMode: boolean
  onToggleMask: () => void
  onCollect: () => void
  collecting: boolean
  collectStatus: string
  onTelegramTest: () => void
  onOpenDrawer: (message: Message) => void
  onCloseDrawer: () => void
  selectedMessage: Message | null
  draftingMessageId: string | null
  draftResult: DraftResponse | null
  loadingDraft: boolean
  onDraft: () => void
  onCopy: () => void
  onApprove: () => void
  onCancel: () => void
  onOpenRoadmap: () => void
  roadmapOpen: boolean
}

function FernlyDashboard({
  state,
  maskMode,
  onToggleMask,
  onCollect,
  collecting,
  collectStatus,
  onTelegramTest,
  onOpenDrawer,
  onCloseDrawer,
  selectedMessage,
  draftingMessageId,
  draftResult,
  loadingDraft,
  onDraft,
  onCopy,
  onApprove,
  onCancel,
  onOpenRoadmap,
  roadmapOpen,
}: FernlyDashboardProps) {
  const [showSpam, setShowSpam] = useState(false)
  const [copiedId, setCopiedId] = useState<number | null>(null)
  const countdownRef = useRef<number | null>(null)

  const accounts = state?.accounts ?? ([] as Account[])
  const messages = state?.messages ?? ([] as Message[])
  const summary = state?.summary ?? {
    category_counts: {},
    spam_count: 0, spam_rate: 0, high_risk_count: 0,
    check_needed_total: 0, reply_count: 0, work_count: 0, notify_count: 0,
  }
  const health = state?.account_health ?? ({} as Record<string, { last_status: string; last_success_at: string | null }>)
  const tgLogs = state?.telegram?.logs ?? ([] as { id: number; account: string; message_id: string; event_type: string; tier: number; status: string; preview_masked: string; error_type: string | null; sent_at: string | null }[])
  const tgConfigured = state?.telegram?.configured ?? false
  const tgEnabled = state?.telegram?.enabled ?? false
  const tgCounts = state?.telegram?.counts_by_account ?? ({} as Record<string, Record<string, number>>)

  // 스팸 제외 필터
  const visibleMessages = showSpam
    ? messages
    : messages.filter((m) => m.visibility !== 'none' && m.category !== '광고성·스팸')

  // 드롭다운용 최근 수집 시간
  const lastRun = state?.recent_runs?.[0]
  const lastRunSeconds = lastRun ? Math.round(lastRun.duration_ms / 1000) : null

  // 10분 카운트다운 (단순 UI 표시)
  useEffect(() => {
    let remaining = 600
    if (lastRun) {
      const elapsedSec = Math.floor((Date.now() - new Date(lastRun.finished_at).getTime()) / 1000)
      remaining = Math.max(0, 600 - elapsedSec)
    }
    const interval = setInterval(() => {
      remaining -= 1
      if (remaining <= 0) remaining = 600
    }, 1000)
    countdownRef.current = remaining
    return () => clearInterval(interval)
  }, [lastRun])

  const spamRate = summary.spam_rate ?? 0
  const checkTotal = summary.check_needed_total ?? 0
  const highRiskCount = summary.high_risk_count ?? 0
  const attachPending = messages.filter((m) => m.attachment_flag && m.visibility !== 'none').length

  // 칸반 분류
  const highriskCol = messages.filter((m) =>
    (m.high_risk_reasons.length > 0 || m.attachment_flag) &&
    m.visibility !== 'none' &&
    m.category !== '광고성·스팸'
  )
  const draftReadyCol = messages.filter((m) =>
    m.draft_eligible &&
    m.body_status === 'ready' &&
    m.visibility !== 'none' &&
    m.category !== '광고성·스팸'
  )
  const checkCol = messages.filter((m) =>
    (m.category === '확인 필요' || m.category === '작업 필요' || m.category === '답장 필요') &&
    !m.draft_eligible &&
    m.visibility !== 'none'
  )
  const doneCol = messages.filter((m) =>
    m.visibility === 'none' || m.category === '광고성·스팸'
  )

  const handleNotificationCopy = useCallback((n: TgNotification) => {
    const text = `[${n.account}] ${n.preview_masked || '(내용 없음)'}`
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(() => setCopiedId(n.id))
    }
  }, [])

  return (
    <div className="fernly-shell">
      {/* ===== 사이드바 ===== */}
      <aside className="fernly-sidebar">
        <div className="sidebar-logo">
          <div className="sidebar-logo-mark">
            <Mail size={18} />
          </div>
          <div>
            <div className="sidebar-logo-text">메일 관제 대시보드</div>
            <div className="sidebar-logo-sub">1호 · 가동 중</div>
          </div>
        </div>

        <nav className="sidebar-nav">
          <div className="nav-section-label">메뉴</div>

          <div className="nav-item active" role="button" tabIndex={0}>
            <LayoutDashboard size={15} />
            <span>대시보드</span>
            <span className="nav-badge">1호 메일 에이전트 · 가동 중</span>
          </div>

          <div className="nav-item" role="button" tabIndex={0}>
            <Bell size={15} />
            <span>확인 필요 큐</span>
            <span className={`nav-badge pulse ${checkTotal > 0 ? 'active' : ''}`}>
              {checkTotal}건
            </span>
          </div>

          <div className="nav-item" role="button" tabIndex={0}>
            <MessageSquare size={15} />
            <span>텔레그램 알림 규칙·로그</span>
            {tgConfigured && (
              <span className="nav-badge" style={{ background: '#e6f4ea', color: '#145131' }}>
                설정됨
              </span>
            )}
          </div>

          <div className="nav-item" role="button" tabIndex={0}>
            <FileText size={15} />
            <span>원본 .eml 시험</span>
          </div>
        </nav>

        {/* 2호 CTA (Sprint 카드 자리) */}
        <div className="sidebar-cta">
          <div
            className="cta-card"
            role="button"
            tabIndex={0}
            onClick={onOpenRoadmap}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') onOpenRoadmap() }}
            style={{ cursor: 'pointer' }}
          >
            <div className="cta-icon">
              <Send size={18} />
            </div>
            <div>
              <div className="cta-title">2호 · 카톡 매물 정리 에이전트</div>
              <div className="cta-sub">다음 확장 · 미구현</div>
            </div>
            <span className="cta-badge">다음 확장</span>
          </div>
          <p className="cta-roadmap">
            <ChevronRight size={12} />
            로컬 PC 카톡 화면 읽기 → 빠릿(briefing-app) 매물 구조화 → pparit.com 하위 고객용·내부용 분리 링크 실시간 갱신
          </p>
        </div>
      </aside>

      {/* ===== 메인 ===== */}
      <main className="fernly-main">
        {/* 상단 바 */}
        <div className="fernly-topbar">
          <div className="topbar-left">
            <div>
              <div className="topbar-title">운영 관제 대시보드</div>
              <div className="topbar-sub">로컬 전용 · 자동 발송 없음</div>
            </div>
          </div>
          <div className="topbar-right">
            <button
              className={`mask-toggle-btn ${maskMode ? 'active' : ''}`}
              onClick={onToggleMask}
              title="시연 마스킹 모드 토글"
            >
              {maskMode ? <EyeOff size={13} /> : <Eye size={13} />}
              시연 마스킹 모드
            </button>

            {tgConfigured && tgEnabled && (
              <button className="topbar-btn" onClick={onTelegramTest}>
                <Send size={13} />
                테스트 텔레그램 알림
              </button>
            )}

            <button
              className={`topbar-btn ${collecting ? 'primary' : ''}`}
              onClick={onCollect}
              disabled={collecting}
            >
              <RefreshCw size={13} style={collecting ? { animation: 'spin 1s linear infinite' } : {}} />
              지금 수집하기
            </button>

            {collecting && (
              <span style={{ fontSize: 12, color: '#5a8a6f', padding: '4px 8px', background: '#f0faf5', borderRadius: 4 }}>
                {collectStatus}
              </span>
            )}

            <span className="safety-badge">
              <ShieldCheck size={11} />
              로컬 전용 · 자동 발송 없음
            </span>
          </div>
        </div>

        {/* ===== KPI 미니 카드 4장 ===== */}
        <div className="kpi-mini-row">
          <div className="kpi-mini">
            <div className="kpi-mini-label">잡음 자동 차단율</div>
            <div style={{ display: 'flex', alignItems: 'baseline' }}>
              <span className="kpi-mini-value">{spamRate}</span>
              <span className="kpi-mini-unit">%</span>
            </div>
            <div className="kpi-mini-detail">
              <span style={{ fontSize: 11, color: '#5a8a6f' }}>
                광고·스팸 {summary.spam_count ?? 0}건 / 전체 {state?.counts.messages ?? 0}건
              </span>
              <div className="kpi-mini-bar">
                <div className="kpi-mini-bar-fill" style={{ width: `${Math.min(100, spamRate)}%` }} />
              </div>
            </div>
            <div className="kpi-mini-note">visibility=none 자동 숨김</div>
          </div>

          <div className="kpi-mini">
            <div className="kpi-mini-label">내 확인 필요</div>
            <div style={{ display: 'flex', alignItems: 'baseline' }}>
              <span className="kpi-mini-value">{checkTotal}</span>
              <span className="kpi-mini-unit">건</span>
            </div>
            <div className="kpi-mini-detail">
              <span>
                작업 {summary.work_count ?? 0} · 답장 {summary.reply_count ?? 0} · 확인 {summary.notify_count ?? 0}
              </span>
            </div>
            <div className="kpi-mini-note">
              고위험 {highRiskCount} · 첨부 보류 {attachPending}
            </div>
          </div>

          <div className="kpi-mini">
            <div className="kpi-mini-label">3개 계정 · 10분 스케줄러</div>
            <div style={{ display: 'flex', alignItems: 'baseline' }}>
              <span className="kpi-mini-value">
                {health && Object.values(health).filter((h) => h.last_status === 'ok').length}
              </span>
              <span className="kpi-mini-unit">정상</span>
            </div>
            <div className="kpi-mini-detail">
              <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginTop: 2 }}>
                {accounts.map((a) => {
                  const h = health[a.id]
                  const ok = h?.last_status === 'ok'
                  return (
                    <span key={a.id} className={`kanban-tag ${ok ? 'work' : h?.last_status === 'auth_stopped' ? 'attach' : 'ad'}`} style={{ padding: '1px 5px', fontSize: 10 }}>
                      {a.id} {ok ? '✓' : h?.last_status === 'auth_stopped' ? '!' : '?'}
                    </span>
                  )
                })}
              </div>
            </div>
            <div className="kpi-mini-note">
              실패 {lastRun?.failure_count ?? 0}건 · 마지막 {lastRunSeconds ? `${lastRunSeconds}초 전` : '아직 없음'}
            </div>
          </div>

          <div className="kpi-mini">
            <div className="kpi-mini-label">텔레그램 발송 현황</div>
            <div style={{ display: 'flex', alignItems: 'baseline' }}>
              <span className="kpi-mini-value">
                {tgLogs.filter((l) => l.status === 'sent').length}
              </span>
              <span className="kpi-mini-unit">건</span>
            </div>
            <div className="kpi-mini-detail">
              <span>
                즉시 {(tgCounts['biz']?.['sent'] ?? 0) + (tgCounts['worua19']?.['sent'] ?? 0) + (tgCounts['ollegim']?.['sent'] ?? 0)}건
              </span>
            </div>
            <div className="kpi-mini-note">
              {tgConfigured
                ? (tgEnabled ? '활성화 · 설정됨' : '비활성화')
                : '미설정 · auth-telegram 필요'}
            </div>
          </div>
        </div>

        {/* ===== Time Tracker ===== */}
        <div style={{ padding: '0 4px 14px' }}>
          <div className="time-tracker">
            <div className="time-tracker-label">
              <Clock size={14} />
              다음 수집까지
            </div>
            <div className="time-tracker-countdown">
              <div className="countdown-ring">
                <svg viewBox="0 0 36 36">
                  <circle cx="18" cy="18" r="15" />
                </svg>
                {Math.floor((countdownRef.current ?? 600) / 60)}:{((countdownRef.current ?? 600) % 60).toString().padStart(2, '0')}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                <span className="time-tracker-value">
                  {lastRunSeconds ? `${lastRunSeconds}초` : '-'} (최근)
                </span>
                <span className="time-tracker-sub">10분 간격 자동 수집 진행 중</span>
              </div>
            </div>
          </div>
        </div>

        {/* ===== Team Collaboration ===== */}
        <div style={{ padding: '0 4px 14px' }}>
          <div className="team-row">
            {accounts.map((a) => (
              <HealthCard key={a.id} account={a} health={health[a.id]} />
            ))}
          </div>
        </div>

        {/* ===== Kanban 보드 (Tasks → 4열) ===== */}
        <div style={{ padding: '0 4px 14px' }}>
          <div className="kanban-board">
            {/* 고위험·첨부 보류 */}
            <div className="kanban-col">
              <div className="kanban-col-header">
                <div className="kanban-col-title">
                  <AlertTriangle size={12} />
                  고위험·첨부 보류
                </div>
                <span className="kanban-col-count">{highriskCol.length}</span>
              </div>
              <div className="kanban-col-body">
                {highriskCol.length === 0 && (
                  <div style={{ padding: 12, textAlign: 'center', fontSize: 12, color: '#8aa89c' }}>
                    고위험 메일이 없어요.
                  </div>
                )}
                {highriskCol.map((m) => (
                  <KanbanCard key={`${m.account}-${m.message_id}`} message={m} maskMode={maskMode} onClick={() => onOpenDrawer(m)} />
                ))}
              </div>
            </div>

            {/* 초안 준비됨 */}
            <div className="kanban-col">
              <div className="kanban-col-header">
                <div className="kanban-col-title">
                  <FileText size={12} />
                  초안 준비됨
                </div>
                <span className="kanban-col-count">{draftReadyCol.length}</span>
              </div>
              <div className="kanban-col-body">
                {draftReadyCol.length === 0 && (
                  <div style={{ padding: 12, textAlign: 'center', fontSize: 12, color: '#8aa89c' }}>
                    초안 후보 본문 준비 메일이 없어요.
                  </div>
                )}
                {draftReadyCol.map((m) => (
                  <KanbanCard key={`${m.account}-${m.message_id}`} message={m} maskMode={maskMode} onClick={() => onOpenDrawer(m)} />
                ))}
              </div>
            </div>

            {/* 확인 필요 */}
            <div className="kanban-col">
              <div className="kanban-col-header">
                <div className="kanban-col-title">
                  <Bell size={12} />
                  확인 필요
                </div>
                <span className="kanban-col-count">{checkCol.length}</span>
              </div>
              <div className="kanban-col-body">
                {checkCol.length === 0 && (
                  <div style={{ padding: 12, textAlign: 'center', fontSize: 12, color: '#8aa89c' }}>
                    확인 필요 메일이 없어요.
                  </div>
                )}
                {checkCol.map((m) => (
                  <KanbanCard key={`${m.account}-${m.message_id}`} message={m} maskMode={maskMode} onClick={() => onOpenDrawer(m)} />
                ))}
              </div>
            </div>

            {/* 확인 완료 */}
            <div className="kanban-col">
              <div className="kanban-col-header">
                <div className="kanban-col-title">
                  <CheckCircle2 size={12} />
                  확인 완료
                </div>
                <span className="kanban-col-count">{doneCol.length}</span>
              </div>
              <div className="kanban-col-body">
                {doneCol.length === 0 && (
                  <div style={{ padding: 12, textAlign: 'center', fontSize: 12, color: '#8aa89c' }}>
                    처리 완료 메일이 없어요.
                  </div>
                )}
                {doneCol.slice(0, 5).map((m) => (
                  <KanbanCard key={`${m.account}-${m.message_id}`} message={m} maskMode={maskMode} onClick={() => onOpenDrawer(m)} />
                ))}
                {doneCol.length > 5 && (
                  <div style={{ padding: 8, textAlign: 'center', fontSize: 11, color: '#8aa89c' }}>
                    외 {doneCol.length - 5}건 더
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* ===== Live Notification Feed (Projects 자리) ===== */}
        <div style={{ padding: '0 4px 14px' }}>
          <div className="feed-section">
            <div className="panel-header" style={{ padding: '11px 14px', borderBottom: '1px solid #f0f5f2', background: '#fafcfa' }}>
              <div className="panel-title">
                <Bell size={14} />
                실시간 텔레그램 알림 피드
              </div>
              <span className="panel-count">{tgLogs.length}건</span>
            </div>
            <div className="feed-grid">
              <div className="feed-main">
                <div className="feed-list">
                  {tgLogs.length === 0 ? (
                    <div className="feed-empty-state">
                      <Bell size={28} />
                      <p>이제까지 발송된 텔레그램 알림이 없어요.</p>
                      <p className="muted">`지금 수집하기`를 실행하거나 `테스트 텔레그램 알림`을 눌러 첫 알림을 확인해요.</p>
                    </div>
                  ) : (
                    tgLogs.map((n) => (
                      <NotificationCardInner
                        key={n.id}
                        n={n}
                        maskMode={maskMode}
                        onCopyCliphandle={() => handleNotificationCopy(n)}
                      />
                    ))
                  )}
                </div>
              </div>
              <div className="sidebar-tip" style={{ background: '#fafcfa', color: '#3d5247', border: '1px solid #e8f0ec' }}>
                <div style={{ flex: 1 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: '#0c301d', marginBottom: 4 }}>알림 피로 방지 규칙</div>
                  <div style={{ fontSize: 11, lineHeight: 1.6, color: '#5a8a6f' }}>
                    <strong style={{ color: '#1d7347' }}>1등급 즉시</strong> · 답장 필요·작업 필요·고위험/첨부 보류<br />
                    <strong style={{ color: '#1c4f6e' }}>2등급 무음</strong> · 단순 확인 필요 (묶음 요약)<br />
                    <strong style={{ color: '#5a8a6f' }}>3등급 미발송</strong> · 광고성·스팸<br />
                    중복 발송 차단 · auth_stopped 6시간 쿨다운
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* 잠긴 뷰 */}
      <LockedView open={roadmapOpen} onClose={() => {}} />

      {/* 드로어 */}
      <Drawer
        message={selectedMessage}
        maskMode={maskMode}
        onClose={onCloseDrawer}
        onDraft={onDraft}
        onCopy={onCopy}
        onApprove={onApprove}
        onCancel={onCancel}
        draftResult={draftResult}
        loadingDraft={loadingDraft}
      />
    </div>
  )
}

export default FernlyDashboard
