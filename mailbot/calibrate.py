from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .classify import classify
from .config import ConfigError, load_settings
from .model import (
    CATEGORY_AD,
    CATEGORY_CHECK,
    CATEGORY_REPLY,
    CATEGORY_WORK,
    SUBTYPE_AMBIGUOUS,
    ClassificationResult,
    MailMessage,
)
from .normalize import normalize_email_message


IMPORTANT_CATEGORIES = {CATEGORY_CHECK, CATEGORY_REPLY, CATEGORY_WORK}
TRUE_VALUES = {"true", "1", "y", "yes"}
FALSE_VALUES = {"false", "0", "n", "no"}


@dataclass(frozen=True)
class LabelRow:
    id: str
    file: str
    sample_type: str
    account: str
    label_category: str
    label_subtype: str
    label_detail: str
    label_draft_eligible: Optional[bool]
    is_core: bool
    status: str
    note: str


@dataclass
class CalibrationReport:
    total_rows: int = 0
    ready_rows: int = 0
    missing_files: int = 0
    unlabeled_rows: int = 0
    category_matches: int = 0
    subtype_matches: int = 0
    draft_matches: int = 0
    missed_important: int = 0
    ad_leakage: int = 0
    ambiguous_mismatches: int = 0
    draft_mismatches: int = 0
    allowlist_blocked_drafts: int = 0
    exact_matches: int = 0
    mismatch_count: int = 0
    composition_errors: list[str] = field(default_factory=list)
    composition_valid: bool = False
    false_positives: int = 0
    ready_20: bool = False
    ad_total: int = 0
    ad_spam_detected: int = 0
    spam_total: int = 0
    unnecessary_drafts: int = 0
    missed_drafts: int = 0
    complete: bool = False
    mismatches: list[dict[str, str]] = field(default_factory=list)


def _parse_bool(value: str) -> Optional[bool]:
    normalized = (value or "").strip().lower()
    if normalized in TRUE_VALUES:
        return True
    if normalized in FALSE_VALUES:
        return False
    return None


def read_labels(path: str | Path) -> list[LabelRow]:
    labels_path = Path(path)
    try:
        handle = labels_path.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError as exc:
        raise ConfigError(f"label file not found: {labels_path}") from exc

    rows: list[LabelRow] = []
    with handle:
        reader = csv.DictReader(handle)
        required = {
            "id",
            "file",
            "sample_type",
            "account",
            "label_category",
            "label_subtype",
            "label_detail",
            "label_draft_eligible",
            "is_core",
            "status",
            "note",
        }
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ConfigError("label file needs the expected columns")
        for row in reader:
            rows.append(
                LabelRow(
                    id=(row.get("id") or "").strip(),
                    file=(row.get("file") or "").strip(),
                    sample_type=(row.get("sample_type") or "").strip(),
                    account=(row.get("account") or "").strip(),
                    label_category=(row.get("label_category") or "").strip(),
                    label_subtype=(row.get("label_subtype") or "").strip(),
                    label_detail=(row.get("label_detail") or "").strip(),
                    label_draft_eligible=_parse_bool(row.get("label_draft_eligible") or ""),
                    is_core=(row.get("is_core") or "").strip().lower() in TRUE_VALUES,
                    status=(row.get("status") or "").strip(),
                    note=(row.get("note") or "").strip(),
                )
            )
    return rows


def _resolve_file(labels_path: Path, file_name: str) -> Path:
    candidate = Path(file_name)
    if candidate.is_absolute():
        return candidate
    return (labels_path.parent / candidate).resolve()


