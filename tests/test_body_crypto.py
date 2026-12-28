from __future__ import annotations

import base64
import sys
import unittest

from mailbot.body_crypto import CryptoError, DPAPICrypto


class FakeCrypto:
    def protect(self, plaintext: bytes) -> bytes:
        return b"ENC:" + base64.b64encode(plaintext)

    def unprotect(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(b"ENC:"):
            raise ValueError("not a fake ciphertext")
        return base64.b64decode(ciphertext[4:])


class BodyCryptoTests(unittest.TestCase):
    def test_fake_crypto_roundtrip(self) -> None:
        crypto = FakeCrypto()
        plaintext = "정리된 본문입니다.".encode("utf-8")
        ciphertext = crypto.protect(plaintext)
        self.assertNotEqual(ciphertext, plaintext)
        self.assertEqual(crypto.unprotect(ciphertext), plaintext)

    @unittest.skipUnless(sys.platform == "win32", "DPAPI는 Windows에서만 동작해요")
    def test_dpapi_roundtrip(self) -> None:
        crypto = DPAPICrypto()
        plaintext = "DPAPI 왕복 테스트".encode("utf-8")
        ciphertext = crypto.protect(plaintext)
        self.assertNotEqual(ciphertext, plaintext)
        self.assertEqual(crypto.unprotect(ciphertext), plaintext)

    @unittest.skipUnless(sys.platform == "win32", "DPAPI는 Windows에서만 동작해요")
    def test_dpapi_different_user_ciphertext_is_not_reused(self) -> None:
        crypto = DPAPICrypto()
        first = crypto.protect("같은 본문".encode("utf-8"))
        second = crypto.protect("같은 본문".encode("utf-8"))
        self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()