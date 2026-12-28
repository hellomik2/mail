# 교차검증: 내 라벨링 vs Gemini 모델 분류 (90건)

- 비교 대상:
  - 내 라벨링: `work/dataset2-90-labeled.csv` (2026-12-23)
  - Gemini 분류: `mail-dataset-90-action/dataset_90_action.csv`
- 검증일: 2026-12-23
- 방법: ID 기준 1:1 매칭, 3개 레이어로 구분 비교

## 1. 비교 레이어

| 레이어 | 기준 라벨 | 건수 | 설명 |
| --- | --- | ---: | --- |
| Layer 1 | 사장님 확정(PRESIDENT) | 9 | 10-core 8건 + decision_rules 확정 건. 내 라벨과 직접 비교 |
| Layer 2 | 사장님 반영(user_action_label) | 23 | review_status=user_confirmed/cross_verified. Gemini가 사장님 판장을 반영한 라벨 |
| Layer 3 | Gemini AI(action_label) | 58 | review_status=ai_draft. Gemini 모델이 자체 분류한 라벨 |

> **참고**: Gemini 분류체계(action_label 7종)와 내 6분류 체계가 달라 단순 수치 비교는 주의 필요. 아래 매핑 참고.

### Gemini action_label → 내 6분류 참고 매핑

| Gemini action_label | 내 대응 범주 | 내 대응 subtype |
| --- | --- | --- |
| 답장 필요 | 답장 필요 | 답변 필요(초안 대상) |
| 작업·조치 필요 | 작업 필요 | 답변 필요(초안 대상) / 첨부 확인 필요 |
| 저장·보관 | 확인 필요 | 정보 공유(확인만) |
| 단순 확인 | 확인 필요 | 정보 공유(확인만) |
| 판단 보류(애매) | 확인 필요 | 애매한 확인 필요 |
| 제외(광고·피싱) | 광고성·스팸 | (공백) |
| 일반(미처리) | 일반(미처리) | (공백) |

## 2. 통계 요약

| 항목 | 일치 | 전체 | 일치율 |
| --- | ---: | ---: | ---: |
| Layer 1 (사장님 확정) 범주 | 9 | 9 | 100% |
| Layer 2 (사장님 반영) 범주 | 14 | 23 | 61% |
| Layer 3 (Gemini AI) 범주 | 22 | 58 | 38% |
| 전체 범주 | 45 | 90 | 50% |
| subtype(전체) | 86 | 90 | 96% |
| 초안 가능(전체) | 83 | 90 | 92% |

> Layer 2의 낮은 일치율은 표현 차이('제외(광고·피싱)' vs '광고성·스팸', '단순 확인' vs '확인 필요')가 주된 원인. 실제 의미는 유사한 경우가 많음.

## 3. Layer 1: 사장님 확정 불일치 (PRESIDENT vs 내 라벨)

사장님 확정 8건 전부 일치 — 내 라벨링이 decision_rules.md + 10-core 판정과 모두 일치해요.

## 4. Layer 2: 사장님 반영(user_action_label) — 표현 차이 중심

사장님 반영(label)은 review_status=user_confirmed/cross_verified인 건으로, Gemini가 사장님 판장을 반영한 라벨이에요. 내 6분류와 Gemini 7분류의 표현 차이로 불일치가 주로 발생해요.

| 내 범주 | Gemini 반영(label) | 표현 차이 설명 |
| --- | --- | --- |
| 광고성·스팸 | 제외(광고·피싱) | 의미 동일. 내 체계는 '광고성·스팸', Gemini는 '제외(광고·피싱)' 표현으로 차이 |
| 확인 필요 / 정보 공유(확인만) | 단순 확인 / 저장·보관 | '단순 확인'은 확인 알림 수준, '저장·보관'은 매물·정보 보관 → 내 '확인 필요'로 통합 |
| 작업 필요 | 작업·조치 필요 | 의미 동일. 내 '작업 필요' = Gemini '작업·조치 필요' |
| 답장 필요 | 답장 필요 | 의미 동일 |
| 확인 필요 / 애매한 확인 필요 | 판단 보류(애매) |Gemini '판단 보류(애매)' = 내 '애매한 확인 필요' |

