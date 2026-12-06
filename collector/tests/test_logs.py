import logging

from app.logs import log_safe


def test_log_safe_escapes_line_breaks():
    assert log_safe("checkout-api") == "checkout-api"
    assert log_safe("evil\nINFO fake line") == "evil\\nINFO fake line"
    assert log_safe("a\r\nb") == "a\\r\\nb"
    assert log_safe(42) == "42"


def test_a_service_name_cannot_forge_a_log_line(caplog):
    logger = logging.getLogger("reqly.test")
    with caplog.at_level(logging.INFO, logger="reqly.test"):
        logger.info("check failed for service=%s", log_safe("api\nCRITICAL forged entry"))
    assert len(caplog.records) == 1
    assert "\n" not in caplog.records[0].getMessage()
