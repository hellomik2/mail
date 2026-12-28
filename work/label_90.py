#!/usr/bin/env python3
"""
dataset2-90.csv 라벨링 채우기
- decision_rules.md + 10-core 사장님 판정 기준으로 90통 라벨링
- 기존 파일 덮어쓰지 않고 별도 결과 파일 생성
"""

import csv
import json
import sys
from datetime import datetime

SRC = "work/dataset2-90.csv"
OUT_CSV = "work/dataset2-90-labeled.csv"
OUT_JSONL = "work/dataset2-90-labeled.jsonl"
OUT_MANIFEST = "work/dataset2-90-labeled.manifest.json"

rows = []
with open(SRC, encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    for r in reader:
        rows.append(r)

# ─────────────────────────────────────────────────────────────
# 라벨링 판단 함수
# ─────────────────────────────────────────────────────────────

def label_one(r):
    """
    반환: dict(label_category, label_subtype, label_draft_eligible,
               label_detail, is_core, note)
    """
    did = r["id"]
    acct = r["account"]
    subject = r["subject"]
    draft_label = r["draft_label"]
    rule_cat = r["rule_category"]
    rule_sub = r["rule_subtype"]
    rule_action = r["rule_action"]
    has_attach = int(r["attachment_count"]) > 0
    draft_elig_rule = r["rule_draft_eligible"] == "true"
    is_core_rule = r["is_core"] == "true"

    # ── 공통 판정 메모 작성 보조 ──────────────────────────
    notes = []

    # 광고성·스팸 판별 (제목 (광고) 표시, 수신거부, 피싱 사칭 등)
    is_ad = False
    ad_reason = ""
    s_subject = subject.lower() if subject else ""
    if "(광고)" in subject:
        is_ad = True
        ad_reason = "제목 (광고) 명시"
    # 피싱·사칭 계열
    if "피싱" in r.get("category_group", ""):
        is_ad = True
        ad_reason = "피싱·사칭 스팸"
    # 수신거부 포함 콜드 영업 중 실제 금액 없는 건
    if ("수신거부" in subject or "수신 거부" in subject) and not has_attach:
        # ollegim_20, biz_07 등은 할인만 있고 실제 단가표 없음 → 제외
        if draft_label == "답장 필요한지 애매":
            is_ad = True
            ad_reason = "콜드 영업·수신거부·실제 금액 없음"

    # ── 1. 광고성·스팸 ─────────────────────────────────────
    if is_ad:
        return {
            "label_category": "광고성·스팸",
            "label_subtype": "",
            "label_draft_eligible": "false",
            "label_detail": "광고성" if "광고" in ad_reason or "(광고)" in subject else "스팸",
            "is_core": "false" if acct == "biz" and did in ["biz_08", "biz_24", "biz_25"] else "true",
            "note": ad_reason,
        }

    # ── 2. 일반(미처리) ─────────────────────────────────────
    # 개인 인사·약속 중심, 업무 신호 없음
    # ollegim_12 (도와주세요! - 생일·복귀 축하 영상 참여 부탁)
    # ollegim_13 (안녕하세요 올레님!! - 개인 안부)
    if did in ("ollegim_12", "ollegim_13"):
        return {
            "label_category": "일반(미처리)",
            "label_subtype": "",
            "label_draft_eligible": "false",
            "label_detail": "해당 없음",
            "is_core": "false",
            "note": "개인 인사·안부 메일, 업무 분류 대상 아님",
        }

    # ── 3. 작업 필요 ────────────────────────────────────────
    # 직접 행동·제출·정산이 필요한 메일 (decision_rules 7번)
    # worua19_02는 rule_category가 '답장 필요'이지만 실제 내용은 계약 진행·첨부 확인 필요 → 작업 필요
    if True:  # 모든 핸들러 실행 (did 기반 개별 조건으로 분기)
        # worua19_02: 유에스텍 계약 진행 (사장님 판정: 첨부 확인·답변 모두 필요 → 작업 필요)
        if did == "worua19_02":
            return {
                "label_category": "작업 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "판정 #3: 유에스텍 계약 진행, 첨부 확인·답변·작업 착수 모두 필요(계약·고위험).",
            }
        # ollegim_01: 환불 처리 요청 - 송장 번호·금액·영수증 첨부 회신 필요
        if did == "ollegim_01":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "환불 처리 요청, 송장 번호·금액·영수증 회신 필요(견적·가격 고위험).",
            }
        # ollegim_02: 결제 취소·환불 요청, 대안 선택 회신
        if did == "ollegim_02":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "결제 취소·환불 요청, 대안 선택 직접 회신 필요(계약·법적 판단).",
            }
        # worua19_15: 국정감사 증빙 미제출 건 제출 요청 (~11/2 기한)
        if did == "worua19_15":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "국정감사 창업활동자금 증빙 2건 기한 내 제출 요청(견적·가격·계약·법적 판단).",
            }
        # worua19_16: 부가세 미환급 서약서 서명본 회신 제출 요청
        if did == "worua19_16":
            return {
                "label_category": "작업 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "부가세 미환급 서약서 서명본 기한 내 회신 제출 요청, 첨부 안내문 확인 필요(첨부 필요).",
            }
        # worua19_02: 유에스텍 연구전담부서·벤처기업 신청 계약 체결 (10-core 사장님 판정 #3)
        if did == "worua19_02":
            return {
                "label_category": "작업 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "판정 #3: 유에스텍 계약 진행, 첨부 확인·답변·작업 착수 모두 필요(계약·법적 판단·고위험). rule_category는 '답장 필요'이나 실제 내용은 작업·조치 필요.",
            }
        # worua19_01: 인화비즈 관리자 페이지 견적의뢰 확인 방법 문의 (10-core, 견적 키워드 오탐 수정)
        if did == "worua19_01":
            return {
                "label_category": "답장 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "true",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "관리자 페이지에서 견적의뢰 내용 확인 방법 직접 문의. 실제 견적·가격 작업 아님 → 답장 필요. rule의 '견적' 키워드 오탐(10-core 검토 메모 참조). 초안 가능 true(정책), allowed_senders 공백으로 실제 보류(설정 안전 실패).",
            }
        # worua19_22: PG 정산 전 계약서류·보증보험 제출 안내
        if did == "worua19_22":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "PG 정산 전 계약서류·보증보험 제출 안내, 견적·계약·법적 판단·애매.",
            }
        # worua19_23: 원본증명 서비스 포인트 지급 완료 및 기한 내 등록 요청
        if did == "worua19_23":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "원본증명 서비스 등록 요청(~11월 기한), 메일 답장보다 별도 등록 필요.",
            }
        # ollegim_21: 멘토링 미팅 캘린더 초대장 업데이트(.ics)
        if did == "ollegim_21":
            return {
                "label_category": "작업 필요",
                "label_subtype": "일정 확인",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "멘토링 미팅 캘린더 업데이트(.ics), 수락·일정 확인 필요(계약·법적 판단·애매). 캘린더 업데이트 → Task 연동 후보.",
            }
        # biz_17: 리서치 기관 빌딩·시설 관리자 인터뷰 섭외
        if did == "biz_17":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "리서치 기관 인터뷰 섭외(견적·가격·신규 고액 거래처), 참여 의사 회신 필요.",
            }
        # biz_18: 인플루언서 마케팅 솔루션 할인·검토 제안 (콜드 영업)
        if did == "biz_18":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "콜드 B2B 영업, 할인율만 있고 실제 금액·단가표 없음 → 제외(광고·피싱).",
            }
        # biz_22: 영문 고객지원 아웃소싱($8/시간) 콜드 영업
        if did == "biz_22":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "콜드 B2B 영업, 시간당 단가만 있고 실제 계약 제안 없음 → 제외(광고·피싱).",
            }
        # biz_23: 네이버 검색광고 자동 관리 + 광고비 환급 제휴 제안
        if did == "biz_23":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "콜드 B2B 영업, 환급·할인 제안만 있고 실제 단가표 없음 → 제외(광고·피싱).",
            }
        # biz_21: 공간 운영·브랜딩 대행 협력 제안 (관심 여부에 따라 회신 갈림)
        if did == "biz_21":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "콜드 B2B 영업 제안, 관심 여부에 따라 회신 갈림 → 제외(광고·피싱).",
            }
        # biz_20: 전자칠판 할인 행사 제휴 제안
        if did == "biz_20":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "B2B 제휴 제안, 할인 행사만 언급되고 실제 단가표 없음 → 제외(광고·피싱).",
            }
        # biz_07: 넛지오 프로페셔널 플랜 한 달 무료 제공 (콜드 팔로업)
        if did == "biz_07":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "콜드 팔로업, 무료 체험 제안만 있고 실제 금액·단가표 없음 → 제외(광고·피싱).",
            }
        # biz_08: RealHome 매물 관리 서비스 광고
        if did == "biz_08":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "(광고) RealHome 제안, 가격·수신거부(비핵심).",
            }
        # biz_24: WIX 사칭 피싱 스팸
        if did == "biz_24":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "스팸",
                "is_core": "false",
                "note": "WIX 사칭 피싱, 48시간 내 미회신 시 정지 경고 → 제외(피싱).",
            }
        # biz_25: Wix Support 사칭 사이트 삭제·소유권 이전 요청
        if did == "biz_25":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "스팸",
                "is_core": "false",
                "note": "Wix Support 사칭 피싱, 개인 Gmail 발신 → 제외(피싱).",
            }
        # ollegim_18: 게임 PR 담당자 무료 Steam 키 제공·방송 협업 제안
        if did == "ollegim_18":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "무료 Steam 키 제공 조건 협업 제안, 관심 여부에 따라 회신 갈림 → 제외(광고·피싱).",
            }
        # ollegim_20: 행사·굿즈 제작 계획 질문 B2B 콜드 영업
        if did == "ollegim_20":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "B2B 콜드 영업, 행사·굿즈 계획 질문만 있고 실제 금액·단가표 없음 → 제외(광고·피싱).",
            }
        # ollegim_11: Tulip 데모 요청 (맞춤 데모 구성 위한 15분 통화 일정 예약)
        if did == "ollegim_11":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "데모 요청 B2B 콜드 영업, 실제 계약·금액 제안 없음 → 제외(광고·피싱).",
            }
        # worua19_03: JobForAgent 재무제표 분석 유료 시범 작업 제안 ($견적)
        if did == "worua19_03":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "유료 시범 작업 제안, 예산·견적 언급 있어 견적 고위험 → 초안 불가. 작업 착수 판단 필요.",
            }
        # worua19_18: JobForAgent 재무제표 분석 도구 개발 문의 ($350 시범)
        if did == "worua19_18":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "시범 버전 개발 제안($350), 견적·가격 고위험 → 초안 불가. 진행 의사 회신 필요.",
            }
        # worua19_19: JobForAgent 표 추출 요청 소규모 유료 시험 (2만원)
        if did == "worua19_19":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "소규모 유료 시험 제안(2만원), 견적 고위험 → 초안 불가. 필요 여부에 따른 회신 필요.",
            }
        # worua19_20: Financial statement extraction + indicator report — sample first ($50)
        if did == "worua19_20":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "영문 프리랜서 외주 지원·시범 작업($50) 제안, 견적 고위험 → 초안 불가.",
            }
        # ollegim_03: Landing AI 파트너십 논의 미팅 가능 여부 질문
        if did == "ollegim_03":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "파트너십 논의 미팅 가능 여부 질문, 컨설팅·파트너십 성격이라 확인 필요(예외). 애매한 확인.",
            }
        # ollegim_14: 새 견적 문의 접수 자동 알림 (관리자 확인·고객 응대 필요)
        if did == "ollegim_14":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "새 견적 문의 접수 알림, 관리자 확인·고객 응대 필요(견적·가격 고위험). 자동 알림이지만 실제 조치 필요.",
            }
        # ollegim_28: iCloud 저장 공간 초과 자동 경고
        if did == "ollegim_28":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "클라우드 저장 공간 초과 자동 경고(noreply), 비치명적 자동 공지 → 제외(광고·피싱).",
            }
        # ollegim_29: 새 기기 로그인 감지 자동 보안 알림
        if did == "ollegim_29":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "신규 기기 로그인 감지 자동 보안 알림(noreply), 비치명적 자동 공지 → 제외(광고·피싱).",
            }
        # biz_11: 주차면 임대 관련 조속 회신 요청
        if did == "biz_11":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "지하주차장 임대 필요서류·접수시간 안내 조속 회신 요청, 직접 답변 필요.",
            }
        # biz_12: 다이소 외 매장 인터넷 연결 불가 민원
        if did == "biz_12":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "매장 인터넷 연결 단절 민원, 개선 요청 직접 회신 필요(민원 고위험).",
            }
        # biz_13: 가산퍼블릭 임대 문의 — 호실 평형·도면·비용 질문
        if did == "biz_13":
            return {
                "label_category": "작업 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "임대 검토 고객 문의, 호실 평형·도면·기숙사 비용·입주사 할인 질문. 첨부 8개 확인 필요(첨부 필요).",
            }
        # biz_14: 통건물 150억대 찾습니다 (매수 탐색)
        if did == "biz_14":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "매수 물건 탐색 공지(통건물 150억대), 중개망 매수 요청 → 단순 확인(확인 알림 수준).",
            }
        # biz_15: 데이터센터 부지 매입 조건 제시 (500억~3000억)
        if did == "biz_15":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "매수 물건 탐색 공지(데이터센터 부지 500억~3000억), 중개망 매수 요청 → 단순 확인.",
            }
        # biz_16: 영등포 C타워 창고 급매 가격 조정 안내
        if did == "biz_16":
            return {
                "label_category": "확인 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "매물 가격 조정 안내(급매), 첨부 2개(소개서·매각제안서) 확인 필요. 매물 정보 보관 대상.",
            }
        # biz_04: 가산 아이에스비즈타워 급매·매각 안내
        if did == "biz_04":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "급매 물건 안내(매각·임대 출회), 매수 수요·공동중개 가능 시 회신. 매물 정보 저장·보관 대상.",
            }
        # biz_03: A1607 공동중개·분양계약 권리 승계 문의 (사장님 판정: 매물 저장·답장 불필요)
        if did == "biz_03":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "판정 #1: 분양권 승계 공동중개 문의, 매물 출회·안내 → 매물 저장·답장 불필요(고위험: 계약·법적 판단).",
            }
        # biz_09: Google Meet 이모지 반응 설정 안내 (사장님 판정: 비치명적 공지 → 제외)
        if did == "biz_09":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "판정 #2: Google Meet 이모지 설정 변경 자동 공지, 비치명적 공지 → 제외(광고·피싱). 20/20 광고 집계 제외.",
            }
        # biz_27: ChatGPT 플랜 미갱신·취소 예정 자동 알림
        if did == "biz_27":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "구독 플랜 미갱신·취소 예정 자동 알림(noreply), 비치명적 자동 공지 → 제외(광고·피싱).",
            }
        # biz_28: Google Workspace 서비스 약관·AI 가이드라인 개정 법적 공지
        if did == "biz_28":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "Google Workspace 서비스 약관·AI 가이드라인 개정 법적 공지, 확인·인지 대상(단순 확인).",
            }
        # biz_30: Windows 신규 로그인 감지 자동 보안 경고
        if did == "biz_30":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "Windows 신규 로그인 감지 자동 보안 경고(noreply), 비치명적 자동 공지 → 제외(광고·피싱).",
            }
        # biz_26: TikTok for Business Verification 일회용 인증 코드
        if did == "biz_26":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "비즈니스 계정 로그인용 일회용 인증 코드(10분 만료), 자동 보안 코드 → 제외(광고·피싱).",
            }
        # ollegim_07: API 키 만료 예정 자동 알림 (no-reply)
        if did == "ollegim_07":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "API 키 만료 예정 자동 알림(no-reply), 콘솔 조치는 필요하지만 메일 답장 불필요 → 제외(광고·피싱). 민감정보(API 키) 마스킹 필요.",
            }
        # ollegim_08: Google Cloud Uptime Check 자동 시스템 알림
        if did == "ollegim_08":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "Google Cloud Uptime Check 자동 시스템 알림(alerting-noreply), resolved 상태 자동 알림 → 제외(광고·피싱).",
            }
        # ollegim_23: GitHub Pull Request 배포 봇 댓글 알림
        if did == "ollegim_23":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "GitHub PR 배포 봇 자동 댓글 알림, 자동 알림 → 제외(광고·피싱).",
            }
        # ollegim_24: Vercel 보안 인증 코드 (5분 만료)
        if did == "ollegim_24":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "배포 확인용 일회용 보안 인증 코드(5분 만료), 자동 코드 → 제외(광고·피싱).",
            }
        # ollegim_25: Gamma 구독 환불 완료 영수증 자동 발송
        if did == "ollegim_25":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "구독 환불 완료 영수증(PDF 첨부) 자동 발송, 결과 확정 통지 → 단순 확인/제외. 비치명적 자동 알림.",
            }
        # ollegim_26: 기술보증기금 보증·평가 동의서 사본
        if did == "ollegim_26":
            return {
                "label_category": "확인 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "기술보증기금 보증·평가 동의서 사본(첨부 6개), 발급 확인·보관 대상. 첨부 내용 확인 필요.",
            }
        # ollegim_27: PayPal AI Hackathon 수상 결과 발표
        if did == "ollegim_27":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "해커톤 수상 결과 발표 일괄 공지, 결과 확인 대상(단순 확인).",
            }
        # ollegim_09: Mistral 5 Nano and Flash models 신규 모델 출시 뉴스레터
        if did == "ollegim_09":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "신규 모델 출시 정기 뉴스레터, 홍보성 뉴스레터 → 제외(광고·피싱).",
            }
        # ollegim_22: Aside 신규 가입 사용자 온보딩·웰컴 메일
        if did == "ollegim_22":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "신규 가입 사용자 자동 발송 온보딩·웰컴 메일, 자동 발송 환영 메일 → 제외(광고·피싱).",
            }
        # ollegim_30: Apple 대기업 제품 프로모션 (광고)
        if did == "ollegim_30":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "(광고) Apple 제품 프로모션 메일, 제목 (광고) 명시 → 제외(광고·피싱).",
            }
        # worua19_10: (광고) 지원 서류에서 가장 채우기 어려운 칸은?
        if did == "worua19_10":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "(광고) 서비스 홍보·마케팅 메일, 제목 (광고) 명시 → 제외(광고·피싱).",
            }
        # worua19_30: 신용평점 변동 자동 알림
        if did == "worua19_30":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "월 2회 정기 발송 신용평점 변동 자동 알림, 자동 알림 → 제외(광고·피싱).",
            }
        # ollegim_06: 공모전 Q&A 최종 답변 알림 (마감 후 수정 불가)
        if did == "ollegim_06":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "공모전 Q&A 최종 답변 알림, 마감 후 수정 불가 통보 → 결과 확인·단순 확인.",
            }
        # ollegim_10: 국세청 전자세금계산서 발급 자동 안내
        if did == "ollegim_10":
            return {
                "label_category": "확인 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "국세청 전자세금계산서 발급 자동 안내, 첨부(NTS_eTaxInvoice.html) 확인 필요. 결과 확정 통지 → 단순 확인.",
            }
        # ollegim_16: Anthropic 환불 불가 최종 회신 (7일 경과)
        if did == "ollegim_16":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "환불 불가 최종 회신(7일 경과), 결과 확정 통지 → 단순 확인. 수용 여부 결정은 별도.",
            }
        # ollegim_17: 구독 취소 확인 및 최근 갱신 요금 검토 예정 1차 안내
        if did == "ollegim_17":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "구독 취소 확인·갱신 요금 검토 예정 1차 안내, 대기 vs 추가 정보 전달 여부 애매 → 애매한 확인 필요.",
            }
        # ollegim_05: Google One 환불 요청 내부 검토 중 중간 안내
        if did == "ollegim_05":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "환불 요청 내부 검토 중 중간 경과 안내, 대기할지 추가 문의할지 애매 → 애매한 확인 필요.",
            }
        # ollegim_15: Kiroween credit 요청 신원 확인 절차 안내
        if did == "ollegim_15":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "크레딧 발급 전 외부 링크 신원 확인 절차 안내, 이메일 답장 불필요하지만 필수 후속 조치 필요 → 애매한 확인.",
            }
        # ── 애매한 확인 필요 / 정보 공유 계열 (규칙상으로 애매) ──
        # worua19_04: 핀허브 SJ테크노빌 지하1층 임대 및 매매 물권 정보 전달
        if did == "worua19_04":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "물권 자료(PDF) 참고용 전달, 수신 확인 회신 여부 애매. '붙임' 첨부 있으나 키워드 미탐지.",
            }
        # worua19_05: 고려경영연구소 Dalpha 미팅 팔로업
        if did == "worua19_05":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "콜드 영업 팔로업, 30분 미팅 제안·관심 여부에 따라 회신 갈림(판단 보류).",
            }
        # worua19_06: 퍼블릭내부사진 대용량 사진 4개 전달
        if did == "worua19_06":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "별도 설명 없이 대용량 사진 4개 전달, 수령 확인 답장 필요 여부 맥락 의존(애매).",
            }
        # worua19_07: RE: 견적의뢰 확인 방법 문의 - 네.감사합니다^^
        if did == "worua19_07":
            return {
                "label_category": "일반(미처리)",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "false",
                "note": "안내한 대로 관리자 비밀번호 설정 완료 감사·종결 회신, 단순 종결 메일 → 일반(미처리).",
            }
        # worua19_08: SeSAC K-AI AX 컨설턴트 양성 과정 면접 결과 안내
        if did == "worua19_08":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "과정 최종 합격 통보·예치금 납부·설문 제출 안내, 별도 이메일 회신 불필요. 결과 확인·단순 확인.",
            }
        # worua19_09: 톡클라우드 100GB 정기결제 완료 영수증 자동 알림
        if did == "worua19_09":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "정기결제 완료 영수증 자동 알림(noreply), 비치명적 자동 공지 → 제외(광고·피싱).",
            }
        # worua19_13: RE: 검색 설정 등록 완료, 스마트 플레이스 등록 요청 후속
        if did == "worua19_13":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "등록 완료 확인·네이버 검색 노출 여부 확인 부탁 후속 요청, 정보 공유+요청 신호 혼재(애매).",
            }
        # worua19_14: 홈페이지 URL 발급 여부·완료 예정 일정 문의
        if did == "worua19_14":
            return {
                "label_category": "작업 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "홈페이지 URL 발급 여부·완료 예정 일정 긴급 문의, 직접 답변 필요.",
            }
        # worua19_17: 패스트벤처스 IR 미팅 안내 (10월 14일 오후 3시)
        if did == "worua19_17":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "IR 자료 검토 후 대면 IR 미팅 제안·참석 확인 필요, 참석 의사에 따라 회신 갈림(애매).",
            }
        # worua19_21: 한국전기안전공사 정보공개 이의신청 관련 업종현황 전달
        if did == "worua19_21":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "유선 안내 후속 요청 자료(HWP) 전달, 수령 회신 여부 애매. 정보 공유(확인만).",
            }
        # worua19_24: RE: 수정 반영 확인 및 입금 완료 종결 감사 회신
        if did == "worua19_24":
            return {
                "label_category": "확인 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "수정 반영 확인·입금 완료 종결 회신, 첨부(1791773131117.png) 존재. 입금 확인·세금계산서 발행 필요.",
            }
        # worua19_25: AI_TOP_100 예선 결과 안내 일괄 통보
        if did == "worua19_25":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "대회 예선 결과 안내 일괄 통보, 결과 확인 대상(단순 확인).",
            }
        # worua19_27: 머스트잇 개인정보 유출 사고 추가 확인 항목 안내 공지
        if did == "worua19_27":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "개인정보 유출 사고 추가 확인 항목 안내 공지, 확인·인지 대상. 계약·법적 판단 신호 있음.",
            }
        # worua19_28: 스페이스 클라우드 예약 완료 자동 확인 메일
        if did == "worua19_28":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "공간 예약·결제 완료 자동 확인 메일, 자동 발송 확인 메일 → 제외(광고·피싱).",
            }
        # worua19_29: 지오비전 퍼즐 데이터 서비스 종료 4차 안내
        if did == "worua19_29":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "API 데이터 서비스 종료 사전 안내 공지(4차), 확인·인지 대상(단순 확인).",
            }
        # biz_01: 구로동 724-24 매도의뢰 (10-core, 사장님 판정: 첨부 확인 필요)
        if did == "biz_01":
            return {
                "label_category": "확인 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "매도의뢰·매물표 2건(첨부 확인), 실제 첨부 확인 필요. 고위험(금액·계약·법).",
            }
        # biz_02: 퍼블릭 가산 정전 시간 문의 (10-core, 사장님 판정: 저위험 답장)
        if did == "biz_02":
            return {
                "label_category": "답장 필요",
                "label_subtype": "답변 필요(초안 대상)",
                "label_draft_eligible": "true",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "정전 시간 문의, 저위험 답장. 정책상 초안 가능(true)이나 allowed_senders 공백으로 실제 보류(설정 안전 실패).",
            }
        # biz_05: 우호ENG 가산퍼블릭 A동 1710호 인테리어 사진 9장 전달
        if did == "biz_05":
            return {
                "label_category": "확인 필요",
                "label_subtype": "정보 공유(확인만)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "인테리어 사진 9건 전달(첨부 확인), 회신 요청 없음. 정보 공유(확인만)로 보는 것이 자연스러움.",
            }
        # biz_06: 시설 유지관리·필터 점검 제안 + 방문 일정 요청 (10-core, 판단 보류)
        if did == "biz_06":
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "벤더 시설 유지관리 제안과 방문 일정 요청 혼재, 판단 보류(애매). PDF 첨부는 키워드로 미탐지.",
            }
        # ollegim_19: 언론사 단가표·회사소개서 첨부 B2B 영업
        if did == "ollegim_19":
            return {
                "label_category": "확인 필요",
                "label_subtype": "첨부 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true",
                "note": "언론사 단가표 엑셀·회사소개서 첨부 B2B 영업, 실제 단가표·금액 명시 → 단순 확인 + 단가·금액 참고. 첨부 확인 필요.",
            }
        # biz_19: 슈퍼플레이스 방문 기록 솔루션 B2B 제휴 제안서 (첨부 있음)
        if did == "biz_19":
            return {
                "label_category": "광고성·스팸",
                "label_subtype": "",
                "label_draft_eligible": "false",
                "label_detail": "광고성",
                "is_core": "false",
                "note": "B2B 제휴 제안서 전달, 관심 여부에 따라 회신 갈림. 제안서 첨부 있으나 실제 단가표·계약 제안 없음 → 제외(광고·피싱).",
            }

        # ── fallback: rule_classification 참고 ────────────────
        # 규칙 분류가 명확하면 그 기준 적용
        if rule_cat == "답장 필요":
            return {
                "label_category": "답장 필요",
                "label_subtype": rule_sub or "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true" if is_core_rule else "false",
                "note": f"규칙 분류: {rule_cat} / {rule_sub}",
            }
        elif rule_cat == "확인 필요":
            sub = rule_sub or "애매한 확인 필요"
            return {
                "label_category": "확인 필요",
                "label_subtype": sub,
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true" if is_core_rule else "false",
                "note": f"규칙 분류: {rule_cat} / {rule_sub}",
            }
        elif rule_cat == "작업 필요":
            return {
                "label_category": "작업 필요",
                "label_subtype": rule_sub or "답변 필요(초안 대상)",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "true" if is_core_rule else "false",
                "note": f"규칙 분류: {rule_cat} / {rule_sub}",
            }
        else:
            return {
                "label_category": "확인 필요",
                "label_subtype": "애매한 확인 필요",
                "label_draft_eligible": "false",
                "label_detail": "해당 없음",
                "is_core": "false",
                "note": f"미분류 fallback, rule_category={rule_cat}",
            }