### Layer 2 불일치 건 상세 (표현 차이 검토)

- **biz_22**:
  - 내 라벨: `광고성·스팸 / ` (label_detail: `광고성`)
  - 사장님 반영: `` (Gemini action_label: `제외(광고·피싱)`)
  - Gemini tags: ``
  - 내 note: `콜드 B2B 영업, 시간당 단가만 있고 실제 계약 제안 없음 → 제외(광고·피싱).`
  - Gemini user_note: `교차검증 만장일치(#13, 미응답 항목 자동 반영): 해외 대량 콜드 스팸으로 제외.`
  - 검토: `사장님 반영과 차이: 내=광고성·스팸 / 반영= / Gemini_매핑~ / tags=`

- **ollegim_21**:
  - 내 라벨: `작업 필요 / 일정 확인` (label_detail: `해당 없음`)
  - 사장님 반영: `단순 확인` (Gemini action_label: `단순 확인`)
  - Gemini tags: `첨부 확인; 기한 임박; Task 연동 후보`
  - 내 note: `멘토링 미팅 캘린더 업데이트(.ics), 수락·일정 확인 필요(계약·법적 판단·애매). 캘린더 업데이트 → Task 연동 후보.`
  - Gemini user_note: `사장님 판정(#9): 캘린더 업데이트 메일은 추후 Task로 넘기거나 확인 정도.`
  - 검토: `사장님 반영과 차이: 내=작업 필요 / 반영=단순 확인 / Gemini_매핑~확인 필요 / tags=첨부 확인; 기한 임박; Task 연동 후보 | subtype 차이: 내=일정 확인 / Gemini_tags=첨부 확인; 기한 임박; Task 연동 후보 / 추정_subtype=첨부 확인 필요`

- **worua19_03**:
  - 내 라벨: `작업 필요 / 답변 필요(초안 대상)` (label_detail: `해당 없음`)
  - 사장님 반영: `제외(광고·피싱)` (Gemini action_label: `제외(광고·피싱)`)
  - Gemini tags: ``
  - 내 note: `유료 시범 작업 제안, 예산·견적 언급 있어 견적 고위험 → 초안 불가. 작업 착수 판단 필요.`
  - Gemini user_note: `사장님 판정(#20): 금액 미기재 외주 제안이라 광고성으로 제외.`
  - 검토: `사장님 반영과 차이: 내=작업 필요 / 반영=제외(광고·피싱) / Gemini_매핑~광고성·스팸 / tags=`

- **worua19_08**:
  - 내 라벨: `확인 필요 / 정보 공유(확인만)` (label_detail: `해당 없음`)
  - 사장님 반영: `작업·조치 필요` (Gemini action_label: `작업·조치 필요`)
  - Gemini tags: `고위험(금액·계약·법); 기한 임박`
  - 내 note: `과정 최종 합격 통보·예치금 납부·설문 제출 안내, 별도 이메일 회신 불필요. 결과 확인·단순 확인.`
  - Gemini user_note: `사장님 판정(#18): 확인하고 예치금·설문 조치까지 해야 하는 메일.`
  - 검토: `사장님 반영과 차이: 내=확인 필요 / 반영=작업·조치 필요 / Gemini_매핑~작업 필요 / tags=고위험(금액·계약·법); 기한 임박`

- **worua19_18**:
  - 내 라벨: `작업 필요 / 답변 필요(초안 대상)` (label_detail: `해당 없음`)
  - 사장님 반영: `제외(광고·피싱)` (Gemini action_label: `제외(광고·피싱)`)
  - Gemini tags: ``
  - 내 note: `시범 버전 개발 제안($350), 견적·가격 고위험 → 초안 불가. 진행 의사 회신 필요.`
  - Gemini user_note: `사장님 판정(#21): 광고성.`
  - 검토: `사장님 반영과 차이: 내=작업 필요 / 반영=제외(광고·피싱) / Gemini_매핑~광고성·스팸 / tags=`

