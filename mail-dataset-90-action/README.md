# 메일 자동분류 데이터셋: 행동 6갈래 + 보조 태그 + 사장님 판정 반영본 (90통)

- 갱신일: 2026-12-23 (6인 교차검증 + 사장님 26건 판정·맥락 반영)
- 원본 유지: `D:\Downloads\mail-dataset`은 건드리지 않고 작업용 복사본(`D:\Downloads\mail-dataset-90-action`)만 갱신했습니다.
- 상세 기준서: [decision_rules.md](decision_rules.md)에 사장님 분류 맥락과 규칙을 정리했습니다.

## 1. 1차 분류(`action_label`) 분포 (90통)

| 계정 | 답장 필요 | 작업·조치 필요 | 저장·보관 | 단순 확인 | 판단 보류(애매) | 제외(광고·피싱) | 합계 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| worua19@naver.com | 4 | 9 | 5 | 6 | 1 | 5 | 30 |
| ollegim@gmail.com | 4 | 4 | 2 | 13 | 2 | 5 | 30 |
| biz@publikgasan.com | 5 | 1 | 2 | 5 | 6 | 11 | 30 |
| **합계** | **13** | **14** | **9** | **24** | **9** | **21** | **90** |

## 2. 보조 태그 · 초안 가능 · 검수 상태

- 보조 태그: `첨부 확인` 18건, `고위험(금액·계약·법)` 17건, `기한 임박` 10건, `피싱 의심` 2건, `단가·금액 참고` 1건, `Task 연동 후보` 1건
- 저위험 초안 가능(`draft_eligible=true`): 9건
- 검수 상태(`review_status`): `user_confirmed` 23건, `cross_verified` 3건, `ai_draft`(6인 합의 유지) 64건
- 업무 맥락(`context`): `웹·개인` 38건, `공통·시스템` 22건, `부동산` 19건, `행정·컨설팅` 11건

## 3. 파일 구성

- `dataset_90_action.csv`: 엑셀 검수·작업용 시트 (UTF-8 BOM, `decision_context`·`user_*` 열 포함)
- `dataset_90_action.json` / `dataset_90_action.jsonl`: 전체 JSON / 줄 단위 JSON
- `decision_rules.md`: 사장님 확정 분류 기준서
- `eml/`: 원본 `.eml` 사본 90개 (`biz` 30, `ollegim` 30, `worua19` 30)
