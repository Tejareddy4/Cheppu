"""Redact Aadhaar, bank account and OTP details from transcripts before anything is stored."""
import re

_AADHAAR = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_LONG_NUM = re.compile(r"(?<!\d)\d{9,18}(?!\d)")  # bank account numbers
_OTP = re.compile(r"(otp|ఓటీపీ|ఓటిపి|ఓ\.టి\.పి)\D{0,15}\d{4,8}", re.I)
_IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")


def redact(text: str, keep_mobile: bool = False) -> str:
    """keep_mobile: the user is answering the mobile-number question, so 10-digit numbers stay."""
    text = _OTP.sub("[OTP తొలగించబడింది]", text)
    text = _AADHAAR.sub("[నంబర్ తొలగించబడింది]", text)
    if not keep_mobile:
        text = _LONG_NUM.sub("[నంబర్ తొలగించబడింది]", text)
    return _IFSC.sub("[IFSC తొలగించబడింది]", text)


if __name__ == "__main__":
    assert "1234" not in redact("నా ఆధార్ 1234 5678 9012")
    assert "445566" not in redact("OTP 445566")
    assert "12345678901" not in redact("account 12345678901")
    assert redact("సర్వే నంబర్ 123") == "సర్వే నంబర్ 123"
    assert "9848012345" in redact("9848012345", keep_mobile=True)
    print("ok")
