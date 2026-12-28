# 1차판정본 이력 (2026-12-23)

- 목적: 10-core 작업에서 만든 첫 판정 산출물을 과거 자료로 보존해요.
- 원본: `data/mail-dataset-10-core-action/`에 다운로드 폴더 파일을 그대로 복사해 두었어요(이 폴더 밖, 사본은 미마스킹).
- 이 폴더의 파일:
  - `masked-10-core-2026-12-23/`: 마스킹 사본(CSV/JSON/JSONL + `.eml` + manifest). 첨부 제거, PII 마스킹.
  - `labels-core-10-applied.csv`: 6~15행 적용용 라벨 10건(코어 8, 초안 가능 2).
  - `crosscheck-10-core-2026-12-23.md`: 교차검증 기록(14:08 수정 반영 포함).
  - `labels-core-10.csv`: 이전 10코어 제안(교체 전).
- 상태: `sample/labels.csv` 6~15행은 아직 `need_sample`이라 20/20은 아직이에요. 이 폴더는 첫 판정 스냅샷이고, 이후 변경은 현재 작업 폴더에 새로 남기는 걸 전제로 해요.
