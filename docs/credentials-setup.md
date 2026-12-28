# 실계정 자격증명 발급·등록 가이드(읽기 전용)

이 가이드는 `biz@publikgasan.com`, `worua19@naver.com`, `ollegim@gmail.com` 세 계정을 읽기 전용으로 수집하기 위한 자격증명 발급과 OS 키링 등록 절차를 설명해요. 자동 발송, 첨부 내용 분석, 일괄 처리는 없어요. 비밀은 코드·설정·저장소·로그에 넣지 않고 OS 키링(또는 비밀 관리 도구)에 둬요.

## 먼저 알아둘 것

- 이 프로젝트는 Gmail API 키를 쓰지 않아요. Gmail은 OAuth 2.0 읽기 전용 액세스 토큰(`gmail_access_token`)을 써요. 네이버는 IMAP 앱 비밀번호(`naver_app_password`)를 써요. 즉, 일반적인 "API 키" 발급은 없어요.
- 계정별로 키링 서비스와 키 이름이 달라요.

| 계정 | provider | 키링 서비스 | 키 이름 |
|---|---|---|---|
| biz | gmail | mailbot:biz | gmail_access_token |
| ollegim | gmail | mailbot:ollegim | gmail_access_token |
| worua19 | naver | mailbot:worua19 | naver_app_password |

- Gmail은 `python -B -m mailbot auth-gmail --account <biz|ollegim> --client-json <다운로드 JSON>`으로 읽기 전용(`gmail.readonly`) OAuth 액세스 토큰과 리프레시 토큰을 OS 키링에 함께 저장해요. 만료 시 `GmailGateway`가 자동으로 액세스 토큰을 갱신하며, 리프레시 토큰이 만료·철회되면 해당 계정만 `auth_stopped`로 중단하고 재인증을 안내해요.
- 현재 수집기는 읽지 않은 메일만 가져와요(Gmail `is:unread`, 네이버 `UNSEEN`). 계정당 실행 최대 25통이에요. 과거 메일을 라벨용으로 모으려면 메일함에서 직접 내보내는 편이 좋아요.
- DB에는 본문/초안을 저장하지 않고 메타데이터만 저장해요. 라벨용 `.eml`은 별도 내보내기가 필요해요.
- `config/settings.json`의 `allowed_senders`가 비어 있으면 초안은 모두 보류돼요(안전 실패). 수집/분류는 되고, 초안만 막혀요.

## 준비물

- Windows PC 권장(네이버 해외 IP/90일 정책 회피).
- 각 계정 2단계 인증 가능 상태.
- Python 3와 `keyring` 패키지. 이 작업 환경(세션의 Python)에는 `keyring`이 없어서 지금은 `doctor`가 모두 MISSING으로 나와요. 실제 사용 환경에서 `python -m pip install keyring`을 실행해 주세요.
- Gmail: Google Cloud 프로젝트와 OAuth 클라이언트(데스크톱 앱).
- 네이버: 앱 비밀번호.

## 1. Gmail OAuth 액세스 토큰

1. Google Cloud Console에서 프로젝트를 만들거나 선택해요.
2. APIs & Services → Library에서 Gmail API를 찾아 사용 설정해요.
3. OAuth consent screen을 구성해요. 사용자 유형(External/Internal), 앱 이름, 지원 이메일, 개발자 이메일을 넣고, 사용할 Gmail 주소를 테스트 사용자로 추가해요. External/Testing이면 리프레시 토큰이 7일 후 만료될 수 있어요. 장기 운영하려면 게시/검증 요건을 확인해야 해요.
4. Credentials → Create credentials → OAuth client ID → 애플리케이션 유형에서 Desktop app을 선택해요. client_id/secret을 확인하고, 클라이언트 JSON은 로컬에만 두고 저장소에 커밋하지 않아요.
5. 범위는 `https://www.googleapis.com/auth/gmail.readonly`만 요청해요. `gmail.send`나 더 넓은 범위는 쓰지 않아요. 코드는 읽기만 해요.
6. 토큰을 받아요.
   - 일회성 확인: Google OAuth 2.0 Playground에서 위 범위를 선택하고 계정 승인한 뒤 액세스 토큰을 받아요. Playground는 테스트용이니 끝난 뒤 해당 앱의 액세스를 철회하고, 토큰을 저장소에 남기지 않아요.
   - 반복 운영: 로컬 OAuth 흐름으로 리프레시 토큰을 받아 액세스 토큰을 교환하는 방식이 권장돼요. 다만 이 저장소에는 그 자동 교환 기능이 없어서, 먼저 구현하거나 토큰을 매번 새로 받아야 해요.
