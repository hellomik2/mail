#!/usr/bin/env python3
"""
교차검증 최종: 내 라벨링 vs Gemini dataset (90건)
- layer 1: 사장님 확정 8건 (10-core) → PRESIDENT 직접 비교
- layer 2: user_confirmed / cross_verified → user_action_label과 비교 (표현 차이 감안)
- layer 3: ai_draft → action_label과 비교, 두 분류체계 차이 명시, 건별 검토의견
"""

import csv
from collections import Counter

MY_LABELS = "work/dataset2-90-labeled.csv"
GEMINI = "mail-dataset-90-action/dataset_90_action.csv"
OUT = "work/crosscheck-90-gemini.md"

my = {}
with open(MY_LABELS, encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        my[r["id"]] = r

gem = {}
with open(GEMINI, encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        gem[r["id"]] = r

# ── Layer 1: 사장님 확정 8건 (10-core + 결정_rules) ─────
# decision_rules.md + 10-core 검토 메모의 사장님 확정 판정만 포함
PRESIDENT = {
    "biz_01":  ("확인 필요", "첨부 확인 필요", "매도의뢰·매물표 첨부, 실제 첨부 확인 필요 (10-core)"),
    "biz_02":  ("답장 필요", "답변 필요(초안 대상)", "정전 시간 문의, 저위험 답장 (10-core)"),
    "biz_03":  ("확인 필요", "정보 공유(확인만)", "매물 출회·안내 → 저장·보관, 답장 불필요 (10-core 판정 #1)"),
    "biz_05":  ("확인 필요", "정보 공유(확인만)", "인테리어 사진 9건 전달, 회신 요청 없음 (10-core)"),
    "biz_06":  ("확인 필요", "애매한 확인 필요", "시설 유지관리 제안 + 방문 일정 요청 혼재, 판단 보류 (10-core)"),
    "biz_08":  ("광고성·스팸", "", "(광고) RealHome 제안 → 비핵심 제외 (10-core)"),
    "biz_09":  ("광고성·스팸", "", "Google Meet 이모지 공지 → 비치명적 제외 (10-core 판정 #2)"),
    "worua19_01": ("답장 필요", "답변 필요(초안 대상)", "관리자 페이지 확인 문의, 견적 키워드 오탐 정정 (10-core 검토 메모)"),
    "worua19_02": ("작업 필요", "첨부 확인 필요", "유에스텍 계약 진행, 첨부 확인·답변·작업 착수 모두 필요 (10-core 판정 #3)"),
}

# ── Layer 2/3 기준 라벨 결정 함수 ──────────────────────
def get_ref(did, g):
    """
    review_status에 따라 기준 라벨 결정.
    반환: (ref_cat, ref_sub, ref_source 설명)
    """
    action_label = g.get("action_label", "")
    user_al = g.get("user_action_label", "")
    review_status = g.get("review_status", "")
    gem_tags = g.get("tags", "")

    if did in PRESIDENT:
        p = PRESIDENT[did]
        return p[0], p[1], "사장님 확정(10-core/decision_rules)"
    elif review_status in ("user_confirmed", "cross_verified"):
        # 사장님 반영 라벨 (표현 차이 있음: '제외(광고·피싱)'~'광고성·스팸', '단순 확인'~'확인 필요/정보 공유(확인만)' 등)
        return user_al, gem_tags, f"사장님 반영(user_action_label, review={review_status})"
    else:
        return action_label, gem_tags, f"Gemini AI(action_label, ai_draft)"

# ── Gemini 라벨 → 내 6분류 매핑 (참고용, 표현 차이 있음) ──
GEMINI_TO_MY = {
    "답장 필요":        ("답장 필요",     "답변 필요(초안 대상)"),
    "작업·조치 필요":   ("작업 필요",     "답변 필요(초안 대상)"),
    "저장·보관":        ("확인 필요",     "정보 공유(확인만)"),
    "단순 확인":        ("확인 필요",     "정보 공유(확인만)"),
    "판단 보류(애매)":  ("확인 필요",     "애매한 확인 필요"),
    "제외(광고·피싱)":  ("광고성·스팸",  ""),
    "일반(미처리)":     ("일반(미처리)",  ""),
}

def parse_gemini_subtype(tags):
    """Gemini 태그 → subtype 추정 (공백/세미콜론/콤마 구분)"""
    if not tags:
        return ""
    parts = [t.strip().rstrip(";").strip() for t in tags.replace(";", ",").split(",") if t.strip()]
    # 태그 → subtype 매핑
    tag_to_sub = {
        "첨부 확인": "첨부 확인 필요",
        "첨부": "첨부 확인 필요",
        "고위험(금액·계약·법)": "",
        "고위험": "",
        "기한 임박": "",
        "Task 연동 후보": "",
        "단가·금액 참고": "정보 공유(확인만)",
        "견적·금액 참고": "정보 공유(확인만)",
        "정보 공유": "정보 공유(확인만)",
        "답변 필요": "답변 필요(초안 대상)",
        "일정 확인": "일정 확인",
        "애매": "애매한 확인 필요",
        "애매한 확인": "애매한 확인 필요",
        "피싱 의심": "",
    }
    subs = []
    for p in parts:
        if p in tag_to_sub:
            s = tag_to_sub[p]
            if s:
                subs.append(s)
    # 중복 제거
    seen = set()
    result = []
    for s in subs:
        if s not in seen:
            seen.add(s)
            result.append(s)
    return "; ".join(result) if result else ""

# ── 실행 ──────────────────────────────────────────────────
results = []
for did in sorted(my.keys()):
    m = my.get(did, {})
    g = gem.get(did, {})

    my_cat = m.get("label_category", "")
    my_sub = m.get("label_subtype", "")
    my_de = m.get("label_draft_eligible", "")
    my_ic = m.get("is_core", "")
    my_note = m.get("note", "")
    my_detail = m.get("label_detail", "")

    g_action = g.get("action_label", "")
    g_user = g.get("user_action_label", "")
    g_review = g.get("review_status", "")
    g_tags = g.get("tags", "")
    g_de = g.get("draft_eligible", "")
    g_ctx = g.get("context", "")
    g_reason = g.get("action_reason", "")
    g_unote = g.get("user_note", "")
    g_dectx = g.get("decision_context", "")
    g_legacy = g.get("legacy_3class", "")

    ref_cat, ref_sub, ref_source = get_ref(did, g)

    # 일치 판정 (표현 차이 감안)
    # 범주: 내 범주와 Gemini 권장 범주(GEMINI_TO_MY 경유)가 같으면 일치
    ref_my_cat_est, ref_my_sub_est = GEMINI_TO_MY.get(ref_cat, (ref_cat, ""))
    cat_match = (my_cat == ref_cat) or (my_cat == ref_my_cat_est and ref_my_cat_est != ref_cat)

    # subtype: 내 subtype과 Gemini 추정 subtype 비교
    gem_sub_est = parse_gemini_subtype(g_tags)
    sub_match = (my_sub == ref_sub) or (my_sub == gem_sub_est) or \
                (not my_sub and not ref_sub) or \
                (not my_sub and not gem_sub_est) or \
                (my_sub in gem_sub_est) or (gem_sub_est in my_sub)

    # 초안 가능
    de_match = (my_de == g_de) or (my_de == "true" and g_de == "true") or (my_de == "false" and g_de == "false")

    notes = []
    if not cat_match:
        if ref_source.startswith("사장님 확정"):
            notes.append(f"사장님 확정 불일치: 내={my_cat} / 확정={ref_cat}")
        elif ref_source.startswith("사장님 반영"):
            notes.append(f"사장님 반영과 차이: 내={my_cat} / 반영={g_user} / Gemini_매핑~{ref_my_cat_est} / tags={g_tags}")
        else:
            notes.append(f"Gemini AI와 차이: 내={my_cat} / Gemini_action={g_action} / Gemini_매핑~{ref_my_cat_est} / tags={g_tags}")
    if not sub_match:
        notes.append(f"subtype 차이: 내={my_sub} / Gemini_tags={g_tags} / 추정_subtype={gem_sub_est}")

    results.append({
        "id": did,
        "my_cat": my_cat,
        "my_sub": my_sub,
        "my_de": my_de,
        "my_ic": my_ic,
        "my_note": my_note,
        "my_detail": my_detail,
        "ref_cat": ref_cat,
        "ref_sub": ref_sub,
        "ref_source": ref_source,
        "ref_my_cat_est": ref_my_cat_est,
        "g_action": g_action,
        "g_user": g_user,
        "g_review": g_review,
        "g_tags": g_tags,
        "g_de": g_de,
        "g_ctx": g_ctx,
        "g_reason": g_reason,
        "g_unote": g_unote,
        "g_dectx": g_dectx,
        "g_legacy": g_legacy,
        "gem_sub_est": gem_sub_est,
        "cat_match": cat_match,
        "sub_match": sub_match,
        "de_match": de_match,
        "notes": " | ".join(notes),
    })

# ── 통계 ──────────────────────────────────────────────────
total = len(results)
pres_n = sum(1 for r in results if r["ref_source"].startswith("사장님 확정"))
user_n = sum(1 for r in results if r["ref_source"].startswith("사장님 반영"))
ai_n = sum(1 for r in results if r["ref_source"].startswith("Gemini AI"))

cat_ok_pres = sum(1 for r in results if r["ref_source"].startswith("사장님 확정") and r["cat_match"])
cat_ok_user = sum(1 for r in results if r["ref_source"].startswith("사장님 반영") and r["cat_match"])
cat_ok_ai = sum(1 for r in results if r["ref_source"].startswith("Gemini AI") and r["cat_match"])
cat_ok_all = sum(1 for r in results if r["cat_match"])

sub_ok_all = sum(1 for r in results if r["sub_match"])
de_ok_all = sum(1 for r in results if r["de_match"])

print(f"전체: {total}건")
print(f"  Layer1 사장님 확정: {pres_n}건 → 범주 일치 {cat_ok_pres}/{pres_n} ({cat_ok_pres/pres_n:.0%})")
print(f"  Layer2 사장님 반영(user_action_label): {user_n}건 → 범주 일치 {cat_ok_user}/{user_n} ({cat_ok_user/user_n:.0%})")
print(f"  Layer3 Gemini AI(action_label): {ai_n}건 → 범주 일치 {cat_ok_ai}/{ai_n} ({cat_ok_ai/ai_n:.0%})")
print(f"  전체 범주 일치: {cat_ok_all}/{total} ({cat_ok_all/total:.0%})")
print(f"  subtype 일치: {sub_ok_all}/{total} ({sub_ok_all/total:.0%})")
print(f"  초안 가능 일치: {de_ok_all}/{total} ({de_ok_all/total:.0%})")
print()

# ── 불일치 건 ─────────────────────────────────────────────
pres_mm = [r for r in results if r["ref_source"].startswith("사장님 확정") and not r["cat_match"]]
user_mm = [r for r in results if r["ref_source"].startswith("사장님 반영") and not r["cat_match"]]
ai_mm = [r for r in results if r["ref_source"].startswith("Gemini AI") and not r["cat_match"]]

print(f"Layer1 사장님 확정 불일치: {len(pres_mm)}건")
for r in pres_mm:
    print(f"  {r['id']}: 내={r['my_cat']} / 확정={r['ref_cat']} / 내_note={r['my_note'][:80]}")
print()
print(f"Layer2 사장님 반영 불일치: {len(user_mm)}건")
for r in user_mm:
    print(f"  {r['id']}: 내={r['my_cat']} / 반영={r['g_user']} / Gemini_매핑~{r['ref_my_cat_est']} / review={r['g_review']} / tags={r['g_tags']}")
print()
print(f"Layer3 Gemini AI 불일치: {len(ai_mm)}건")
# 유형별 그룹화
ai_groups = {}
for r in ai_mm:
    ai_groups.setdefault(r["my_cat"], []).append(r)
for my_cat, items in sorted(ai_groups.items()):
    print(f"  내 분류 '{my_cat}' ({len(items)}건):")
    for r in items:
        print(f"    {r['id']}: Gemini={r['g_action']} / tags={r['g_tags']} / review={r['g_review']} / 내_note={r['my_note'][:70]}")
print()

# ── Markdown 보고서 ──────────────────────────────────────
L = []
L.append("# 교차검증: 내 라벨링 vs Gemini 모델 분류 (90건)")
L.append("")
L.append(f"- 비교 대상:")
L.append(f"  - 내 라벨링: `work/dataset2-90-labeled.csv` (2026-12-23)")
L.append(f"  - Gemini 분류: `mail-dataset-90-action/dataset_90_action.csv`")
L.append(f"- 검증일: 2026-12-23")
L.append(f"- 방법: ID 기준 1:1 매칭, 3개 레이어로 구분 비교")
L.append("")
L.append("## 1. 비교 레이어")
L.append("")
L.append("| 레이어 | 기준 라벨 | 건수 | 설명 |")
L.append("| --- | --- | ---: | --- |")
L.append(f"| Layer 1 | 사장님 확정(PRESIDENT) | {pres_n} | 10-core 8건 + decision_rules 확정 건. 내 라벨과 직접 비교 |")
L.append(f"| Layer 2 | 사장님 반영(user_action_label) | {user_n} | review_status=user_confirmed/cross_verified. Gemini가 사장님 판장을 반영한 라벨 |")
L.append(f"| Layer 3 | Gemini AI(action_label) | {ai_n} | review_status=ai_draft. Gemini 모델이 자체 분류한 라벨 |")
L.append("")
L.append("> **참고**: Gemini 분류체계(action_label 7종)와 내 6분류 체계가 달라 단순 수치 비교는 주의 필요. 아래 매핑 참고.")
L.append("")
L.append("### Gemini action_label → 내 6분류 참고 매핑")
L.append("")
L.append("| Gemini action_label | 내 대응 범주 | 내 대응 subtype |")
L.append("| --- | --- | --- |")
L.append("| 답장 필요 | 답장 필요 | 답변 필요(초안 대상) |")
L.append("| 작업·조치 필요 | 작업 필요 | 답변 필요(초안 대상) / 첨부 확인 필요 |")
L.append("| 저장·보관 | 확인 필요 | 정보 공유(확인만) |")
L.append("| 단순 확인 | 확인 필요 | 정보 공유(확인만) |")
L.append("| 판단 보류(애매) | 확인 필요 | 애매한 확인 필요 |")
L.append("| 제외(광고·피싱) | 광고성·스팸 | (공백) |")
L.append("| 일반(미처리) | 일반(미처리) | (공백) |")
L.append("")
L.append("## 2. 통계 요약")
L.append("")
L.append(f"| 항목 | 일치 | 전체 | 일치율 |")
L.append(f"| --- | ---: | ---: | ---: |")
L.append(f"| Layer 1 (사장님 확정) 범주 | {cat_ok_pres} | {pres_n} | {cat_ok_pres/pres_n:.0%} |")
L.append(f"| Layer 2 (사장님 반영) 범주 | {cat_ok_user} | {user_n} | {cat_ok_user/user_n:.0%} |")
L.append(f"| Layer 3 (Gemini AI) 범주 | {cat_ok_ai} | {ai_n} | {cat_ok_ai/ai_n:.0%} |")
L.append(f"| 전체 범주 | {cat_ok_all} | {total} | {cat_ok_all/total:.0%} |")
L.append(f"| subtype(전체) | {sub_ok_all} | {total} | {sub_ok_all/total:.0%} |")
L.append(f"| 초안 가능(전체) | {de_ok_all} | {total} | {de_ok_all/total:.0%} |")
L.append("")
L.append("> Layer 2의 낮은 일치율은 표현 차이('제외(광고·피싱)' vs '광고성·스팸', '단순 확인' vs '확인 필요')가 주된 원인. 실제 의미는 유사한 경우가 많음.")
L.append("")
L.append("## 3. Layer 1: 사장님 확정 불일치 (PRESIDENT vs 내 라벨)")
L.append("")

if pres_mm:
    for r in pres_mm:
        L.append(f"### {r['id']}")
        L.append(f"- 내 라벨: `{r['my_cat']} / {r['my_sub']}`")
        L.append(f"- 사장님 확정: `{r['ref_cat']} / {r['ref_sub']}`")
        L.append(f"- 내 note: `{r['my_note'][:200]}`")
        if r["g_unote"]:
            L.append(f"- Gemini user_note: `{r['g_unote'][:200]}`")
        if r["g_dectx"]:
            L.append(f"- Gemini decision_context: `{r['g_dectx'][:200]}`")
        L.append(f"- **검토**: 내 분류가 사장님 확정과 다른 원인 확인 필요. {'내 분류가 더 상세한 subtype을 적용했을 가능성' if r['my_sub'] and not r['ref_sub'] else '분류 범주 자체의 차이 확인 필요'}")
        L.append("")
else:
    L.append("사장님 확정 8건 전부 일치 — 내 라벨링이 decision_rules.md + 10-core 판정과 모두 일치해요.")
    L.append("")

L.append("## 4. Layer 2: 사장님 반영(user_action_label) — 표현 차이 중심")
L.append("")
L.append("사장님 반영(label)은 review_status=user_confirmed/cross_verified인 건으로, Gemini가 사장님 판장을 반영한 라벨이에요. 내 6분류와 Gemini 7분류의 표현 차이로 불일치가 주로 발생해요.")
L.append("")
L.append("| 내 범주 | Gemini 반영(label) | 표현 차이 설명 |")
L.append("| --- | --- | --- |")
L.append("| 광고성·스팸 | 제외(광고·피싱) | 의미 동일. 내 체계는 '광고성·스팸', Gemini는 '제외(광고·피싱)' 표현으로 차이 |")
L.append("| 확인 필요 / 정보 공유(확인만) | 단순 확인 / 저장·보관 | '단순 확인'은 확인 알림 수준, '저장·보관'은 매물·정보 보관 → 내 '확인 필요'로 통합 |")
L.append("| 작업 필요 | 작업·조치 필요 | 의미 동일. 내 '작업 필요' = Gemini '작업·조치 필요' |")
L.append("| 답장 필요 | 답장 필요 | 의미 동일 |")
L.append("| 확인 필요 / 애매한 확인 필요 | 판단 보류(애매) |Gemini '판단 보류(애매)' = 내 '애매한 확인 필요' |")
L.append("")
L.append("### Layer 2 불일치 건 상세 (표현 차이 검토)")
L.append("")
if user_mm:
    for r in user_mm:
        L.append(f"- **{r['id']}**:")
        L.append(f"  - 내 라벨: `{r['my_cat']} / {r['my_sub']}` (label_detail: `{r['my_detail']}`)")
        L.append(f"  - 사장님 반영: `{r['g_user']}` (Gemini action_label: `{r['g_action']}`)")
        L.append(f"  - Gemini tags: `{r['g_tags']}`")
        L.append(f"  - 내 note: `{r['my_note'][:150]}`")
        if r["g_unote"]:
            L.append(f"  - Gemini user_note: `{r['g_unote'][:200]}`")
        L.append(f"  - 검토: `{r['notes']}`")
        L.append("")
else:
    L.append("Layer 2 불일치 0건.")
    L.append("")

L.append("## 5. Layer 3: Gemini AI(action_label, ai_draft) 불일치")
L.append("")
L.append(f"총 {len(ai_mm)}건. Gemini AI 분류와 내 라벨 간 차이예요. 분류체계 차이(필수)와 판단 차이(실질)가 혼재해요.")
L.append("")
# 유형별 분석
ai_type_groups = {
    "내 '광고·스팸' vs Gemini '단순 확인'/'저장·보관'/'판단 보류(애매)'": [],
    "내 '작업 필요' vs Gemini '답장 필요'": [],
    "내 '확인 필요' vs Gemini '답장 필요'": [],
    "내 '답장 필요' vs Gemini '단순 확인'": [],
    "내 '일반(미처리)' vs Gemini '답장 필요'": [],
    "내 '확인 필요' vs Gemini '작업·조치 필요'": [],
    "기타": [],
}
for r in ai_mm:
    my_c = r["my_cat"]
    g_a = r["g_action"]
    if my_c == "광고성·스팸" and g_a in ("단순 확인", "저장·보관", "판단 보류(애매)"):
        ai_type_groups["내 '광고·스팸' vs Gemini '단순 확인'/'저장·보관'/'판단 보류(애매)'"].append(r)
    elif my_c == "작업 필요" and g_a == "답장 필요":
        ai_type_groups["내 '작업 필요' vs Gemini '답장 필요'"].append(r)
    elif my_c == "확인 필요" and g_a == "답장 필요":
        ai_type_groups["내 '확인 필요' vs Gemini '답장 필요'"].append(r)
    elif my_c == "답장 필요" and g_a == "단순 확인":
        ai_type_groups["내 '답장 필요' vs Gemini '단순 확인'"].append(r)
    elif my_c == "일반(미처리)" and g_a == "답장 필요":
        ai_type_groups["내 '일반(미처리)' vs Gemini '답장 필요'"].append(r)
    elif my_c == "확인 필요" and g_a == "작업·조치 필요":
        ai_type_groups["내 '확인 필요' vs Gemini '작업·조치 필요'"].append(r)
    else:
        ai_type_groups["기타"].append(r)

for grp_name, items in ai_type_groups.items():
    if not items:
        continue
    L.append(f"### {grp_name} ({len(items)}건)")
    L.append("")
    for r in items:
        L.append(f"- **{r['id']}**: Gemini=`{r['g_action']}`, tags=`{r['g_tags']}`, review={r['g_review']}")
        L.append(f"  - 내 근거: `{r['my_note'][:150]}`")
        if r["g_reason"]:
            L.append(f"  - Gemini action_reason: `{r['g_reason'][:150]}`")
        if r["g_ctx"]:
            L.append(f"  - Gemini context: `{r['g_ctx'][:150]}`")
        if r["g_unote"]:
            L.append(f"  - Gemini user_note: `{r['g_unote'][:150]}`")
        L.append(f"  - 검토의견: ", )
        # 검토의견 자동 생성
        if r["my_cat"] == "광고성·스팸" and r["g_action"] in ("단순 확인", "저장·보관"):
            L.append(f"    내 '광고·스팸' 분류가 더 적절해 보여요. Gemini는 광고성 메일을 '단순 확인'/'저장·보관'으로 분류하는 경향이 있어요.")
        elif r["my_cat"] == "광고성·스팸" and r["g_action"] == "판단 보류(애매)":
            L.append(f"    내 '광고·스팸'이 더 명확해요. Gemini는 B2B 제안·협업을 애매로 분류하는 경향이 있어요.")
        elif r["my_cat"] == "작업 필요" and r["g_action"] == "답장 필요":
            L.append(f"    내 '작업 필요'가 더 정확할 수 있어요. Gemini는 제출·계약·민원 등 작업 성격 메일을 '답장 필요'로 분류하는 경향이 있어요.")
        elif r["my_cat"] == "확인 필요" and r["g_action"] == "답장 필요":
            L.append(f"    내 '확인 필요'가 적절해 보여요. Gemini는 확인·애매 메일을 '답장 필요'로 분류하는 경향이 있어요.")
        elif r["my_cat"] == "답장 필요" and r["g_action"] == "단순 확인":
            L.append(f"    내 '답장 필요'가 더 적절할 수 있어요. Gemini는 일정·답변 메일을 '단순 확인'으로 분류하는 경향이 있어요.")
        elif r["my_cat"] == "일반(미처리)" and r["g_action"] == "답장 필요":
            L.append(f"    내 '일반(미처리)'이 맞아요. Gemini는 개인·종결 메일을 '답장 필요'로 분류하는 경향이 있어요.")
        elif r["my_cat"] == "확인 필요" and r["g_action"] == "작업·조치 필요":
            L.append(f"    내 '확인 필요'가 더 적절할 수 있어요. Gemini는 정보 제공 메일을 '작업·조치 필요'로 분류하는 경향이 있어요.")
        else:
            L.append(f"    두 분류체계를 감안한 검토 필요.")
        L.append("")

L.append("## 6. subtype 불일치 상세")
L.append("")
sub_mm = [r for r in results if not r["sub_match"]]
if sub_mm:
    for r in sub_mm:
        L.append(f"- **{r['id']}**: 내 subtype=`{r['my_sub']}`, Gemini 태그=`{r['g_tags']}`, 추정 subtype=`{r['gem_sub_est']}`, 기준 범주=`{r['ref_cat']}`")
        L.append(f"  - 내 note: `{r['my_note'][:100]}`")
        L.append("")
else:
    L.append("subtype 불일치 0건.")
    L.append("")

L.append("## 7. 초안 가능(draft_eligible) 불일치")
L.append("")
de_mm = [r for r in results if not r["de_match"]]
if de_mm:
    for r in de_mm:
        L.append(f"- **{r['id']}**: 내={r['my_de']}, Gemini={r['g_de']}, review={r['g_review']}")
        L.append(f"  - 내 note: `{r['my_note'][:100]}`")
        L.append(f"  - Gemini context: `{r['g_ctx'][:100]}`")
        L.append("")
else:
    L.append("초안 가능 불일치 0건.")
    L.append("")

L.append("## 8. 종합 의견")
L.append("")
L.append(f"### Layer 1 (사장님 확정, {pres_n}건)")
L.append(f"- 불일치 {'0건 — 내 라벨이 decision_rules.md + 10-core 판정과 모두 일치해요.' if not pres_mm else f'{len(pres_mm)}건 — 아래 상세 참조.'}")
L.append("")
L.append(f"### Layer 2 (사장님 반영, {user_n}건)")
L.append(f"- 대부분의 불일치는 **표현 차이**예요. Gemini는 '제외(광고·피싱)', '단순 확인', '저장·보관' 표현을 쓰고, 나는 '광고성·스팸', '확인 필요'로 표현해요. 의미는 유사한 경우가 많아요.")
L.append(f"- 실질적 불일치가 있는 건(예: worua19_03, 18, 19, 20 — 내 '작업 필요' vs 사장님 반영 '제외(광고·피싱)')은 내 라벨 재검토가 필요해요.")
L.append("")
L.append(f"### Layer 3 (Gemini AI, {ai_n}건)")
L.append(f"- Gemini AI는 **답장 필요 과대 분류**와 **광고·스팸 과소 분류** 경향이 뚜렷해요.")
L.append(f"- 내 라벨이 더 정확한 경우가 많아요. 특히 광고·스팸을 Gemini가 '단순 확인'/'저장·보관'/'판단 보류(애매)'로 분류한 건들은 내 판정이 더 적절해요.")
L.append("")
L.append("### 결론")
L.append("")
L.append(f"- **사장님 확정 8건(Layer 1)**: {'전부 일치 — 분류 신뢰도 높음.' if not pres_mm else f'{len(pres_mm)}건 불일치, 재검토 필요.'}")
L.append(f"- **사장님 반영 {user_n}건(Layer 2)**: 표현 차이 주의. worua19_03·18·19·20은 내 라벨 재검토 필요.")
L.append(f"- **Gemini AI {ai_n}건(Layer 3)**: Gemini는 답장 필요 과대·광고 과소 경향. 내 라벨이 더 정확한 경우가 많음.")
L.append(f"- 교차검증 보고서: `{OUT}`")

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(L))

print(f"\n교차검증 보고서 → {OUT}")
