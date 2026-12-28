# 메일봇 복구 작업 handoff (2026-12-23)

> 다음 세션에서 이어서 작업하기 위한 인계 메모예요. 먼저 이 파일과 현재 코드/테스트를 확인하고, 승인이나 자격 입력이 필요한 항목은 임의로 진행하지 마세요.

## 0. 역할과 목표

- `mailbot`(메일 자동분류·초안 준비)의 1~4단계 복구와 문서 갱신까지 완료한 상태예요.
- 다음 목표는 실제 계정 읽기 전용 수집 확인, 확인 화면, Gmail 토큰 갱신 같은 다음 단계예요. 단, 아래 0번의 제약과 기존 범위의 제외 항목을 지켜요.
- 자동 발송 금지, 첨부 본문 디코딩/열람/저장 금지, `.env`·토큰·키링 비밀값을 코드/설정/로그에 남기지 않기.

## 1. 현재 상태 (2026-12-23, KST)

- 작업 폴더: `D:\바탕화면\my-agent` (Windows, Git bash, Python 3.11.3). git 저장소는 아니에요.
- 전체 단위 테스트: 99개 통과 (`python -B -m unittest discover -s tests` → `OK`).
- 보정: `sample/labels.csv` + `sample/smoke_settings.json` → 20/20, 불일치 0, 게이트 통과, 종료 0.
- 보정: `sample/labels.csv` + `config/settings.json` → 17/20, 분류/구분/애매 불일치 0, `설정 안전 보류(허용 발신자)` 3건(1·7·13번), 종료 2. 분류 오판이 아니라 `allowed_senders`가 비어 있어서예요.
- `doctor --config config/settings.json` → 3개 계정 모두 `KEYRING_UNINSTALLED`(이 환경에 `keyring` 미설치), 종료 1. 설치 후 미등록이면 `MISSING`이에요.
- `storage` 주제목 마스킹 일회성 확인: `문의 010-1234-5678` → `문의 010-****-****`.
- `sample/smoke_settings.json`에는 테스트 발신자 6개(`client/partner/family/ads@example.com`, `user@naver.com`, `user@4dsolution.co.kr`)가 들어 있어요. `config/settings.json`은 세 계정 모두 `allowed_senders`가 빈 배열이에요.

## 2. 완료된 변경

### 코드

- 1단계: `mailbot/cli.py`의 `--labels` 기본값을 `sample/labels.csv`로, 테스트/README의 `samples/`를 `sample/`로 통일. `test_calibrate.py`의 미완성 게이트는 임시 픽스처 사용으로 분리.
- 2단계: `mailbot/gateway.py`의 네이버 수집을 `login → select("INBOX", readonly=True) → uid("search", None, "UNSEEN") → uid("fetch", ..., "(BODY.PEEK[])")` 순서로 수정. 원문 `Message-ID`가 있으면 유지, 없으면 `<naver:{uid}>` 폴백. `secrets.py`는 `KeyringNotInstalled`/`KeyringBackendError`/`MissingCredential`을 구분. `doctor.py`는 `OK`/`MISSING`/`KEYRING_UNINSTALLED`/`KEYRING_ERROR`를 표시.
- 3단계: `normalize.py`가 `X-Masked-Original-Attachment-Count`를 메타데이터 자리표시자(`AttachmentInfo.count`)로 보존. `content.py`는 `(광고)`+홍보+수신거부 조합을 광고로 유지. `classify.py`는 `ambiguity`를 최종 `subtype`과 일치시키고, 첨부/매물 출회/사진·자료/비치명 공지 분기와 `quote_soft`·`사이트` 완화를 반영. `calibrate.py`는 항목별 일치 카운트와 허용 발신자 안전 보류를 분리 집계. `model.py`의 `AttachmentInfo.count`, `rules.py`의 새 패턴 필드와 `config/rules.json` 키를 추가.
- 4단계: `cli.py`는 `--db` 기본을 `settings.paths.db`로, 수신자 불일치 시 명확한 `ConfigError`, `--cancel` 시 `allowed=False`·본문 숨김, `--approve`+`--cancel` 거부, `QuotaLimits` 전달. `draft_candidate.py`의 잘못된 저위험 사유 제거, `draft_quota.py`의 자정 후 같은 예약 재사용, `draft.py`의 제목 마스킹/서명 추가·중복 import 제거, `privacy.py`의 사업자번호/유선/점 구분/긴 계좌·토큰 마스킹, `storage.py`의 주제목 마스킹, `scheduler.py`의 실제 `interval`/`db_path` 출력.

### 테스트