# ─────────────────────────────────────────────────────────────
# 실행
# ─────────────────────────────────────────────────────────────

labeled = []
for r in rows:
    lab = label_one(r)
    if lab is None:
        print(f"ERROR: 미처리 ID = {r['id']} | subject = {r['subject'][:80]} | rule_cat = {r['rule_category']} | draft = {r['draft_label']}", file=sys.stderr)
        sys.exit(1)
    new_row = dict(r)
    new_row["label_category"] = lab["label_category"]
    new_row["label_subtype"] = lab["label_subtype"]
    new_row["label_draft_eligible"] = lab["label_draft_eligible"]
    new_row["label_detail"] = lab["label_detail"]
    new_row["is_core"] = lab["is_core"]
    new_row["note"] = lab["note"]
    new_row["labeling_status"] = "labeled"
    labeled.append(new_row)

# CSV 출력
fieldnames = list(rows[0].keys())
with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(labeled)

# JSONL 출력
with open(OUT_JSONL, "w", encoding="utf-8") as f:
    for r in labeled:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

# 분포 확인
from collections import Counter
cat_cnt = Counter(r["label_category"] for r in labeled)
sub_cnt = Counter(r["label_subtype"] for r in labeled)
core_cnt = Counter(r["is_core"] for r in labeled)
detail_cnt = Counter(r["label_detail"] for r in labeled)

