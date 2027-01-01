import io
import logging
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from services import email_service


class OtpLoggingTests(unittest.TestCase):
    def test_send_otp_email_does_not_emit_the_otp(self):
        otp = "654321"
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("nexthire-otp-test")
        logger.handlers = [handler]
        logger.setLevel(logging.DEBUG)

        with patch.object(email_service, "send_email", return_value=(True, None)):
            with patch("sys.stdout", stream):
                success, error = email_service.send_otp_email("user@example.com", otp)

        self.assertTrue(success)
        self.assertIsNone(error)
        output = stream.getvalue()
        self.assertNotIn(otp, output)

    def test_auth_routes_do_not_print_oauth_state_or_otp(self):
        source = Path("routes/auth_routes.py").read_text(encoding="utf-8")
        self.assertNotIn("Generated state", source)
        self.assertNotIn("Callback state", source)
        self.assertNotIn("Session state", source)
        self.assertIsNone(re.search(r"(?m)^\s*print\(", source))


if __name__ == "__main__":
    unittest.main()