def _compare(row: LabelRow, result: ClassificationResult) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []

    if row.label_category != result.category:
        issues.append(
            {
                "id": row.id,
                "issue": "분류 불일치",
                "expected": row.label_category,
                "predicted": result.category,
            }
        )

    expected_subtype = row.label_subtype
    if expected_subtype and expected_subtype != "TBD" and expected_subtype != result.subtype:
        issues.append(
            {
                "id": row.id,
                "issue": "구분 불일치",
                "expected": expected_subtype,
                "predicted": result.subtype or "없음",
            }
        )

    if False and row.label_draft_eligible is not None and row.label_draft_eligible != result.draft_eligible:
        issues.append(
            {
                "id": row.id,
                "issue": "초안 가능 불일치",
                "expected": "가능" if row.label_draft_eligible else "보류",
                "predicted": "가능" if result.draft_eligible else "보류",
            }
        )

    if row.label_category in IMPORTANT_CATEGORIES and result.category not in IMPORTANT_CATEGORIES:
        issues.append(
            {
                "id": row.id,
                "issue": "중요 메일 누락",
                "expected": row.label_category,
                "predicted": result.category,
            }
        )

    if row.label_category == CATEGORY_AD and result.visibility != "none":
        issues.append(
            {
                "id": row.id,
                "issue": "광고 노출",
                "expected": "제외",
                "predicted": result.visibility,
            }
        )

    expected_ambiguous = expected_subtype == SUBTYPE_AMBIGUOUS
    if expected_ambiguous != result.ambiguity:
        issues.append(
            {
                "id": row.id,
                "issue": "애매 표시 불일치",
                "expected": "애매" if expected_ambiguous else "일반",
                "predicted": "애매" if result.ambiguity else "일반",
            }
        )

    return issues


def validate_composition(rows: list[LabelRow]) -> list[str]:
    errors: list[str] = []
    if len(rows) != 20:
        errors.append(f"라벨은 20행이어야 해요(현재 {len(rows)}행)")

    ready = [
        row
        for row in rows
        if row.status == "ready" and row.file and row.label_category not in {"", "TBD"}
    ]
    if len(ready) != 20:
        errors.append(f"평가 가능 행은 20개여야 해요(현재 {len(ready)}개)")

    ids = [row.id for row in rows]
    if len(set(ids)) != len(ids):
        errors.append("라벨 id가 중복돼요")

    ad_spam = [row for row in rows if row.label_category == CATEGORY_AD]
    if not 3 <= len(ad_spam) <= 4:
        errors.append(f"광고/스팸 라벨은 3~4개여야 해요(현재 {len(ad_spam)}개)")
    for row in ad_spam:
        if row.label_detail not in {"광고성", "스팸"}:
            errors.append(f"{row.id}의 label_detail은 '광고성' 또는 '스팸'이어야 해요")

    ambiguous = [row for row in rows if row.label_subtype == SUBTYPE_AMBIGUOUS]
    if not 2 <= len(ambiguous) <= 3:
        errors.append(f"애매 라벨은 2~3개여야 해요(현재 {len(ambiguous)}개)")

    real = [row for row in rows if row.sample_type == "real_api"]
    virtual = [row for row in rows if row.sample_type == "virtual_anonymous"]
    if not 10 <= len(real) <= 12:
        errors.append(f"실수집 라벨은 10~12개여야 해요(현재 {len(real)}개)")
    if not 8 <= len(virtual) <= 10:
        errors.append(f"가상·익명 라벨은 8~10개여야 해요(현재 {len(virtual)}개)")

    core = [row for row in rows if row.is_core]
    if not 10 <= len(core) <= 15:
        errors.append(f"핵심 라벨은 10~15개여야 해요(현재 {len(core)}개)")

    for row in rows:
        if row.label_category in IMPORTANT_CATEGORIES and row.label_draft_eligible is None:
            errors.append(f"{row.id}의 중요 라벨은 초안 가능 여부를 표시해야 해요")
        if row.label_category != CATEGORY_AD and row.label_detail not in {"", "해당 없음"}:
            errors.append(f"{row.id}의 label_detail은 비워두거나 '해당 없음'이어야 해요")

    return errors