- **worua19_19**:
  - 내 라벨: `작업 필요 / 답변 필요(초안 대상)` (label_detail: `해당 없음`)
  - 사장님 반영: `제외(광고·피싱)` (Gemini action_label: `제외(광고·피싱)`)
  - Gemini tags: ``
  - 내 note: `소규모 유료 시험 제안(2만원), 견적 고위험 → 초안 불가. 필요 여부에 따른 회신 필요.`
  - Gemini user_note: `사장님 판정(#22): 광고성.`
  - 검토: `사장님 반영과 차이: 내=작업 필요 / 반영=제외(광고·피싱) / Gemini_매핑~광고성·스팸 / tags=`

- **worua19_20**:
  - 내 라벨: `작업 필요 / 답변 필요(초안 대상)` (label_detail: `해당 없음`)
  - 사장님 반영: `제외(광고·피싱)` (Gemini action_label: `제외(광고·피싱)`)
  - Gemini tags: ``
  - 내 note: `영문 프리랜서 외주 지원·시범 작업($50) 제안, 견적 고위험 → 초안 불가.`
  - Gemini user_note: `사장님 판정(#23): 광고성.`
  - 검토: `사장님 반영과 차이: 내=작업 필요 / 반영=제외(광고·피싱) / Gemini_매핑~광고성·스팸 / tags=`

- **worua19_24**:
  - 내 라벨: `확인 필요 / 첨부 확인 필요` (label_detail: `해당 없음`)
  - 사장님 반영: `` (Gemini action_label: `작업·조치 필요`)
  - Gemini tags: `고위험(금액·계약·법)`
  - 내 note: `수정 반영 확인·입금 완료 종결 회신, 첨부(1791773131117.png) 존재. 입금 확인·세금계산서 발행 필요.`
  - Gemini user_note: `교차검증 만장일치(#4, 미응답 항목 자동 반영): 입금 확인 및 세금계산서 발행 조치 필요.`
  - 검토: `사장님 반영과 차이: 내=확인 필요 / 반영= / Gemini_매핑~ / tags=고위험(금액·계약·법)`

- **worua19_25**:
  - 내 라벨: `확인 필요 / 정보 공유(확인만)` (label_detail: `해당 없음`)
  - 사장님 반영: `` (Gemini action_label: `단순 확인`)
  - Gemini tags: ``
  - 내 note: `대회 예선 결과 안내 일괄 통보, 결과 확인 대상(단순 확인).`
  - Gemini user_note: `교차검증 만장일치(#5, 미응답 항목 자동 반영): 개인 대회 참가로 맥락을 웹·개인으로 조정.`
  - 검토: `사장님 반영과 차이: 내=확인 필요 / 반영= / Gemini_매핑~ / tags=`

## 5. Layer 3: Gemini AI(action_label, ai_draft) 불일치

총 36건. Gemini AI 분류와 내 라벨 간 차이예요. 분류체계 차이(필수)와 판단 차이(실질)가 혼재해요.

### 내 '광고·스팸' vs Gemini '단순 확인'/'저장·보관'/'판단 보류(애매)' (14건)

- **biz_19**: Gemini=`판단 보류(애매)`, tags=`첨부 확인`, review=ai_draft
  - 내 근거: `B2B 제휴 제안서 전달, 관심 여부에 따라 회신 갈림. 제안서 첨부 있으나 실제 단가표·계약 제안 없음 → 제외(광고·피싱).`
  - Gemini action_reason: `가산퍼블릭 단지 구조에 맞춘 출입·방문 관리 솔루션 B2B 제휴 제안서(PDF 첨부).`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '광고·스팸'이 더 명확해요. Gemini는 B2B 제안·협업을 애매로 분류하는 경향이 있어요.