7. 토큰을 OS 키링에 안전하게 저장해요. 명령행에 토큰을 남기지 않도록 입력 프롬프트를 쓰는 예시를 보여요.

```bash
python - <<'PY'
import getpass
import keyring

token = getpass.getpass("Gmail access token: ")
keyring.set_password("mailbot:biz", "gmail_access_token", token)
PY
```

`biz`와 `ollegim`에 대해 각각 계정 ID만 바꿔 실행해요. 토큰은 화면에 표시되지 않고, 셸 히스토리에도 남지 않아요.

## 2. 네이버 앱 비밀번호

1. 네이버 메일에 로그인하고 환경설정에서 IMAP/SMTP 사용을 켜요(IMAP 사용). 서버 주소는 `imap.naver.com:993`(SSL)이고, 이 코드는 SMTP를 쓰지 않아요(발송 없음).
2. 2단계 인증을 설정한 뒤 앱 비밀번호를 발급/관리해요. 로그인에는 네이버 이메일 주소 전체를 쓰고, 비밀번호에는 앱 비밀번호를 써요. 메뉴 이름은 화면 버전에 따라 다를 수 있어요.
3. 앱 비밀번호를 키링에 저장해요.

```bash
python - <<'PY'
import getpass
import keyring

password = getpass.getpass("Naver app password: ")
keyring.set_password("mailbot:worua19", "naver_app_password", password)
PY
```

4. 앱 비밀번호는 주기적으로 교체/폐기해요. 메인 계정 비밀번호를 IMAP에 넣지 않아요.

## 3. 등록 확인과 첫 수집

```bash
python -m mailbot doctor --config config/settings.json
```

- 세 계정이 모두 `OK`면 종료 코드 0이고, `MISSING`/`KEYRING_UNINSTALLED`/`KEYRING_ERROR` 중 하나라도 있으면 1이에요. `doctor`는 키 존재와 키링 상태만 확인하고, 네트워크/범위/토큰 만료까지는 확인하지 않아요.
- 첫 읽기 전용 수집:

```bash
python -m mailbot run-once --config config/settings.json --db data/mailbot.db
python -m mailbot stats --config config/settings.json --db data/mailbot.db
```

- 출력의 계정 상태(`ok`, `no_new`, `auth_stopped`, `deferred`, `error`)를 확인해요. 자동 발송은 없어요.
- 현재는 계정 실패에도 `run-once`가 종료 코드 0을 반환할 수 있어요. 자동화에서 실패를 구분하려면 계정 상태를 확인하거나 코드를 고쳐야 해요.
- Gmail은 읽지 않은 메일, 네이버는 UNSEEN만 대상이에요. 새 메일이 없으면 `no_new`일 수 있어요.

## 4. 실수집 샘플(라벨용) 준비

- 수집기는 본문을 DB에 저장하지 않고 `.eml`도 내보내지 않아요. 라벨용 실제 메일은 메일함에서 직접 내보내요.
  - Gmail: 메시지 → 원본 보기/원래 형식 다운로드(`.eml`).
  - 네이버: 메시지 → 원본 보기/다운로드(`.eml`, 메뉴 이름은 다를 수 있어요).
- 개인정보를 가리고, 첨부는 내용을 제거해 파일명/확장자만 남겨요. 발신자/수신자/전화번호/계좌번호/서명 등 민감 정보를 정리해요. 업무 맥락과 분류 키워드는 남겨야 해요.
- 실데이터는 저장소에 커밋하지 말고, 로컬 보안 폴더에 두고 라벨 CSV에서 절대 경로로 참조하는 편이 안전해요. `sample/`에 넣으려면 저장소 정책을 먼저 확인해요.
- `sample/labels.csv`의 6~15행은 `real_api` 샘플과 라벨이 준비돼 있어요. 실제 파일과 라벨을 채운 뒤 아래처럼 확인해요.

