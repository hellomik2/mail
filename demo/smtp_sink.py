#!/usr/bin/env python3
"""발표 데모용 로컬 SMTP 수신함.

외부로 보내지 않고 127.0.0.1:1025에서 받은 메일을 demo/sent/ 에 .eml로 저장해요.
"""

from __future__ import annotations

import asyncore
import smtpd
from datetime import datetime
from pathlib import Path

SENT_DIR = Path(__file__).resolve().parent / "sent"


class Sink(smtpd.SMTPServer):
    def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
        SENT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = SENT_DIR / f"{stamp}.eml"
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        print(f"saved {path}", flush=True)
        return None


if __name__ == "__main__":
    SENT_DIR.mkdir(parents=True, exist_ok=True)
    print("demo SMTP sink: 127.0.0.1:1025 -> demo/sent/", flush=True)
    Sink(("127.0.0.1", 1025), None)
    asyncore.loop()