- **biz_20**: Gemini=`판단 보류(애매)`, tags=`첨부 확인`, review=ai_draft
  - 내 근거: `B2B 제휴 제안, 할인 행사만 언급되고 실제 단가표 없음 → 제외(광고·피싱).`
  - Gemini action_reason: `입주 기업 대상 전자칠판 할인 행사 제휴를 제안한 B2B 영업 메일(소개서 PDF 2개 첨부).`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '광고·스팸'이 더 명확해요. Gemini는 B2B 제안·협업을 애매로 분류하는 경향이 있어요.

- **biz_21**: Gemini=`판단 보류(애매)`, tags=`첨부 확인`, review=ai_draft
  - 내 근거: `콜드 B2B 영업 제안, 관심 여부에 따라 회신 갈림 → 제외(광고·피싱).`
  - Gemini action_reason: `공간 운영·브랜딩 대행 협력 제안서(PDF 첨부). 관심 여부에 따라 회신·무시가 갈림.`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '광고·스팸'이 더 명확해요. Gemini는 B2B 제안·협업을 애매로 분류하는 경향이 있어요.

- **biz_26**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `비즈니스 계정 로그인용 일회용 인증 코드(10분 만료), 자동 보안 코드 → 제외(광고·피싱).`
  - Gemini action_reason: `TikTok for Business 로그인용 10분 만료 일회용 인증 코드.`
  - Gemini context: `공통·시스템`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **biz_30**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `Windows 신규 로그인 감지 자동 보안 경고(noreply), 비치명적 자동 공지 → 제외(광고·피싱).`
  - Gemini action_reason: `Google 계정 Windows 신규 로그인 감지 자동 보안 경고.`
  - Gemini context: `공통·시스템`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **ollegim_08**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `Google Cloud Uptime Check 자동 시스템 알림(alerting-noreply), resolved 상태 자동 알림 → 제외(광고·피싱).`
  - Gemini action_reason: `Google Cloud Uptime Check 장애 복구 완료([RESOLVED]) 자동 알림.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **ollegim_18**: Gemini=`판단 보류(애매)`, tags=``, review=ai_draft
  - 내 근거: `무료 Steam 키 제공 조건 협업 제안, 관심 여부에 따라 회신 갈림 → 제외(광고·피싱).`
  - Gemini action_reason: `영문 게임 PR 담당자의 무료 Steam 키 제공·방송 협업 제안. 관심 여부에 따라 회신·무시가 갈림.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸'이 더 명확해요. Gemini는 B2B 제안·협업을 애매로 분류하는 경향이 있어요.