```bash
python -m mailbot calibrate --labels <로컬 라벨 CSV> --config config/settings.json
```

- 실설정은 `allowed_senders`가 비어 있어 1·7·13번 같은 초안 가능 항목이 보류로 나올 수 있어요. 이는 수집/분류 오류가 아니라 안전 실패 상태예요.

## 5. 보안·운영 주의

- 비밀은 OS 키링/비밀 관리 도구에만 두세요. `.env`, `config/settings.json`, 코드, 저장소, 채팅/메일에 넣지 않아요. `.env`는 커밋 금지이고 현재 비어 있어요.
- `--allow-env-secrets`는 테스트용이에요. 운영에서는 쓰지 않아요.
- 새 토큰/앱 비밀번호가 유출되면 즉시 철회/폐기하고 새로 발급해요. Google은 계정의 서드파티 액세스/리프레시 토큰을 철회하고, 네이버는 앱 비밀번호를 삭제해요.
- 키링은 OS 사용자 단위예요. 클라우드 백업/공유 폴더에 그대로 복사하지 말고, 백업 정책을 따로 정해요.
- 로그/감사 파일을 공개 저장소에 올리지 마세요. 앱 로그에는 비밀 값이 없어야 하지만, 원본 오류 응답에는 서버 정보가 있을 수 있어요.
- Gmail 테스트 모드는 리프레시 토큰 7일 만료, 네이버는 90일 비정상 로그인/연동 이슈와 해외 IP 차단 가능성이 있어요. 장기 운영은 실제 연결 후 확인해야 해요.

## 6. 자주 막히는 지점

- `doctor`가 `MISSING`이면 자격증명 미등록, `KEYRING_UNINSTALLED`/`KEYRING_ERROR`이면 키링 패키지/백엔드 문제예요. `keyring` 미설치/백엔드 없음, 계정 ID/키 이름 불일치, Gmail 토큰 만료, 네이버 앱 비밀번호 오류/IMAP 미사용을 확인해요.
- Gmail 401/403: 토큰 만료/범위 누락, Gmail API 미사용 설정, OAuth 클라이언트 불일치. 새로 받아 다시 저장해요.
- 네이버 `AUTH` 실패: 앱 비밀번호 대신 메인 비밀번호를 쓴 경우, IMAP 꺼짐, 2단계 인증/계정 잠금 여부를 확인해요.
- 메일이 안 보임: 읽지 않은 메일만 대상인지, 계정당 25통 제한인지, 다른 계정인지 확인해요.
- `keyring` 설치 오류: 실행 환경에 맞게 `python -m pip install keyring`을 실행해요. Windows는 자격 증명 관리자를 사용해요.

## 7. 이 가이드가 하지 않는 것

- 자동 발송, 첨부 내용 분석, 일괄 처리는 하지 않아요.
- 이 저장소에는 `.eml` 내보내기 기능이 아직 없어요. 라벨용 `.eml`은 메일함에서 직접 내보내요.

## 8. Gmail OAuth 인증 및 자동 갱신·재인증 절차

- 최초 1회(또는 리프레시 토큰 7일 만료·철회 시) 아래 명령으로 `gmail.readonly` 범위만 요청해 키링에 저장해요.
  - `python -B -m mailbot auth-gmail --account biz --client-json <client_secret JSON 경로>`
  - `python -B -m mailbot auth-gmail --account ollegim` (OAuth 클라이언트는 `mailbot:google_oauth` 키링에 1회만 저장하면 재사용해요)
- 수집 실행 중 액세스 토큰이 만료되거나 HTTP 401이 발생하면 저장된 리프레시 토큰으로 자동 교환해 키링을 갱신해요.
- 테스트 모드 리프레시 토큰 7일 만료나 철회로 `invalid_grant`가 발생하면 해당 계정만 `auth_stopped`로 멈추고 재인증 안내를 기록해요. 이때 `auth-gmail`을 다시 실행하면 복구돼요.
- 네이버 앱 비밀번호는 90일 미사용 IMAP 해제·비밀번호 폐기 정책을 확인하고, 만료 시 새 앱 비밀번호를 발급해 `python -B work/register_credentials.py`로 갱신해요.