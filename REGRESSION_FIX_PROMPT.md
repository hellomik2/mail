# 통합 작업 프롬프트 — AccountSettings draft_subtypes 제거 + 3단계 알림 시스템

## 배경
- 마지막 커밋: `007d8ad feat: 운영 관제 대시보드 + 텔레그램 푸시 알림 구현`
- 이 커밋 이후 많은 테스트가 FAIL에서 ERROR로 바뀌며 대량 회귀 발생
- 표면적인 원인: `AccountSettings` 클래스가 `draft_subtypes` 필드를 더 이상 받지 않게 되었으나, 여러 테스트 파일의 헬퍼 함수들이 여전히 `draft_subtypes=()`을 AccountSettings 생성자에 전달하고 있음
- 추가 작업: 초안·자동발송 제거, 3단계 알림 시스템(즉시/7AM 리스트업/6AM 알림) 구현, `/mail/{account}/{message_id}` 메일 보기 엔드포인트 추가, 텔레그램 알림 링크 변경

## 현재 테스트 실패 현황
`python -B -m unittest discover -s tests` 실행 시 다수의 ERROR 발생. 예시:
```
TypeError: AccountSettings.__init__() got an unexpected keyword argument 'draft_subtypes'
```

## 회귀 원인
`mailbot/config.py`의 `AccountSettings` 클래스가 다음과 같이 변경됨:
```python
class AccountSettings:
    id: str
    address: str
    provider: str
    allowed_senders: tuple[str, ...]
    low_risk_types: tuple[str, ...]
```
→ `draft_subtypes` 필드가 제거됨.

그러나 여러 테스트 파일의 헬퍼 함수들이 여전히 `draft_subtypes=()`을 전달하고 있음.

## 수정이 필요한 파일들 (draft_subtypes 제거)

### tests/helpers.py
- `draft_subtypes=("답변 필요(초안 대상)",)` 제거

### tests/test_cli.py
- `"draft_subtypes": ["답변 필요(초안 대상)"]` 제거 (2곳)

### tests/test_collector.py
- `"draft_subtypes": ["답변 필요(초안 대상)"]` 제거 (2곳)

### tests/test_config.py
- `"draft_subtypes": []` 제거 (2곳)

### tests/test_gateway.py
- `draft_subtypes=()` 제거 (2곳: gmail_account, naver_account 헬퍼)

### tests/test_gateway_cache.py
- `draft_subtypes=()` 제거 (2곳: gmail_account, naver_account 헬퍼)

### tests/test_google_oauth.py
- `draft_subtypes=()` 제거 (2곳: 헬퍼 함수)
- `"draft_subtypes": ["답변 필요(초안 대상)"]` 제거 (2곳: settings dict)

### tests/test_shadow.py
- `"draft_subtypes": ["답변 필요(초안 대상)"]` 제거 (2곳)

### tests/test_storage_body.py
- `"draft_subtypes": ["답변 필요(초안 대상)"]` 제거 (2곳)

## 3단계 알림 시스템 구현 내용

### model.py
- `ALERT_IMMEDIATE = "immediate"`, `ALERT_LISTUP_7AM = "listup_7am"`, `ALERT_NOTIFY_6AM = "notify_6am"`, `ALERT_NONE = "none"` 상수 추가 (모듈 레벨)
- `ClassificationResult`에 `alert_schedule: str = ALERT_NONE` 필드 추가
- 호환성 유지 위해 `draft_eligible: bool = False`, `draft_block_reasons: tuple[str, ...] = ()`도 유지

### classify.py
- `_notice_result`에서 `draft_block_reasons`/`draft_eligible` 제거, `alert_schedule` 파라미터 추가
- `classify` 함수에서 `draft_eligible` 판정 제거, 3단계 알림 판정 추가:
  - `listing_notice` + 작업/요청 없음 → `ALERT_LISTUP_7AM`
  - `CATEGORY_AD` → `ALERT_NOTIFY_6AM`
  - 허용 발신자 + 요청·작업 신호, 또는 `CATEGORY_REPLY`/`CATEGORY_WORK` → `ALERT_IMMEDIATE`
  - `service_hits` + 요청 없음 → `ALERT_NOTIFY_6AM`
  - 그 외 → `ALERT_NONE`
- `ClassificationResult.ALERT_*` 참조를 모듈 레벨 상수로 변경

### scheduler.py
- `ALERT_LISTUP_7AM`, `ALERT_NOTIFY_6AM` 임포트 추가
- `send_scheduled_notifications` 함수 추가: 지정된 이벤트 유형의 대기 중인 알림을 한 번에 발송
- `send_7am_listup` 함수 추가: 오전 7시 리스트업 알림 발송
- `send_6am_notification` 함수 추가: 오전 6시 알림 발송

### telegram_notify.py
- `_build_message_text`: `dashboard_url` → `mail_view_url`로 변경, 링크 텍스트를 "메일 보기"로 변경
- `notify_run`: `dashboard_url` 대신 각 결과별 `mail_view_url`(`/mail/{account}/{message_id}`)를 구성해서 `_build_message_text`에 전달, `_replace_dashboard_link` 호출 제거
- `_replace_dashboard_link` 함수 제거
- `_build_auth_stopped_text`: 대시보드 링크 직접 구성하도록 변경
- `test_telegram_notify.py`에서 `_replace_dashboard_link` import 제거 및 관련 테스트 제거