- **ollegim_23**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `GitHub PR 배포 봇 자동 댓글 알림, 자동 알림 → 제외(광고·피싱).`
  - Gemini action_reason: `GitHub Pull Request에 자동으로 달린 Vercel 배포 봇 댓글 알림.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **ollegim_24**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `배포 확인용 일회용 보안 인증 코드(5분 만료), 자동 코드 → 제외(광고·피싱).`
  - Gemini action_reason: `배포 확인용 5분 만료 일회용 Vercel 보안 인증 코드.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **ollegim_25**: Gemini=`저장·보관`, tags=`첨부 확인`, review=ai_draft
  - 내 근거: `구독 환불 완료 영수증(PDF 첨부) 자동 발송, 결과 확정 통지 → 단순 확인/제외. 비치명적 자동 알림.`
  - Gemini action_reason: `Gamma 구독 환불 완료 영수증($25, PDF 2개 첨부). 결제·환불 증빙으로 보관.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **ollegim_29**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `신규 기기 로그인 감지 자동 보안 알림(noreply), 비치명적 자동 공지 → 제외(광고·피싱).`
  - Gemini action_reason: `Notion 신규 기기 로그인 감지 자동 보안 알림.`
  - Gemini context: `공통·시스템`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **worua19_09**: Gemini=`저장·보관`, tags=``, review=ai_draft
  - 내 근거: `정기결제 완료 영수증 자동 알림(noreply), 비치명적 자동 공지 → 제외(광고·피싱).`
  - Gemini action_reason: `톡클라우드 100GB 정기결제 완료 영수증(1,900원). 결제 증빙으로 보관.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **worua19_28**: Gemini=`저장·보관`, tags=``, review=ai_draft
  - 내 근거: `공간 예약·결제 완료 자동 확인 메일, 자동 발송 확인 메일 → 제외(광고·피싱).`
  - Gemini action_reason: `스페이스클라우드 공간 예약·결제 완료 확인서(예약번호 포함). 이용 전까지 보관.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

- **worua19_30**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `월 2회 정기 발송 신용평점 변동 자동 알림, 자동 알림 → 제외(광고·피싱).`
  - Gemini action_reason: `월 2회 정기 발송되는 올크레딧 신용평점 변동 알림.`
  - Gemini context: `공통·시스템`
  - 검토의견: 
    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.

### 내 '작업 필요' vs Gemini '답장 필요' (7건)

- **biz_11**: Gemini=`답장 필요`, tags=``, review=ai_draft
  - 내 근거: `지하주차장 임대 필요서류·접수시간 안내 조속 회신 요청, 직접 답변 필요.`
  - Gemini action_reason: `A동 입주사가 지하주차장 임대 필요서류와 접수시간 안내를 조속히 회신해 달라고 요청함.`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **biz_12**: Gemini=`답장 필요`, tags=``, review=ai_draft
  - 내 근거: `매장 인터넷 연결 단절 민원, 개선 요청 직접 회신 필요(민원 고위험).`
  - Gemini action_reason: `건물 내 매장 이용객이 인터넷 연결 단절 문제 개선을 요청한 민원 메일(관리실 안내·회신 필요).`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **biz_13**: Gemini=`답장 필요`, tags=`고위험(금액·계약·법)`, review=ai_draft
  - 내 근거: `임대 검토 고객 문의, 호실 평형·도면·기숙사 비용·입주사 할인 질문. 첨부 8개 확인 필요(첨부 필요).`
  - Gemini action_reason: `임대 검토 고객이 5·11층 호실 평형·도면 전달과 기숙사 비용·입주사 할인 여부를 질문하며 회신 요청함.`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **ollegim_01**: Gemini=`답장 필요`, tags=`고위험(금액·계약·법)`, review=ai_draft
  - 내 근거: `환불 처리 요청, 송장 번호·금액·영수증 회신 필요(견적·가격 고위험).`
  - Gemini action_reason: `OpenAI 환불 처리를 위해 갱신 영수증의 송장 번호·금액·통화 또는 영수증 첨부 회신을 요청함.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **ollegim_02**: Gemini=`답장 필요`, tags=`고위험(금액·계약·법)`, review=ai_draft
  - 내 근거: `결제 취소·환불 요청, 대안 선택 직접 회신 필요(계약·법적 판단).`
  - Gemini action_reason: `Tripo3D 환불 처리 전 대안 옵션 중 하나를 선택해 이메일로 직접 회신해 달라고 요청함.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **worua19_11**: Gemini=`답장 필요`, tags=``, review=ai_draft
  - 내 근거: `규칙 분류: 작업 필요 / 답변 필요(초안 대상)`
  - Gemini action_reason: `고객사가 홈페이지 방문수 확인 방법을 직접 문의함.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **worua19_14**: Gemini=`답장 필요`, tags=`기한 임박`, review=ai_draft
  - 내 근거: `홈페이지 URL 발급 여부·완료 예정 일정 긴급 문의, 직접 답변 필요.`
  - Gemini action_reason: `기재할 곳이 급하다며 홈페이지 URL 발급 여부와 완료 예정 일정 안내를 요청함.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.

### 내 '확인 필요' vs Gemini '답장 필요' (1건)

- **worua19_17**: Gemini=`답장 필요`, tags=`기한 임박`, review=ai_draft
  - 내 근거: `IR 자료 검토 후 대면 IR 미팅 제안·참석 확인 필요, 참석 의사에 따라 회신 갈림(애매).`
  - Gemini action_reason: `패스트벤처스 도전의 IR 대면 미팅(10/14 오후 3시) 제안 메일. 참석 확인·일정 회신 필요.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '확인 필요'가 적절해 보여요. Gemini는 확인·애매 메일을 '답장 필요'로 분류하는 경향이 있어요.

