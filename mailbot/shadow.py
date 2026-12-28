from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

TARGET_AUTO_PER_MESSAGE_MS = 180_000  # 메일 1통 자동 처리 목표: 3분
TARGET_HUMAN_MINUTES_PER_DAY = 40.0   # 사람 읽기·판단·답장 포함 목표: 하루 40분


def _utc_now(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def build_shadow_report(
    connection: sqlite3.Connection,
    days: int = 7,
    now: datetime | None = None,
) -> dict:
    current = _utc_now(now)
    cutoff = (current - timedelta(days=max(1, int(days)))).isoformat(timespec="seconds")

    run_rows = connection.execute(
        """
        SELECT started_at, finished_at, duration_ms, mode,
               processed_count, duplicate_count, failure_count, account_status
        FROM run_metrics
        WHERE started_at >= ?
        ORDER BY id ASC
        """,
        (cutoff,),
    ).fetchall()

    runs_by_mode: dict[str, int] = {}
    account_status_counts: dict[str, dict[str, int]] = {}
    total_run_ms = 0
    max_run_ms = 0
    processed_total = 0
    duplicates_total = 0
    failures_total = 0

    for row in run_rows:
        mode = str(row["mode"] or "normal")
        runs_by_mode[mode] = runs_by_mode.get(mode, 0) + 1
        duration = int(row["duration_ms"] or 0)
        total_run_ms += duration
        if duration > max_run_ms:
            max_run_ms = duration
        processed_total += int(row["processed_count"] or 0)
        duplicates_total += int(row["duplicate_count"] or 0)
        failures_total += int(row["failure_count"] or 0)
        try:
            statuses = json.loads(row["account_status"] or "{}")
        except json.JSONDecodeError:
            statuses = {}
        for account_id, status in statuses.items():
            bucket = account_status_counts.setdefault(str(account_id), {})
            bucket[str(status)] = bucket.get(str(status), 0) + 1

    msg_rows = connection.execute(
        """
        SELECT category, subtype, draft_eligible, high_risk_reasons, visibility
        FROM messages
        WHERE status = 'processed' AND processed_at >= ?
        """,
        (cutoff,),
    ).fetchall()

    categories: dict[str, int] = {}
    visible_count = 0
    draft_candidates = 0
    high_risk_blocked = 0
    for row in msg_rows:
        cat = str(row["category"])
        categories[cat] = categories.get(cat, 0) + 1
        if row["visibility"] != "none":
            visible_count += 1
        if int(row["draft_eligible"] or 0) == 1:
            draft_candidates += 1
        try:
            risks = json.loads(row["high_risk_reasons"] or "[]")
        except json.JSONDecodeError:
            risks = []
        if risks:
            high_risk_blocked += 1

    runs_total = len(run_rows)
    avg_run_ms = int(total_run_ms / runs_total) if runs_total else 0
    avg_per_message_ms = (
        int(total_run_ms / processed_total) if processed_total > 0 else 0
    )

    date_cutoff = (current - timedelta(days=max(1, int(days)))).date().isoformat()
    human_rows = connection.execute(
        """
        SELECT phase, log_date, SUM(minutes) AS total_minutes
        FROM human_time_logs
        WHERE log_date >= ?
        GROUP BY phase, log_date
        ORDER BY phase, log_date
        """,
        (date_cutoff,),
    ).fetchall()

    human_time: dict[str, dict] = {}
    for row in human_rows:
        phase = str(row["phase"])
        bucket = human_time.setdefault(phase, {"days_logged": 0, "total_minutes": 0.0})
        bucket["days_logged"] += 1
        bucket["total_minutes"] += float(row["total_minutes"] or 0.0)
    for bucket in human_time.values():
        days_logged = bucket["days_logged"]
        bucket["avg_minutes_per_day"] = round(
            bucket["total_minutes"] / days_logged, 1
        ) if days_logged else 0.0
        bucket["total_minutes"] = round(bucket["total_minutes"], 1)

    spam_count = categories.get("광고성·스팸", 0)
    spam_rate = round(spam_count / max(processed_total, 1) * 100, 1)

    return {
        "window_days": max(1, int(days)),
        "generated_at": current.isoformat(timespec="seconds"),
        "runs_total": runs_total,
        "runs_by_mode": runs_by_mode,
        "processed_in_runs": processed_total,
        "duplicates_in_runs": duplicates_total,
        "failures_in_runs": failures_total,
        "avg_run_ms": avg_run_ms,
        "max_run_ms": max_run_ms,
        "avg_per_message_ms": avg_per_message_ms,
        "target_auto_per_message_ms": TARGET_AUTO_PER_MESSAGE_MS,
        "within_auto_target": (
            avg_per_message_ms <= TARGET_AUTO_PER_MESSAGE_MS
            if processed_total > 0
            else None
        ),
        "account_status_counts": account_status_counts,
        "messages_in_window": len(msg_rows),
        "visible_messages": visible_count,
        "draft_candidates": draft_candidates,
        "high_risk_blocked": high_risk_blocked,
        "categories": categories,
        "spam_count": spam_count,
        "spam_rate": spam_rate,
        "human_time": human_time,
        "target_human_minutes_per_day": TARGET_HUMAN_MINUTES_PER_DAY,
    }


def format_shadow_report(report: dict) -> str:
    lines = [
        f"그림자 모드·실측 보고 (최근 {report['window_days']}일, 기준 시각 {report['generated_at']})",
        f"- 수집 실행: 총 {report['runs_total']}회 (모드별: {report['runs_by_mode'] or '없음'})",
        f"- 처리 결과: 새 처리 {report['processed_in_runs']}건, 중복 {report['duplicates_in_runs']}건, 실패 {report['failures_in_runs']}건",
        f"- 실행 속도: 평균 {report['avg_run_ms']}ms / 최대 {report['max_run_ms']}ms / 1통 평균 {report['avg_per_message_ms']}ms (목표 <= {report['target_auto_per_message_ms']}ms)",
        f"- 기간 내 저장 메일: {report['messages_in_window']}건 (업무 알림 {report['visible_messages']}건, 초안 후보 {report['draft_candidates']}건, 고위험 차단 {report['high_risk_blocked']}건)",
    ]
    if report["account_status_counts"]:
        lines.append("- 계정별 실행 상태:")
        for account_id, counts in sorted(report["account_status_counts"].items()):
            summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
            lines.append(f"  * {account_id}: {summary}")
    if report["categories"]:
        cat_summary = ", ".join(
            f"{k} {v}건" for k, v in sorted(report["categories"].items(), key=lambda x: -x[1])
        )
        lines.append(f"- 범주 분포: {cat_summary}")
    if report["human_time"]:
        lines.append(f"- 사람 처리 시간 기록 (목표 <= 하루 {report['target_human_minutes_per_day']}분):")
        for phase, info in sorted(report["human_time"].items()):
            lines.append(
                f"  * {phase}: {info['days_logged']}일 기록, 일평균 {info['avg_minutes_per_day']}분 (합계 {info['total_minutes']}분)"
            )
    else:
        lines.append(
            "- 사람 처리 시간 기록: 없음 (`python -B -m mailbot log-time --minutes <분> --phase baseline`으로 일일 기록)"
        )
    return "\n".join(lines)