### web/server.py
- `draft_from_body` 메서드 제거
- `/api/draft`, `/api/draft-from-body`, `/api/approve`, `/api/cancel` 엔드포인트 제거
- `--policy` 인자 제거, `App.__init__`의 `policy_path`를 선택사항으로 변경
- `state()` 메서드에서 `draft_reservations` 관련 코드 제거, `active` 변수 제거
- `/mail/{account}/{message_id}` 엔드포인트 추가 (`_send_mail_view` 메서드)
- `html.escape` 임포트 추가
- `quote` 임포트 추가 (URL 인코딩용)

### demo_send.py
- 실제 발송 로직(`_send_real`, `_send_error_text`, `_reply_message`, `_send_to_sink`, `_ensure_sink`, `_sink_ready`) 제거
- `run_demo_send`: 분류만 수행하고 `send_status` 대신 `alert_schedule` 기록
- `render_demo_html`: 발송 상태 대신 알림 일정 표시
- `ITEMS`에서 `send` 필드 제거

### settings.json
- 계정별 `draft_subtypes` 제거
- `limits.drafts_per_account_per_day`, `limits.drafts_total_per_day` 제거 (빈 객체로 대체)

### tests/test_telegram_notify.py
- `_replace_dashboard_link` import 제거
- `_replace_dashboard_link` 관련 테스트 제거 (`test_local_url_no_inline_button`, `test_localhost_url_no_inline_button`, `test_ipv6_localhost_no_inline_button`, `test_external_url_inline_button`, `test_empty_dashboard_url_returns_original_text`)
- `test_auth_stopped_text_local_url` 수정: `_replace_dashboard_link` 대신 `_build_auth_stopped_text` 직접 비교
- `_result` 헬퍼에 `alert_schedule` 파라미터 추가
- `test_work_tier1_reply`, `test_reply_tier1`, `test_high_risk_tier1`, `test_check_tier2_silent` → 새 알림 시스템에 맞게 수정
- `test_notify_run_sends_tier1_immediate` 수정: `alert_schedule="immediate"` 전달, `event_type` 확인 추가
- `test_send_telegram_none_response_returns_error` 수정: 부분 문자열 일치로 변경

### tests/test_config.py
- `test_non_positive_cap_is_rejected` 제거 (draft 관련 검증이 삭제되어 더 이상 필요 없음)

## 수정 후 확인
1. `cd /d/바탕화면/my-agent && python -B -m unittest discover -s tests` 실행
2. 모든 테스트가 PASS 또는 최소 ERROR 없이 통과하는지 확인
3. `draft_subtypes`가 더 이상 어떤 테스트 파일에도 출현하지 않는지 확인:
   ```bash
   grep -rn "draft_subtypes" tests/ 2>/dev/null
   ```

## 메일 보기 엔드포인트 (/mail/{account}/{message_id})
- URL: `http://127.0.0.1:8765/mail/{account}/{message_id}`
- message_id는 URL 인코딩됨 (특수문자 포함 가능)
- Handler의 `_handle_get`에서 `/mail/` 경로로 시작하는 요청을 처리
- `_send_mail_view` 메서드에서 메시지 조회, 본문 디코딩, HTML 생성
- HTML에 mailto 답장 링크 포함: `mailto:{sender}?subject=Re: {subject}`

## 텔레그램 알림 링크 변경
- 기존: `<a href='[DASHBOARD_LINK]'>대시보드에서 확인</a>`
- 변경 후: `<a href='{mail_view_url}'>메일 보기</a>`
- `mail_view_url` 형식: `/mail/{account}/{message_id}` (message_id는 URL 인코딩)
- `notify_run`에서 각 결과별로 `mail_view_url` 구성 후 `_build_message_text`에 전달

## 대시보드 mailto 링크
- 대시보드 메일 목록에서 각 메일에 mailto 링크 추가
- mailto 형식: `mailto:{sender}?subject=Re: {subject}`
- 프론트엔드(FernlyDashboard.tsx)의 KanbanCard 또는 메일 목록 컴포넌트에 mailto 링크 추가 필요
- 또는 메일 보기 페이지(`/mail/{account}/{message_id}`)에서 mailto 링크로 답장

## exe + daemon + 대시보드 실행 방식
- 아침 실행: PyInstaller 등으로 `mailbot daemon` 진입점을 exe로 묶어서 아침에 실행
- 수시 수집: daemon이 백그라운드에서 정한 주기(기본 600초)로 수집
- 대시보드: 별도 프로세스로 `python -B web/server.py`를 실행하면 http://127.0.0.1:8765 대시보드 열림
- 실전 운영: 수집용 프로세스와 대시보드용 프로세스를 같이 띄우는 배치/스크립트 하나로 묶어서 사용

## 참고
- 이 회귀 수정은 마지막 커밋 `007d8ad`에서 발생한 문제를 해결하는 것임
- AccountSettings 클래스 변경은 의도된 변경일 수 있으므로, `draft_subtypes` 제거가 코드베이스 전체와 호환되는지 확인 필요
- 수정 시 `draft_subtypes`를 사용하던 비즈니스 로직(예: draft_candidate 관련)이 영향을 받지 않는지 확인
- 초안·자동발송 제거 후 3단계 알림 시스템 구현이 함께 진행됨
- `/mail/{account}/{message_id}` 엔드포인트는 텔레그램 알림에서 메일을 바로 볼 수 있도록 추가됨