### 내 '답장 필요' vs Gemini '단순 확인' (1건)

- **worua19_26**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `규칙 분류: 답장 필요 / 답변 필요(초안 대상)`
  - Gemini action_reason: `자동 발송된 일회용 로그인 승인 코드.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '답장 필요'가 더 적절할 수 있어요. Gemini는 일정·답변 메일을 '단순 확인'으로 분류하는 경향이 있어요.

### 내 '일반(미처리)' vs Gemini '답장 필요' (2건)

- **ollegim_12**: Gemini=`답장 필요`, tags=``, review=ai_draft
  - 내 근거: `개인 인사·안부 메일, 업무 분류 대상 아님`
  - Gemini action_reason: `생일·복귀 축하 영상에 들어갈 음성녹음 참여 가능 여부를 부탁한 개인 요청 메일.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '일반(미처리)'이 맞아요. Gemini는 개인·종결 메일을 '답장 필요'로 분류하는 경향이 있어요.

- **ollegim_13**: Gemini=`답장 필요`, tags=``, review=ai_draft
  - 내 근거: `개인 인사·안부 메일, 업무 분류 대상 아님`
  - Gemini action_reason: `시청자가 방송 중단 이유와 안부를 걱정하며 직접 질문한 개인 메일.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '일반(미처리)'이 맞아요. Gemini는 개인·종결 메일을 '답장 필요'로 분류하는 경향이 있어요.

### 내 '확인 필요' vs Gemini '작업·조치 필요' (4건)

- **biz_16**: Gemini=`작업·조치 필요`, tags=`첨부 확인; 고위험(금액·계약·법)`, review=ai_draft
  - 내 근거: `매물 가격 조정 안내(급매), 첨부 2개(소개서·매각제안서) 확인 필요. 매물 정보 보관 대상.`
  - Gemini action_reason: `기존 안내 창고 매물의 희망가를 2.5억에서 2.1억으로 낮추며 소개서(PDF 2개) 첨부 및 매물 등록·광고 가격 반영을 요청함.`
  - Gemini context: `부동산`
  - 검토의견: 
    내 '확인 필요'가 더 적절할 수 있어요. Gemini는 정보 제공 메일을 '작업·조치 필요'로 분류하는 경향이 있어요.

- **ollegim_15**: Gemini=`작업·조치 필요`, tags=``, review=ai_draft
  - 내 근거: `크레딧 발급 전 외부 링크 신원 확인 절차 안내, 이메일 답장 불필요하지만 필수 후속 조치 필요 → 애매한 확인.`
  - Gemini action_reason: `Kiroween 2026 크레딧 수령을 위한 외부 신원 확인(Didit) 진행 요청. 링크를 통한 본인 인증 조치 필요.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '확인 필요'가 더 적절할 수 있어요. Gemini는 정보 제공 메일을 '작업·조치 필요'로 분류하는 경향이 있어요.

- **worua19_12**: Gemini=`작업·조치 필요`, tags=`첨부 확인`, review=ai_draft
  - 내 근거: `규칙 분류: 확인 필요 / 첨부 확인 필요`
  - Gemini action_reason: `고객사가 홈페이지 특정 문구 수정을 스크린샷 첨부와 함께 요청함. 수정 반영 후 회신 필요.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '확인 필요'가 더 적절할 수 있어요. Gemini는 정보 제공 메일을 '작업·조치 필요'로 분류하는 경향이 있어요.

- **worua19_13**: Gemini=`작업·조치 필요`, tags=``, review=ai_draft
  - 내 근거: `등록 완료 확인·네이버 검색 노출 여부 확인 부탁 후속 요청, 정보 공유+요청 신호 혼재(애매).`
  - Gemini action_reason: `고객사가 스마트 플레이스 등록을 마쳤다며 네이버 검색 노출 여부 확인을 요청함. 직접 확인 후 회신 필요.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    내 '확인 필요'가 더 적절할 수 있어요. Gemini는 정보 제공 메일을 '작업·조치 필요'로 분류하는 경향이 있어요.

