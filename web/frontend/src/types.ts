/* ---------- 공유 타입 ---------- */

export interface Account {
  id: string
  address: string
  provider: string
  allowed_count: number
}

export interface Message {
  account: string
  message_id: string
  sender: string
  subject: string
  received_at: string
  category: string
  subtype: string
  reason: string
  confidence: number
  high_risk_reasons: string[]
  draft_eligible: boolean
  draft_block_reasons: string[]
  attachment_flag: string
  visibility: string
  body_status: string
  status: string
  reservation?: { id: number; status: string; usage_date: string } | null
}

export interface TelegramLog {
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

export interface AccountHealth {
  last_status: string
  last_success_at: string | null
}

export interface RecentRun {
  started_at: string
  finished_at: string
  duration_ms: number
  processed_count: number
  duplicate_count: number
  failure_count: number
  account_status: Record<string, string>
}

export interface StateResponse {
  db: string
  accounts: Account[]
  counts: { messages: number; active_reservations: number }
  messages: Message[]
  summary: {
    category_counts: Record<string, number>
    spam_count: number
    spam_rate: number
    high_risk_count: number
    check_needed_total: number
    reply_count: number
    work_count: number
    notify_count: number
  }
  shadow: Record<string, unknown>
  recent_runs: RecentRun[]
  account_health: Record<string, AccountHealth>
  telegram: {
    configured: boolean
    enabled: boolean
    dashboard_url: string
    logs: TelegramLog[]
    counts_by_account: Record<string, Record<string, number>>
  }
}

export interface DraftResponse {
  account: string
  usage_date: string
  result: Record<string, unknown>
  allowed: boolean
  reasons: string[]
  draft: {
    status: string
    text: string
    evidence: string[]
    checks: Array<{ name: string; passed: boolean; reason?: string }>
    reservation_id: string | null
    template_name: string | null
  } | null
}