- 신규: 네이버 IMAP 호출 순서/select 실패, 키링 상태 구분/비밀 미노출, 마스킹 첨부 카운트, 매물 출회/사진 전달/비치명 공지/견적 문의/행동+첨부/애매 일치, 20/20 보정과 안전 보류 분리, CLI 취소/승인 충돌/계정 미지정/서명·제목 마스킹, 미등록 발신자 사유, 자정 후 예약 재사용, 사업번호/유선/토큰 마스킹.

### 문서

- `README.md`, `docs/classification_basis.md`, `docs/role-split-and-outputs.md`, `docs/draft-quota-spec.md`, `docs/credentials-setup.md`를 기존 양식 그대로 갱신.
- `IMPLEMENTATION_PLAN.md`는 계획서로 그대로 두고 상태를 새로 쓰지 않았어요.
- `work/`의 기존 라벨링 파일, `data/` 원본, `game/`는 수정하지 않았어요.

## 3. 설계 판단과 남은 이슈

- `biz_06`(10번): 첨부 메타데이터 1건과 작업 표현이 있지만 라벨이 애매라서, 애매+첨부이면서 별도 행동 요구가 없으면 `확인 필요/애매한 확인 필요`, `attachment_required=True`로 두는 판단이에요. 첨부 우선 정책이면 `classify.py`의 첨부 분기 순서를 바꿔야 해요.
- `biz_05`(9번): 첨부 8건이 있어도 사진·자료 단순 전달이라 `확인 필요/정보 공유(확인만)`, `attachment_required=False`로 판단했어요.
- `sample/smoke_settings.json`의 샘플 발신자 2개는 테스트 픽스처에서 20/20을 맞추기 위한 것이고, 실제 설정에는 넣지 않았어요.
- `doctor`가 `KEYRING_UNINSTALLED`인 것은 이 환경에 `keyring`이 없어서예요. 설치/자격증명 등록 후 `MISSING` 또는 `OK`로 바뀌어요.
- `config/settings.json`의 `allowed_senders`가 비어 있어 실제 설정 보정은 17/20과 안전 보류 3건이 정상이에요. 운영 발신자 목록은 대표님 승인 없이 채우지 않아요.

## 4. 다음 작업과 필요한 입력

권장 순서:
1. `keyring` 설치/자격증명 등록 후 실제 계정 읽기 전용 수집 확인. 자격증명과 실제 연결 승인이 필요해요. 현재 범위에서는 실행하지 않았어요.
2. 읽기 전용 확인 화면(분류·근거·보류 사유·초안, 수동 승인). 기존 복구 범위에서는 제외라 명시적 확장 승인이 필요해요.
3. 수집기와 초안 후보 연결. 현재는 CLI 요청 시 생성만 있고 수집은 초안을 만들지 않아요. 자동 생성은 기본 off로 두고 필요하면 플래그로 추가해요.
4. Gmail 리프레시 토큰 자동 갱신. Gmail 인증 방식(키링/비밀 관리자)과 만료 알림을 정한 뒤 진행해요. 기존 범위 제외예요.
5. 운영 `allowed_senders` 승인 목록 반영. 대표님 승인 후 검토/차이 보고만 하고 반영해요.
6. 그림자 모드/측정/패키징은 나중에.

필요 입력: 실제 연결 자격증명/승인, 운영 발신자 목록, UI·토큰 갱신 범위 승인, `biz_06` 첨부 우선 여부(현재는 애매 우선 유지), smoke 발신자 유지 여부.

## 5. 검증 명령과 기대 결과

```bash
cd /d/바탕화면/my-agent
python -B -m unittest discover -s tests -v
python -B -m mailbot calibrate
python -B -m mailbot calibrate --labels sample/labels.csv --config config/settings.json
python -B -m mailbot calibrate --labels sample/labels.csv --config sample/smoke_settings.json
python -B -m mailbot doctor --config config/settings.json
```

기대: 테스트 99개 `OK`; 기본/`config/settings.json`은 17/20·안전 보류 3·종료 2; smoke는 20/20·불일치 0·종료 0; doctor는 3개 `KEYRING_UNINSTALLED`·종료 1.

## 6. 제약과 주의

- 자동 발송 코드를 넣지 말고, SMTP/자동 전송 기능을 추가하지 않아요.
- 첨부 내용은 디코딩/열람/저장하지 않고 파일명·확장자·개수 메타데이터만 사용해요.
- `.env`, 자격증명, 토큰을 읽거나 코드/설정/로그에 남기지 않아요.
- `config/settings.json`의 `allowed_senders`에 실제 발신자를 임의로 추가하지 않아요. 규칙 하드코딩 대신 `config/rules.json`과 일반화 가능한 기준을 사용해요.
- 각 단계마다 실제 명령으로 통과 여부를 확인하고, 실행하지 않은 항목을 통과로 보고하지 않아요.
- 새 작업은 `work/`의 기존 라벨링 파일, `data/` 원본, `game/`를 건드리지 말고, 필요하면 새 문서/파일로 남겨요.