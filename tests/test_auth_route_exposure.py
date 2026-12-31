import unittest

from app import create_app


class AuthRouteExposureTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(DEBUG=False, TESTING=False)
        self.client = self.app.test_client()

    def test_diagnostic_and_otp_status_routes_are_not_exposed(self):
        routes = (
            ('GET', '/auth/debug/session-info'),
            ('POST', '/auth/test/set-session'),
            ('GET', '/auth/test/check-session'),
            ('POST', '/auth/test/clear-session'),
            ('GET', '/auth/oauth-test'),
            ('POST', '/auth/check-otp-status'),
        )

        for method, path in routes:
            with self.subTest(method=method, path=path):
                response = getattr(self.client, method.lower())(
                    path,
                    json={'email': 'someone@example.com'} if method == 'POST' else None,
                )
                self.assertIn(response.status_code, (404, 403))


if __name__ == '__main__':
    unittest.main()
