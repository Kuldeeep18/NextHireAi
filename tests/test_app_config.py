import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import app as app_module


class TestAppConfig(unittest.TestCase):
    def test_production_fails_closed_when_secret_key_missing(self):
        with patch.object(app_module, '_is_test_runner', return_value=False):
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError) as ctx:
                    app_module.create_app()
        self.assertIn('SECRET_KEY', str(ctx.exception))

    def test_production_fails_closed_when_secret_key_is_default_placeholder(self):
        for placeholder in (
            app_module.DEFAULT_SECRET_KEY,
            'your-secret-key-here-change-in-production',
            '   ',
        ):
            with self.subTest(placeholder=placeholder):
                with patch.object(app_module, '_is_test_runner', return_value=False):
                    with patch.dict(os.environ, {'SECRET_KEY': placeholder}, clear=True):
                        with self.assertRaises(RuntimeError):
                            app_module.create_app()

    def test_explicit_testing_false_fails_closed_even_under_test_runner(self):
        with patch.dict(os.environ, {'TESTING': '0'}, clear=True):
            with self.assertRaises(RuntimeError):
                app_module.create_app()

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                app_module.create_app({'TESTING': False})

    def test_unit_test_runner_allows_create_app_without_env_setup(self):
        with patch.dict(os.environ, {}, clear=True):
            flask_app = app_module.create_app()
        self.assertEqual(flask_app.config['SECRET_KEY'], app_module.DEFAULT_SECRET_KEY)
        self.assertFalse(flask_app.config['DEBUG'])

    def test_production_boots_with_real_secret_key(self):
        with patch.object(app_module, '_is_test_runner', return_value=False):
            with patch.dict(os.environ, {'SECRET_KEY': 'super-strong-prod-secret'}, clear=True):
                flask_app = app_module.create_app()
        self.assertEqual(flask_app.config['SECRET_KEY'], 'super-strong-prod-secret')
        self.assertFalse(flask_app.config['DEBUG'])
        self.assertFalse(flask_app.config['SESSION_COOKIE_SECURE'])

    def test_debug_mode_allows_missing_secret_key(self):
        with patch.object(app_module, '_is_test_runner', return_value=False):
            with patch.dict(os.environ, {'FLASK_DEBUG': 'true'}, clear=True):
                flask_app = app_module.create_app()
        self.assertTrue(flask_app.config['DEBUG'])
        self.assertEqual(flask_app.config['SECRET_KEY'], app_module.DEFAULT_SECRET_KEY)

    def test_testing_mode_allows_missing_secret_key(self):
        with patch.object(app_module, '_is_test_runner', return_value=False):
            with patch.dict(os.environ, {'TESTING': '1'}, clear=True):
                flask_app = app_module.create_app()
            self.assertTrue(flask_app.config['TESTING'])

            with patch.dict(os.environ, {}, clear=True):
                flask_app_override = app_module.create_app({'TESTING': True})
            self.assertTrue(flask_app_override.config['TESTING'])

    def test_session_cookie_secure_respects_environment(self):
        for truthy in ('true', '1', 'TRUE', 'yes'):
            with self.subTest(value=truthy):
                with patch.dict(
                    os.environ,
                    {'SECRET_KEY': 'prod-secret', 'SESSION_COOKIE_SECURE': truthy},
                    clear=True,
                ):
                    flask_app = app_module.create_app()
                self.assertTrue(flask_app.config['SESSION_COOKIE_SECURE'])

        for falsy in ('false', '0', 'no'):
            with self.subTest(value=falsy):
                with patch.dict(
                    os.environ,
                    {'SECRET_KEY': 'prod-secret', 'SESSION_COOKIE_SECURE': falsy},
                    clear=True,
                ):
                    flask_app = app_module.create_app()
                self.assertFalse(flask_app.config['SESSION_COOKIE_SECURE'])

    def test_run_config_defaults_and_overrides(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                app_module.get_run_config(),
                {'debug': False, 'host': '0.0.0.0', 'port': 5000},
            )

        with patch.dict(
            os.environ,
            {'FLASK_DEBUG': '1', 'HOST': '127.0.0.1', 'PORT': '8080'},
            clear=True,
        ):
            self.assertEqual(
                app_module.get_run_config(),
                {'debug': True, 'host': '127.0.0.1', 'port': 8080},
            )

    def test_module_import_fails_closed_in_production_without_secret_key(self):
        clean_env = {
            'PATH': os.environ.get('PATH', ''),
            'SECRET_KEY': '',
            'FLASK_DEBUG': '0',
        }
        result = subprocess.run(
            [sys.executable, '-c', 'import app'],
            env=clean_env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RuntimeError', result.stderr)
        self.assertIn('SECRET_KEY', result.stderr)


if __name__ == '__main__':
    unittest.main()
