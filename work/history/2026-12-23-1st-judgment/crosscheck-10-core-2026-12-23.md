# 10-core-action 교차검증 (2026-12-23)

- 대상: `D:/Downloads/mail-dataset-10-core-action`, `work/labels-2026-12-23.csv`, `sample/labels.csv`, `index.html`(현황판)
- 방법: 행 수/id 집합/해시 대조, CSV·JSON·JSONL 비교, 본문·헤더·파일명 민감 패턴 스캔, `.eml` 첨부 메타데이터만 확인(내용 미열람)
- 범위: 읽기 전용 검증. 데이터셋과 `sample/labels.csv`는 수정하지 않았어요.

## 1. 파일·사본 무결성

- CSV/JSON/JSONL 모두 10행, id 집합 동일, JSON과 JSONL 레코드 동일, `body_text` 비어 있는 행 0, `eml_size_bytes`와 실제 크기 일치.
- `.eml` 사본 10개는 원본과 sha256이 같아요. 즉 이 복사본은 마스킹본이 아니라 원본 그대로예요.
- 첨부 메타데이터: `biz_01` 2개(같은 파일명 2회), `biz_05` 9개, `biz_06` 1개(PDF), `worua19_02` 4개(zip/pdf/hwp 2), 나머지 0개.

## 2. 라벨 대조 (10-core-action vs 90통 라벨 시트)

| id | 새 action_label | 내 라벨(범주/하위 유형) | 초안 | 코어 | 판정 |
| --- | --- | --- | --- | --- | --- |
| biz_01 | 답장 필요 | 확인 필요 / 첨부 확인 필요 | false | true | 체계 차이(행동 vs 범주), 태그로 첨부·고위험 보존 |
| biz_02 | 답장 필요 | 답장 필요 / 답변 필요(초안 대상) | true | true | 일치 |
| biz_03 | 답장 필요 | 답장 필요 / 답변 필요(초안 대상) | false | true | 일치 |
| biz_05 | 저장·보관 | 확인 필요 / 정보 공유(확인만) | false | true | 체계 차이, 비초안·코어 유지 |
| biz_06 | 판단 보류(애매) | 확인 필요 / 애매한 확인 필요 | false | true | 일치 |
| biz_08 | 제외(광고·피싱) | 광고성·스팸 | false | false(새) / true(이전) | 코어 전환(비핵심) |
| biz_09 | 단순 확인 | 보통 / 정보 공유(확인만) | false | false(새) / true(이전) | 코어 전환(비핵심) |
| worua19_01 | 답장 필요 | 답장 필요 / 답변 필요(초안 대상) | true | true | 일치 |
| worua19_02 | 작업·조치 필요 | 작업 필요 / 첨부 확인 필요 | false | true(새) / false(이전) | 교체 투입 |
| worua19_05 | 판단 보류(애매) | 확인 필요 / 애매한 확인 필요 | false | true(새) / false(이전) | 교체 투입 |

- 새 코어는 8건이고, 이전 10코어(`work/labels-core-10.csv`)와 달라요. `worua19_03`→`worua19_02`, `worua19_04`→`worua19_05`, `biz_08`/`biz_09`는 비코어로 정리한 README 수정 의도와 맞아요.
- `biz_01`·`biz_05`는 새 체계에서는 행동(답장/보관)이 다르고, 내 시트에서는 범주/하위 유형이 달라요. 둘 다 초안 불가·코어라 20/20 핵심에는 영향이 없어요.

## 3. 20/20 구성

- 실수집 10 + 가상·익명 10 = 20이에요.
- 광고 4건(`biz_08` + 가상 5·16·20), 애매 3건(`biz_06`·`worua19_05` + 가상 17), 핵심 11건(새 실수집 8 + 가상 1·2·3)으로 기준(광고 3~4, 애매 2~3, 핵심 10~15)을 만족해요.
- 다만 `sample/labels.csv`의 6~15행은 아직 `TODO-06~15` / `need_sample`이라 실제 평가 가능은 10/20이에요. 6~15행을 교체해야 20/20이 돼요.
- README의 "가상 핵심 6건, 합산 14건"은 현재 `sample/labels.csv`의 가상 코어 3건(1·2·3)과 달라요. 실제 합산은 11건이에요.

## 4. 마스킹 범위