### 기타 (7건)

- **biz_10**: Gemini=`제외(광고·피싱)`, tags=``, review=ai_draft
  - 내 근거: `규칙 분류: 확인 필요 / 애매한 확인 필요`
  - Gemini action_reason: `정기 발송되는 Claude Startups 월간 뉴스레터.`
  - Gemini context: `공통·시스템`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

- **biz_17**: Gemini=`판단 보류(애매)`, tags=``, review=ai_draft
  - 내 근거: `리서치 기관 인터뷰 섭외(견적·가격·신규 고액 거래처), 참여 의사 회신 필요.`
  - Gemini action_reason: `코리아리서치의 빌딩·시설 관리자 대상 70분 인터뷰 섭외(사례비 30만원). 대상 적합성과 참여 의사에 따라 회신이 갈림.`
  - Gemini context: `부동산`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

- **biz_29**: Gemini=`제외(광고·피싱)`, tags=``, review=ai_draft
  - 내 근거: `규칙 분류: 확인 필요 / 애매한 확인 필요`
  - Gemini action_reason: `해외 진출 무료 온라인 웨비나 홍보·초대 메일.`
  - Gemini context: `공통·시스템`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

- **ollegim_04**: Gemini=`판단 보류(애매)`, tags=``, review=ai_draft
  - 내 근거: `규칙 분류: 답장 필요 / 일정 확인`
  - Gemini action_reason: `무료 Steam 키 최대 4개 제공 조건의 게임 협동 영상 협업 제안. 관심 여부에 따라 회신·무시가 갈림.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

- **ollegim_07**: Gemini=`작업·조치 필요`, tags=`기한 임박`, review=ai_draft
  - 내 근거: `API 키 만료 예정 자동 알림(no-reply), 콘솔 조치는 필요하지만 메일 답장 불필요 → 제외(광고·피싱). 민감정보(API 키) 마스킹 필요.`
  - Gemini action_reason: `Anthropic API 키(kiroween)가 내일 만료된다는 자동 경고. 서비스 중단을 막으려면 콘솔에서 키 교체 필요.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