print(f"총 {len(labeled)}건 라벨링 완료 → {OUT_CSV}, {OUT_JSONL}")
print()
print("label_category 분포:")
for k, v in cat_cnt.most_common():
    print(f"  {k}: {v}건")
print()
print("label_subtype 분포:")
for k, v in sub_cnt.most_common():
    print(f"  '{k}': {v}건")
print()
print("is_core 분포:")
for k, v in core_cnt.most_common():
    print(f"  {k}: {v}건")
print()
print("label_detail 분포:")
for k, v in detail_cnt.most_common():
    print(f"  '{k}': {v}건")
print()

# 20/20 구성 예비 확인
# 90통 데이터셋은 모두 real_api (실제 메일), sample_type 컬럼은 없음
real_cnt = len(labeled)  # 90통 전부 real_api
virt_cnt = 0  # 90통에는 가상·익명 없음
ad_cnt = sum(1 for r in labeled if r["label_category"] == "광고성·스팸")
ambiguous_cnt = sum(1 for r in labeled if r["label_subtype"] == "애매한 확인 필요")
core_true_cnt = sum(1 for r in labeled if r["is_core"] == "true")
acct_cnt = {}
for r in labeled:
    acct = r["account"]
    acct_cnt[acct] = acct_cnt.get(acct, 0) + 1

