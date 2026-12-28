from __future__ import annotations

import unittest

from mailbot.privacy import mask_text


class PrivacyTests(unittest.TestCase):
    def test_masks_business_number_landline_and_tokens(self) -> None:
        text = (
            "사업자 123-45-67890, 전화 02-1234-5678, "
            "휴대 010.1234.5678, 계좌 12345678901234, "
            "토큰 abcdefghijklmnopqrstuvwx"
        )
        masked = mask_text(text)
        self.assertIn("***-**-*****", masked)
        self.assertIn("02-****-****", masked)
        self.assertIn("010-****-****", masked)
        self.assertIn("************", masked)
        self.assertIn("********", masked)
        self.assertNotIn("123-45-67890", masked)
        self.assertNotIn("12345678901234", masked)
        self.assertNotIn("abcdefghijklmnopqrstuvwx", masked)

    def test_masks_personal_identifiers(self) -> None:
        text = "연락처 010-1234-5678, 이메일 kim@example.com, 주민 900101-1234567, 카드 1234-5678-9012-3456"
        masked = mask_text(text)
        self.assertIn("010-****-****", masked)
        self.assertIn("***@example.com", masked)
        self.assertIn("******-*******", masked)
        self.assertIn("****-****-****-****", masked)
        self.assertNotIn("1234-5678-5678", masked)


if __name__ == "__main__":
    unittest.main()