- 현재 마스킹 표시는 0건(`****` 없음)이고, `.eml`은 원본 그대로, CSV `body_text`도 원본이에요.
- 발견된 민감정보: 전화번호 6건(점 구분 형식 1건 포함), 사업자등록번호 1건(`476-88-02732`), 이메일 다수, 주소 다수, 서명 이름, 첨부/파일명의 매물 주소, 중복 파일명.
- 기존 스캔이 놓친 범위: 점 구분 전화번호(`010.4949.7609`), 이름·주소·사업자번호, 첨부/파일명, `.eml` 내부의 첨부 자체, 중복 파일명이에요.

| id | 전화번호 | 사업자번호 | 이메일 | 주소/이름 | 파일명·첨부 |
| --- | --- | --- | --- | --- | --- |
| biz_01 | 010-5528-5549 | - | spmclass0913@naver.com | 매물 주소·소유자 | 매물표.png(주소 포함, 중복) |
| biz_02 | - | - | kkkk7159@4dsolution.co.kr | - | - |
| biz_03 | 010-9191-9131 | - | master@atodiyz.com | - | - |
| biz_05 | 010-6218-9141 | - | iej@woohoeng.com | 사무실 주소 | 사진 9장 |
| biz_06 | 010-2371-3532 | - | dreamon380@gmail.com | - | PDF 1 |
| biz_08 | - | - | renext@renext.co.kr, master@runai.kr | 사무실 주소 | - |
| biz_09 | - | - | workspace-noreply@google.com | - | - |
| worua19_01 | - | 476-88-02732 | inhwa2023@naver.com | 주소·대표명 | - |
| worua19_02 | 010-8964-3871 | - | yejk28@daum.net | 주소·이름 | zip/pdf/hwp 4 |
| worua19_05 | 010.4949.7609 | - | yongchan.park@dalpha.kr | 주소·이름 | - |

## 5. 문서·상태 불일치

- README의 가상 핵심 6건/합산 14건과 실제 3건/11건이 달라요.
- 10-core의 `review_status`는 전부 `ai_draft`이고 `user_action_label`·`user_tags`·`user_note`는 비어 있어요. 사람 검토 기록이 아직 없어요.
- `sample/labels.csv` 6~15행은 여전히 `need_sample`이라 새 코어가 반영되지 않았어요.
- `index.html` 현황판은 2026-12-22 기준이라 오늘 작업(90통 라벨링, 10코어 교체)이 반영되지 않았어요.

## 6. 권고

1. 마스킹 범위를 위 표 기준으로 확정하고, `.eml`은 첨부 제거·암호화와 파일명 중립화, CSV는 본문·헤더 마스킹본을 따로 만들어 주세요.
2. `sample/labels.csv` 6~15행을 새 10코어로 교체하고, README의 가상 핵심/합산 숫자를 실제(3/11)로 고쳐 주세요.
3. `review_status`를 `reviewed`로 바꾸고 `user_*`에 검토 기록을 남겨 주세요.
4. 현황판·README의 날짜와 숫자를 현재 상태로 갱신해 주세요.

## 7. 2026-12-23 14:08 사용자 수정 반영

- `decision_rules.md`(사장님 확정 기준 26개 쟁점)와 `README.md`가 추가·갱신됐고, CSV/JSON/JSONL에 `decision_context`·`review_status`·`user_action_label`·`user_tags`·`user_note`가 붙어 30열이 됐어요.
- `biz_03`: `답장 필요` → `저장·보관` (`user_confirmed`, 판정 #1: 매물 출회·안내, 답장 불필요).
- `biz_09`: `단순 확인` → `제외(광고·피싱)` (`user_confirmed`, 판정 #2: 비치명적 공지, 기한 임박 제거).
- `worua19_02`: `작업·조치 필요` 유지 (`user_confirmed`, 판정 #3: 첨부 확인·답변·작업 착수).
- 행동 분포는 답장 3, 저장 2, 판단 보류 2, 제외 2, 작업 1, 단순 확인 0으로 README와 일치해요. `review_status`는 `ai_draft` 7, `user_confirmed` 3이고, 코어 8/2·초안 가능 2/8이에요.
- `.eml` 사본 10개는 원본과 sha256이 같아 그대로예요. 데이터셋은 아직 원본(비마스킹)으로 이메일 14, 전화번호 9, 사업자번호 1이 남아 있어요.
- 파생 파일을 갱신했어요. `work/masked-10-core-2026-12-23`은 30열로 다시 만들었고 PII 잔여 0, 마스킹 `.eml` 첨부 0이에요. `work/labels-core-10-applied.csv`는 8번(`biz_03`)과 12번(`biz_09`)을 새 판정에 맞췄어요.
- `sample/labels.csv`의 6~15행은 여전히 `TODO` / `need_sample`이라 20/20은 아직 아니에요.