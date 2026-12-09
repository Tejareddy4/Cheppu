from app.graph.confirmer import interpret
from app.graph.state import Conv
from app.graph.classifier import classify_rules
from app.services.privacy import redact
from app.services.village_match import match


def test_village_match():
    assert match("village", "రామాపురం")["village"] == "రామాపురం"
    assert match("village", "not a place") is None


def test_privacy_redaction():
    result = redact("ఆధార్ 1234 5678 9012 OTP 445566")
    assert "1234" not in result and "445566" not in result


def test_confirmer_interpretation():
    conv = Conv(id="unit", step="CONFIRM_VALUE")
    assert interpret("అవును", conv)["intent"] == "yes"
    corrected = interpret("కాదు, సీతారాంపురం", conv)
    assert corrected == {"intent": "no", "rest": "సీతారాంపురం"}


def test_rule_classifier():
    assert classify_rules("పెన్షన్ రావట్లేదు").types == ["pension_stopped"]
    assert classify_rules("ఉద్యోగం కావాలి").unsupported
