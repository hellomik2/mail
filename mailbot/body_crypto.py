from __future__ import annotations

import ctypes
import os
from typing import Protocol, runtime_checkable


class CryptoError(RuntimeError):
    pass


@runtime_checkable
class BodyCrypto(Protocol):
    def protect(self, plaintext: bytes) -> bytes:
        ...

    def unprotect(self, ciphertext: bytes) -> bytes:
        ...


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_ulong),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class DPAPICrypto:
    """Windows DPAPI CurrentUser protection without a separate key file."""

    CRYPTPROTECT_UI_FORBIDDEN = 0x1

    def __init__(self, entropy: bytes = b"") -> None:
        self._entropy = entropy

    def _blob(self, data: bytes) -> tuple[_DataBlob, ctypes.Array]:
        buffer = ctypes.create_string_buffer(data, len(data))
        blob = _DataBlob(
            len(data),
            ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
        )
        return blob, buffer

    def _call(self, function, data: bytes) -> bytes:
        if os.name != "nt":
            raise CryptoError("DPAPI는 Windows에서만 사용할 수 있어요.")
        in_blob, _ = self._blob(data)
        out_blob = _DataBlob()
        entropy_blob = None
        if self._entropy:
            entropy_blob, _ = self._blob(self._entropy)
        ok = function(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob) if entropy_blob is not None else None,
            None,
            None,
            self.CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise CryptoError("DPAPI 암호화에 실패했어요.")
        try:
            size = int(out_blob.cbData)
            payload = (
                ctypes.string_at(out_blob.pbData, size)
                if out_blob.pbData
                else b""
            )
        finally:
            if out_blob.pbData:
                ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        return payload

    def protect(self, plaintext: bytes) -> bytes:
        crypt32 = ctypes.windll.crypt32
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.c_char_p,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(_DataBlob),
        ]
        crypt32.CryptProtectData.restype = ctypes.c_bool
        return self._call(crypt32.CryptProtectData, plaintext)

    def unprotect(self, ciphertext: bytes) -> bytes:
        crypt32 = ctypes.windll.crypt32
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.POINTER(ctypes.c_char_p),
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(_DataBlob),
        ]
        crypt32.CryptUnprotectData.restype = ctypes.c_bool
        return self._call(crypt32.CryptUnprotectData, ciphertext)