from __future__ import annotations

import unittest
from email.message import EmailMessage

from mailbot.classify import classify
from mailbot.model import AttachmentInfo
from mailbot.normalize import normalize_email_message

from helpers import make_account, make_message


def _masked_email(subject: str, body: str, attachment_count: int | None = None) -> EmailMessage:
    message = EmailMessage()
    message["From"] = "client@example.com"
    message["To"] = "biz@publikgasan.com"
    message["Subject"] = subject
    message["Message-ID"] = "<masked-test@example.com>"
    if attachment_count is not None:
        message["X-Masked-Original-Attachment-Count"] = str(attachment_count)
    message.set_content(body)
    return message


class ClassificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.account = make_account()

    def test_personal_mail_is_not_notified(self) -> None:
        message = make_message(
            "주말 식사 약속",
            "토요일 저녁에 가족이랑 식사하기로 했어요. 잊지 마요.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "일반(미처리)")
        self.assertEqual(result.visibility, "none")
        self.assertFalse(result.draft_eligible)

    def test_advertising_mail_is_filtered(self) -> None:
        message = make_message(
            "특가 이벤트",
            "무료 대출 신청하세요. 지금 바로 이벤트 참여! 수신거부",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "광고성·스팸")
        self.assertEqual(result.visibility, "none")
        self.assertFalse(result.draft_eligible)

    def test_business_notice_without_action_is_normal(self) -> None:
        message = make_message("월간 보고서 발행 완료", "이번 달 보고서가 발행되었습니다.")
        result = classify(message, self.account)
        self.assertEqual(result.category, "보통")
        self.assertEqual(result.action, "없음")
        self.assertFalse(result.draft_eligible)

    def test_work_request_is_draft_eligible_when_allowed(self) -> None:
        message = make_message(
            "홈페이지 리뉴얼 제작 요청",
            "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "작업 필요")
        self.assertEqual(result.subtype, "답변 필요(초안 대상)")
        self.assertTrue(result.draft_eligible)
        self.assertEqual(result.action, "작업")

    def test_reply_request_is_draft_eligible_when_allowed(self) -> None:
        message = make_message(
            "질문 하나",
            "질문이 하나 있어요. 답변 부탁드립니다.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "답장 필요")
        self.assertEqual(result.subtype, "답변 필요(초안 대상)")
        self.assertTrue(result.draft_eligible)

    def test_schedule_confirmation_is_not_draft(self) -> None:
        message = make_message(
            "방문 일정 확인",
            "방문 일정을 확인 부탁드립니다. 언제 가능한가요?",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "답장 필요")
        self.assertEqual(result.subtype, "일정 확인")
        self.assertFalse(result.draft_eligible)
        self.assertIn("일정 확인은 초안 없음", result.draft_block_reasons)

    def test_info_only_is_check_not_draft(self) -> None:
        message = make_message(
            "진행 현황 공유",
            "진행 현황을 공유드립니다. 참고 바랍니다.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "정보 공유(확인만)")
        self.assertFalse(result.draft_eligible)
        self.assertIn("정보 공유는 확인만", result.draft_block_reasons)

    def test_mixed_info_and_request_is_ambiguous(self) -> None:
        message = make_message(
            "자료와 확인 요청",
            "자료를 공유드립니다. 확인 부탁드립니다.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "애매한 확인 필요")
        self.assertFalse(result.draft_eligible)
        self.assertTrue(result.ambiguity)

    def test_attachment_need_blocks_draft(self) -> None:
        message = make_message(
            "첨부 서류 확인",
            "첨부한 서류를 확인해 주세요.",
            attachments=(AttachmentInfo("서류.pdf", ".pdf"),),
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "첨부 확인 필요")
        self.assertTrue(result.attachment_required)
        self.assertEqual(result.attachment_flag, "확인 필요 · 첨부 확인 필요")
        self.assertFalse(result.draft_eligible)

    def test_missing_attachment_reference_blocks_draft(self) -> None:
        message = make_message(
            "첨부 파일 확인",
            "첨부한 파일을 확인해 주세요.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "첨부 확인 필요")
        self.assertTrue(result.attachment_required)
        self.assertEqual(result.attachment_flag, "확인 필요 · 첨부 확인 필요")
        self.assertFalse(result.draft_eligible)

    def test_quote_is_high_risk_and_not_drafted(self) -> None:
        message = make_message(
            "리뉴얼 견적 요청",
            "홈페이지 리뉴얼 견적 요청입니다. 비용과 일정을 알려주세요.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "작업 필요")
        self.assertIn("견적·가격", result.high_risk_reasons)
        self.assertFalse(result.draft_eligible)
        self.assertTrue(any("견적·가격" in reason for reason in result.draft_block_reasons))

    def test_unlisted_sender_blocks_draft(self) -> None:
        account = make_account(allowed=("someone-else@example.com",))
        message = make_message(
            "홈페이지 제작 요청",
            "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
        )
        result = classify(message, account)
        self.assertEqual(result.category, "작업 필요")
        self.assertFalse(result.draft_eligible)
        self.assertIn("허용 수신자 목록에 없음", result.draft_block_reasons)

    def test_ad_collaboration_inquiry_is_not_ad(self) -> None:
        message = make_message(
            "광고 협업 문의",
            "홈페이지 광고 협업을 문의드립니다. 제안 범위와 일정을 알려주세요.",
        )
        result = classify(message, self.account)
        self.assertNotEqual(result.category, "광고성·스팸")
        self.assertIn("광고로 분류하지 않고", result.reason)
        self.assertIn(result.category, {"답장 필요", "작업 필요"})

    def test_ad_proposal_inquiry_is_not_ad(self) -> None:
        message = make_message(
            "광고 대행 제안",
            "광고 대행 제안을 드립니다. 진행 범위와 일정을 확인해 주세요.",
        )
        result = classify(message, self.account)
        self.assertNotEqual(result.category, "광고성·스팸")
        self.assertIn("광고로 분류하지 않고", result.reason)

    def test_ad_call_to_action_stays_ad(self) -> None:
        message = make_message(
            "광고 프로모션 이벤트",
            "광고 프로모션 이벤트 문의하세요. 지금 바로 참여하세요! 수신거부",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "광고성·스팸")

    def test_masked_attachment_count_blocks_draft(self) -> None:
        raw = _masked_email(
            "[매도의뢰] 신축 수익형 건물",
            "아래 물건의 매각을 의뢰드리고자 매물표를 첨부합니다.",
            attachment_count=1,
        )
        normalized = normalize_email_message(raw.as_bytes(), "biz", "gmail")
        self.assertEqual(len(normalized.attachments), 1)
        self.assertEqual(normalized.attachments[0].count, 1)

        result = classify(normalized, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "첨부 확인 필요")
        self.assertTrue(result.attachment_required)
        self.assertFalse(result.draft_eligible)

    def test_listing_notice_is_info_only(self) -> None:
        message = make_message(
            "[A1607 현행 안내] 계약법인 직접 의뢰",
            "지난번 건을 안내드린 뒤 현행 정보를 정리해 다시 전달드립니다. "
            "분양계약 권리·의무를 승계할 실수요 기업을 찾고 있어 중개 협조를 요청드립니다.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "정보 공유(확인만)")
        self.assertFalse(result.ambiguity)
        self.assertFalse(result.draft_eligible)

    def test_media_share_with_masked_attachments_is_info_only(self) -> None:
        raw = _masked_email(
            "인테리어 사진입니다.",
            "대표님, 요청하신 인테리어 사진입니다. 잘 부탁 드립니다.",
            attachment_count=8,
        )
        normalized = normalize_email_message(raw.as_bytes(), "biz", "gmail")
        result = classify(normalized, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "정보 공유(확인만)")
        self.assertFalse(result.attachment_required)
        self.assertFalse(result.draft_eligible)

    def test_system_notice_is_normal_info(self) -> None:
        message = make_message(
            "Meeting settings update",
            "Notification: the emoji reaction picker default will change. "
            "Administrators can adjust settings in the admin console before rollout.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "보통")
        self.assertEqual(result.subtype, "정보 공유(확인만)")
        self.assertFalse(result.ambiguity)
        self.assertFalse(result.draft_eligible)

    def test_quote_inquiry_is_not_high_risk(self) -> None:
        message = make_message(
            "관리자 페이지 확인 방법 문의",
            "저희 사이트에 견적의뢰가 왔는데 이메일엔 정확한 정보가 "
            "관리자 페이지로 들어가야 보일꺼같은데 어떻게해야볼수있는지 문의 드립니다.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "답장 필요")
        self.assertEqual(result.subtype, "답변 필요(초안 대상)")
        self.assertFalse(result.ambiguity)
        self.assertEqual(result.ambiguity, result.subtype == "애매한 확인 필요")
        self.assertTrue(result.draft_eligible)

    def test_action_with_attachment_is_work_attachment(self) -> None:
        raw = _masked_email(
            "연구전담부서/벤처기업 신청-유에스텍",
            "",
            attachment_count=4,
        )
        normalized = normalize_email_message(raw.as_bytes(), "biz", "gmail")
        self.assertEqual(len(normalized.attachments), 1)
        self.assertEqual(normalized.attachments[0].count, 4)

        result = classify(normalized, self.account)
        self.assertEqual(result.category, "작업 필요")
        self.assertEqual(result.subtype, "첨부 확인 필요")
        self.assertTrue(result.attachment_required)
        self.assertFalse(result.draft_eligible)

    def test_ambiguity_flag_matches_ambiguous_subtype(self) -> None:
        message = make_message(
            "자료와 확인 요청",
            "자료를 공유드립니다. 확인 부탁드립니다.",
        )
        result = classify(message, self.account)
        self.assertEqual(result.ambiguity, result.subtype == "애매한 확인 필요")
        self.assertTrue(result.ambiguity)


if __name__ == "__main__":
    unittest.main()