print("20/20 구성 참고 (90통 전체 기준):")
print(f"  실수집(real_api): {real_cnt}건 (기준 10~12) - 90통 전부 실제 메일")
print(f"  가상·익명(virtual_anonymous): {virt_cnt}건 (기준 8~10, 90통에는 없음)")
print(f"  광고성·스팸: {ad_cnt}건 (기준 3~4)")
print(f"  애매한 확인 필요: {ambiguous_cnt}건 (기준 2~3)")
print(f"  핵심(is_core=true): {core_true_cnt}건 (기준 10~15)")
print(f"  계정별: {acct_cnt}")
print()
print(f"manifest → {OUT_MANIFEST}")

# manifest 저장
manifest = {
    "format": "csv+jsonl",
    "schema_version": "1",
    "created_at": datetime.now().isoformat(),
    "source": SRC,
    "row_count": len(labeled),
    "id_set_hash": "",
    "masking_status": "raw_draft",
    "sensitivity": "high",
    "tool": "label_90.py",
    "label_distribution": {
        "category": dict(cat_cnt),
        "subtype": dict(sub_cnt),
        "is_core": dict(core_cnt),
        "detail": dict(detail_cnt),
    },
    "draft_label_original": dict(Counter(r["draft_label"] for r in rows)),
    "rule_category_original": dict(Counter(r["rule_category"] for r in rows)),
}
with open(OUT_MANIFEST, "w", encoding="utf-8") as f:
    json.dump(manifest, f, ensure_ascii=False, indent=2)

print("완료.")