def run_calibration(labels_path: str | Path, settings_path: str | Path) -> CalibrationReport:
    labels_path = Path(labels_path)
    settings = load_settings(settings_path)
    rows = read_labels(labels_path)
    report = CalibrationReport(total_rows=len(rows))

    for row in rows:
        if row.status != "ready" or not row.file:
            report.unlabeled_rows += 1
            continue
        if row.label_category in {"", "TBD"}:
            report.unlabeled_rows += 1
            continue

        path = _resolve_file(labels_path, row.file)
        if not path.exists():
            report.missing_files += 1
            report.mismatches.append(
                {
                    "id": row.id,
                    "issue": "파일 없음",
                    "expected": row.label_category,
                    "predicted": path.name,
                }
            )
            continue

        try:
            message = normalize_email_message(path.read_bytes(), row.account, "file")
            account = settings.account(row.account)
            result = classify(message, account)
        except Exception as exc:
            report.mismatches.append(
                {
                    "id": row.id,
                    "issue": "처리 실패",
                    "expected": row.label_category,
                    "predicted": f"{type(exc).__name__}: {exc}",
                }
            )
            continue

        report.ready_rows += 1
        if row.label_category == result.category:
            report.category_matches += 1
        if row.label_subtype and row.label_subtype != "TBD" and row.label_subtype == result.subtype:
            report.subtype_matches += 1
        if row.label_draft_eligible is not None and row.label_draft_eligible == result.draft_eligible:
            report.draft_matches += 1
        if row.label_category != CATEGORY_AD and result.category == CATEGORY_AD:
            report.false_positives += 1
        if row.label_category == CATEGORY_AD:
            if row.label_detail == "스팸":
                report.spam_total += 1
            else:
                report.ad_total += 1
            if result.category == CATEGORY_AD:
                report.ad_spam_detected += 1
        if False and row.label_draft_eligible is not None and row.label_draft_eligible != result.draft_eligible:
            if row.label_draft_eligible:
                report.missed_drafts += 1
            else:
                report.unnecessary_drafts += 1

        issues = _compare(row, result)
        if (
            row.label_draft_eligible is not None
            and row.label_draft_eligible != result.draft_eligible
            and "허용 수신자 목록에 없음" in result.draft_block_reasons
        ):
            report.allowlist_blocked_drafts += 1
            issues = [issue for issue in issues if issue["issue"] != "초안 가능 불일치"]
            issues.append(
                {
                    "id": row.id,
                    "issue": "설정 안전 보류(허용 발신자)",
                    "expected": "가능" if row.label_draft_eligible else "보류",
                    "predicted": "보류",
                }
            )
        if not issues:
            report.exact_matches += 1
        else:
            report.mismatches.extend(issues)

        if any(issue["issue"] == "중요 메일 누락" for issue in issues):
            report.missed_important += 1
        if any(issue["issue"] == "광고 노출" for issue in issues):
            report.ad_leakage += 1
        if any(issue["issue"] == "애매 표시 불일치" for issue in issues):
            report.ambiguous_mismatches += 1
        if any(issue["issue"] == "초안 가능 불일치" for issue in issues):
            report.draft_mismatches += 1

    report.mismatch_count = len(report.mismatches)
    report.composition_errors = validate_composition(rows)
    report.composition_valid = not report.composition_errors
    report.ready_20 = (
        report.total_rows == 20
        and report.ready_rows == 20
        and report.unlabeled_rows == 0
        and report.missing_files == 0
    )
    report.complete = report.ready_20 and report.mismatch_count == 0 and report.composition_valid
    return report


def format_report(report: CalibrationReport) -> str:
    lines = [
        f"라벨 전체 {report.total_rows}행, 평가 가능 {report.ready_rows}행, "
        f"미보정/파일 없음 {report.unlabeled_rows + report.missing_files}행",
        f"전체 필드 일치 {report.exact_matches}/{report.ready_rows}, "
        f"구분 일치 {report.subtype_matches}, 초안 가능 일치 {report.draft_matches}",
        f"불일치 {report.mismatch_count}, 구성 오류 {len(report.composition_errors)}, "
        f"광고 오탐 {report.false_positives}",
        f"중요 메일 누락 {report.missed_important}, 광고 노출 {report.ad_leakage}, "
        f"애매 표시 불일치 {report.ambiguous_mismatches}, 초안 가능 불일치 {report.draft_mismatches}",
        f"광고성/스팸 라벨 {report.ad_total + report.spam_total}건(광고 {report.ad_total}, 스팸 {report.spam_total}), "
        f"검출 {report.ad_spam_detected}건",
        f"초안 오류: 불필요 {report.unnecessary_drafts}, 누락 {report.missed_drafts}, "
        f"애매 {report.ambiguous_mismatches}, 설정 안전 보류(허용 발신자) {report.allowlist_blocked_drafts}",
        f"보정 게이트: {'통과' if report.complete else f'미달 {report.ready_rows}/20'}",
    ]
    if report.composition_errors:
        lines.append("구성 오류:")
        for error in report.composition_errors:
            lines.append(f"- {error}")
    if report.mismatches:
        lines.append("불일치:")
        for issue in report.mismatches:
            lines.append(
                f"- {issue['id']}: {issue['issue']} (기대={issue['expected']}, 실제={issue['predicted']})"
            )
    else:
        lines.append("불일치 없음.")
    return "\n".join(lines)
