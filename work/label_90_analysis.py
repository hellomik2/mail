#!/usr/bin/env python3
"""dataset2-90.csv 라벨링 채우기 - 90통 수동 라벨링을 위한 참고 출력"""

import csv
import json

csv_path = "work/dataset2-90.csv"

rows = []
with open(csv_path, encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    for r in reader:
        rows.append(r)

print(f"총 {len(rows)}행")
print()

# 계정별 개수
from collections import Counter
acct_cnt = Counter(r["account"] for r in rows)
print("계정별 개수:", dict(acct_cnt))
print()

# draft_label 분포
draft_cnt = Counter(r["draft_label"] for r in rows)
print("draft_label 분포:", dict(draft_cnt))
print()

# rule_category 분포
rule_cat_cnt = Counter(r["rule_category"] for r in rows)
print("rule_category 분포:", dict(rule_cat_cnt))
print()

# rule_subtype 분포
rule_sub_cnt = Counter(r["rule_subtype"] for r in rows)
print("rule_subtype 분포:", dict(rule_sub_cnt))
print()

# rule_draft_eligible 분포
rde_cnt = Counter(r["rule_draft_eligible"] for r in rows)
print("rule_draft_eligible 분포:", dict(rde_cnt))
print()

# is_core 분포 (rule 기준)
ic_cnt = Counter(r["is_core"] for r in rows)
print("is_core(rule) 분포:", dict(ic_cnt))
print()

# eml 첨부 개수 > 0 인 건
attach_yes = [r for r in rows if int(r["attachment_count"]) > 0]
print(f"첨부 있음: {len(attach_yes)}건")
for r in attach_yes:
    print(f"  {r['id']}: 첨부 {r['attachment_count']}개, {r['attachments'][:80]}")
print()

# batch 분포
batch_cnt = Counter(r["batch"] for r in rows)
print("batch 분포:", dict(batch_cnt))