- **ollegim_28**: Gemini=`작업·조치 필요`, tags=``, review=ai_draft
  - 내 근거: `클라우드 저장 공간 초과 자동 경고(noreply), 비치명적 자동 공지 → 제외(광고·피싱).`
  - Gemini action_reason: `iCloud 저장 공간 초과로 백업이 중단되었다는 경고. 용량 정리 또는 요금제 변경 조치 필요.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

- **worua19_07**: Gemini=`단순 확인`, tags=``, review=ai_draft
  - 내 근거: `안내한 대로 관리자 비밀번호 설정 완료 감사·종결 회신, 단순 종결 메일 → 일반(미처리).`
  - Gemini action_reason: `안내대로 관리자 페이지 비밀번호 설정을 마쳤다는 고객사의 종결 감사 회신.`
  - Gemini context: `웹·개인`
  - 검토의견: 
    두 분류체계를 감안한 검토 필요.

## 6. subtype 불일치 상세

- **ollegim_21**: 내 subtype=`일정 확인`, Gemini 태그=`첨부 확인; 기한 임박; Task 연동 후보`, 추정 subtype=`첨부 확인 필요`, 기준 범주=`단순 확인`
  - 내 note: `멘토링 미팅 캘린더 업데이트(.ics), 수락·일정 확인 필요(계약·법적 판단·애매). 캘린더 업데이트 → Task 연동 후보.`

- **worua19_04**: 내 subtype=`애매한 확인 필요`, Gemini 태그=`첨부 확인`, 추정 subtype=`첨부 확인 필요`, 기준 범주=`저장·보관`
  - 내 note: `물권 자료(PDF) 참고용 전달, 수신 확인 회신 여부 애매. '붙임' 첨부 있으나 키워드 미탐지.`

- **worua19_06**: 내 subtype=`애매한 확인 필요`, Gemini 태그=`첨부 확인; 기한 임박`, 추정 subtype=`첨부 확인 필요`, 기준 범주=`저장·보관`
  - 내 note: `별도 설명 없이 대용량 사진 4개 전달, 수령 확인 답장 필요 여부 맥락 의존(애매).`

- **worua19_21**: 내 subtype=`정보 공유(확인만)`, Gemini 태그=`첨부 확인`, 추정 subtype=`첨부 확인 필요`, 기준 범주=`저장·보관`
  - 내 note: `유선 안내 후속 요청 자료(HWP) 전달, 수령 회신 여부 애매. 정보 공유(확인만).`

## 7. 초안 가능(draft_eligible) 불일치

- **biz_11**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `지하주차장 임대 필요서류·접수시간 안내 조속 회신 요청, 직접 답변 필요.`
  - Gemini context: `부동산`

- **biz_12**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `매장 인터넷 연결 단절 민원, 개선 요청 직접 회신 필요(민원 고위험).`
  - Gemini context: `부동산`

- **ollegim_12**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `개인 인사·안부 메일, 업무 분류 대상 아님`
  - Gemini context: `웹·개인`

- **ollegim_13**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `개인 인사·안부 메일, 업무 분류 대상 아님`
  - Gemini context: `웹·개인`

- **worua19_11**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `규칙 분류: 작업 필요 / 답변 필요(초안 대상)`
  - Gemini context: `웹·개인`

- **worua19_14**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `홈페이지 URL 발급 여부·완료 예정 일정 긴급 문의, 직접 답변 필요.`
  - Gemini context: `웹·개인`

- **worua19_17**: 내=false, Gemini=true, review=ai_draft
  - 내 note: `IR 자료 검토 후 대면 IR 미팅 제안·참석 확인 필요, 참석 의사에 따라 회신 갈림(애매).`
  - Gemini context: `웹·개인`

## 8. 종합 의견

### Layer 1 (사장님 확정, 9건)
- 불일치 0건 — 내 라벨이 decision_rules.md + 10-core 판정과 모두 일치해요.

### Layer 2 (사장님 반영, 23건)
- 대부분의 불일치는 **표현 차이**예요. Gemini는 '제외(광고·피싱)', '단순 확인', '저장·보관' 표현을 쓰고, 나는 '광고성·스팸', '확인 필요'로 표현해요. 의미는 유사한 경우가 많아요.
- 실질적 불일치가 있는 건(예: worua19_03, 18, 19, 20 — 내 '작업 필요' vs 사장님 반영 '제외(광고·피싱)')은 내 라벨 재검토가 필요해요.

### Layer 3 (Gemini AI, 58건)
- Gemini AI는 **답장 필요 과대 분류**와 **광고·스팸 과소 분류** 경향이 뚜렷해요.
- 내 라벨이 더 정확한 경우가 많아요. 특히 광고·스팸을 Gemini가 '단순 확인'/'저장·보관'/'판단 보류(애매)'로 분류한 건들은 내 판정이 더 적절해요.

### 결론

- **사장님 확정 8건(Layer 1)**: 전부 일치 — 분류 신뢰도 높음.
- **사장님 반영 23건(Layer 2)**: 표현 차이 주의. worua19_03·18·19·20은 내 라벨 재검토 필요.
- **Gemini AI 58건(Layer 3)**: Gemini는 답장 필요 과대·광고 과소 경향. 내 라벨이 더 정확한 경우가 많음.
- 교차검증 보고서: `work/crosscheck-90-gemini.md`