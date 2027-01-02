import os
import unittest
from unittest.mock import patch

from services import email_service


class EmailServiceTimeoutTests(unittest.TestCase):
    @staticmethod
    def _simulate_stalled_smtp(host, port, timeout=None):
        if timeout is None or timeout <= 0:
            raise AssertionError("Unbounded SMTP connection would block the worker")

        raise TimeoutError("SMTP connection timed out")

    def test_stalled_smtp_connection_does_not_block_email_delivery(self):
        flows = (
            (email_service.send_otp_email, "123456"),
            (email_service.send_password_reset_confirmation, "Test User"),
        )

        for send_email, argument in flows:
            with self.subTest(flow=send_email.__name__):
                with patch.dict(os.environ, {
                    "EMAIL_ADDRESS": "sender@example.com",
                    "EMAIL_APP_PASSWORD": "test-password",
                    "SMTP_REQUEST_TIMEOUT": "7",
                }, clear=True), patch(
                    "services.email_service.smtplib.SMTP",
                    side_effect=self._simulate_stalled_smtp,
                ) as mock_smtp:
                    success, error = send_email(
                        "recipient@example.com", argument
                    )

                mock_smtp.assert_called_once_with(
                    "smtp.gmail.com", 587, timeout=7
                )
                self.assertFalse(success)
                self.assertIsNotNone(error)


if __name__ == "__main__":
    unittest.main()