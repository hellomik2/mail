# 메일 분류·자동 답변

메일 한 통을 넣으면 분류 결과, 답장 초안, 사람이 확인할 점, 작업 등록 여부를 한 화면에서 볼 수 있게 하는 과제예요. 자동 발송은 하지 않고, 사용자가 확인한 간단 초안만 원래 계정에서 보내요.

## 과제 이름

메일 분류·자동 답변이에요. 주제 페이지는 「메일 분류·자동 답변」, 진행 상황 페이지는 「메일 분류·자동 답변 현황판」이에요.

## 누가 쓰나요

- 김재겸이 써요. 행정사 사무소에서는 서류 작업·벤처기업 인증 등 컨설팅을, 부동산 사무소에서는 중개·매물을, 개인으로 웹사이트 제작·SEO·AEO·GEO 최적화·사이트 협업을 해요.
- 메일은 세 주소로 받아요: biz@publikgasan.com(Gmail, 부동산·사이트), worua19@naver.com(네이버, 그 외), ollegim@gmail.com(Gmail, 그 외 업무).
- 수시로 오는 메일을 확인하고, 중요한 메일을 세 갈래로 나눈 뒤 답장 초안을 만들어요. 필요한 일은 ollegim@gmail.com의 작업 목록에 등록하는 것이 목표예요(1차 PoC에서는 제외).

## 무엇을 하나요

- 메일을 읽기 전용으로 모아 정규화하고, 중요한 메일을 "확인 필요·답장 필요·작업 필요"로 나눠요.
- 답장이 필요하면 간단 초안을 만들고, 애매하면 "확인 필요"만 보여 줘요. 광고성·스팸은 걸러 내고 결과 화면에 담지 않아요.
- 사람은 초안을 확인한 뒤 원본 계정에서 보내고, 필요한 일만 작업 목록에 등록해요. 자동 발송·일괄 처리는 없고, 사람이 화면에서 확인한 한 통씩만 원래 계정으로 보내요.
- 로컬 확인 화면에서는 메일을 골라 분류 근거·보류 사유를 보고, 초안을 만들어 복사한 뒤 예약 승인/취소를 할 수 있어요(발송은 없어요).

## 폴더 구성

| 폴더 | 내용 |
| --- | --- |
| mailbot/ | 수집·정규화·분류·초안 생성 등 핵심 Python 코드 |
| web/ | 로컬 확인 화면과 수집·초안 API |
| config/ | 주소록, 분류 규칙, 초안 정책, 설정 |
| docs/ | 분류 기준, 자격증명 가이드, 핸드오프 문서 |
| tests/ | 테스트 코드 |
| sample/ | 샘플 메일과 라벨(스모크·가상·실샘플) |
| work/ | 작업용 데이터셋·스크립트·기록 |
| packaging/ | Windows 작업 스케줄러 등록 스크립트 |
| agents/ | 에이전트 역할·계획 문서 |
| game/ | 별도 슬롯 게임 화면(메일 과제와 별개) |
| topic.html, index.html | 주제 페이지와 진행 상황 현황판 |

## 실행 방법

준비물은 Windows PC, Python 3, keyring이에요. Gmail은 OAuth 클라이언트(데스크톱 앱), 네이버는 앱 비밀번호가 필요하고, 비밀은 코드·저장소·로그에 두지 않고 OS 키링(또는 비밀 관리 도구)에 둬요.

1. 자격증명을 등록하고 확인해요. 자세한 절차는 docs/credentials-setup.md에 있어요. Gmail은 `python -B -m mailbot auth-gmail --account <biz|ollegim> --client-json <JSON>`으로, 네이버는 `python -B work/register_credentials.py`로 키링에 넣고 `python -m mailbot doctor --config config/settings.json`으로 확인해요.
2. 첫 읽기 전용 수집: `python -m mailbot run-once --config config/settings.json --db data/mailbot.db`
3. 확인 화면: `python -B web/server.py` 후 http://127.0.0.1:8765 를 열어요.
4. 테스트: `python -m unittest discover -s tests -v`
5. 자동 수집: 10분 주기로 `powershell -NoProfile -ExecutionPolicy Bypass -File packaging\register_task.ps1 -Mode shadow`를 등록하거나 `python -m mailbot daemon --config config/settings.json --db data/mailbot.db`를 실행해요.

`config/settings.json`의 `allowed_senders`가 비어 있으면 초안은 모두 보류돼요(안전 실패). 실제 사용 전에 계정별 허용 발신자 목록을 채워야 해요.

## 아직인 것

- 실계정 라이브 수집과 운영 `allowed_senders` 등록: 아직(대표님 승인과 자격증명이 필요해요).
- Google Tasks 등록: 아직(1차 PoC에서 제외했어요).
- 자동 발송: 없어요. 사람이 화면에서 확인한 한 통씩만 원래 계정으로 보내요.