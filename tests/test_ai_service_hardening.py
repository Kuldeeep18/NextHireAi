"""Offline regression tests for AI JSON normalization, retry sleep, and Gemini maxOutputTokens (#50)."""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from flask import Flask

import data.database as database
from routes.cv_routes import cv_bp
from services.cv_parser_service import CVParserService
from services.interview_agent_service import InterviewAgentService
from services.openrouter_cv_service import OpenRouterCVService


def _build_cv_test_app():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='test-secret-key')
    app.register_blueprint(cv_bp, url_prefix='/cv')
    return app


class TestOpenRouterHardening(unittest.TestCase):
    def _make_service(self):
        service = OpenRouterCVService()
        service.api_key = 'test-key'
        service.backup_api_key = None
        service.github_models_token = None
        service.gemini_api_key = None
        return service

    def test_retry_does_not_sleep_after_final_429_attempt(self):
        service = self._make_service()
        rate_limit_resp = MagicMock(status_code=429, ok=False, text='Too Many Requests')

        with patch('services.openrouter_cv_service.requests.post', return_value=rate_limit_resp), patch(
            'services.openrouter_cv_service.time.sleep'
        ) as mock_sleep:
            with self.assertRaises(Exception) as ctx:
                service._request_with_credentials('test-key', 'test-model', 'hello', max_tokens=200)

        self.assertIn('429', str(ctx.exception))
        # max_retries is 2: sleep once after attempt 0 (2s), not after final attempt 1.
        mock_sleep.assert_called_once_with(2)

    def test_gemini_request_forwards_max_output_tokens(self):
        service = self._make_service()
        service.api_key = None
        service.gemini_api_key = 'test-gemini-key'
        service.gemini_model = 'gemini-2.0-flash-lite'

        ok_resp = MagicMock(ok=True, status_code=200)
        ok_resp.json.return_value = {
            'candidates': [{'content': {'parts': [{'text': '{"ok": true}'}]}}]
        }

        with patch('services.openrouter_cv_service.requests.post', return_value=ok_resp) as mock_post:
            result = service._call_openrouter('prompt text', max_tokens=1500)

        self.assertEqual(result, '{"ok": true}')
        sent_payload = mock_post.call_args.kwargs['json']
        self.assertEqual(sent_payload['generationConfig']['maxOutputTokens'], 1500)

    def test_gemini_omits_max_output_tokens_for_invalid_values(self):
        service = self._make_service()
        service.gemini_api_key = 'test-gemini-key'

        ok_resp = MagicMock(ok=True, status_code=200)
        ok_resp.json.return_value = {
            'candidates': [{'content': {'parts': [{'text': '{}'}]}}]
        }

        with patch('services.openrouter_cv_service.requests.post', return_value=ok_resp) as mock_post:
            service._request_with_gemini('prompt', max_tokens=True)

        sent_payload = mock_post.call_args.kwargs['json']
        self.assertNotIn('maxOutputTokens', sent_payload['generationConfig'])

    def test_parse_cv_with_ai_normalizes_malformed_and_partial_payload(self):
        service = self._make_service()
        malformed = {
            'extracted_skills': [
                'Python',
                '   ',
                None,
                123,
                {
                    'skill_name': ' SQL ',
                    'category': '',
                    'subcategory': None,
                    'confidence_score': 'not-a-float',
                    'match_count': 'many',
                    'weight': 9.9,
                },
                {'name': 'Docker', 'confidence_score': 2.5, 'match_count': 0, 'weight': 0.1},
                {'skill_name': ''},
            ],
            'experience_years': '3.5',
            'education_level': 'bachelors',
            'certifications': None,
            'projects': [f'Project {i}' for i in range(15)] + [None, '   '],
            'tools_technologies': 'not-a-list',
        }

        with patch.object(service, '_call_openrouter', return_value=json.dumps(malformed)):
            result = service.parse_cv_with_ai('Experienced software engineer CV text')

        self.assertTrue(result['success'])
        self.assertEqual(result['skill_count'], 3)
        self.assertEqual(result['experience_years'], 3.5)
        self.assertEqual(result['education_level'], 'Bachelors')
        self.assertEqual(result['certifications'], [])
        self.assertEqual(len(result['projects']), 10)
        self.assertEqual(result['tools_technologies'], [])

        by_name = {s['skill_name']: s for s in result['extracted_skills']}
        self.assertEqual(by_name['Python']['category'], 'Technical Skills')
        self.assertEqual(by_name['SQL']['confidence_score'], 0.7)
        self.assertEqual(by_name['SQL']['match_count'], 1)
        self.assertEqual(by_name['SQL']['weight'], 1.0)
        self.assertEqual(by_name['Docker']['confidence_score'], 1.0)
        self.assertEqual(by_name['Docker']['match_count'], 1)
        self.assertEqual(by_name['Docker']['weight'], 0.5)

    def test_parse_cv_with_ai_handles_bad_numbers_none_lists_and_non_dict(self):
        service = self._make_service()

        # Boolean / negative / string experience_years and None projects
        payload = {
            'extracted_skills': 'Python, SQL',
            'experience_years': True,
            'education_level': 'Alien Degree',
            'certifications': [None, 'AWS SAA', ''],
            'projects': None,
            'tools_technologies': ['Git', None, 42],
        }
        with patch.object(service, '_call_openrouter', return_value=json.dumps(payload)):
            result = service.parse_cv_with_ai('raw cv')

        self.assertTrue(result['success'])
        self.assertEqual(result['extracted_skills'], [])
        self.assertEqual(result['skill_count'], 0)
        self.assertEqual(result['experience_years'], 0)
        self.assertEqual(result['education_level'], 'Not Specified')
        self.assertEqual(result['certifications'], ['AWS SAA'])
        self.assertEqual(result['projects'], [])
        self.assertEqual(result['tools_technologies'], ['Git', '42'])

        # Non-dict JSON containing string "extracted_skills" must fail safely
        with patch.object(service, '_call_openrouter', return_value='["extracted_skills"]'):
            bad = service.parse_cv_with_ai('raw cv')
        self.assertFalse(bad['success'])

    def test_experience_years_bounds_and_overflow_handling(self):
        service = self._make_service()
        cases = [
            (85, 50),
            (1e30, 50),
            (-5, 0),
            (10 ** 400, 0),
            ('9' * 400, 0),
            (float('inf'), 0),
            (float('nan'), 0),
            ('12.5', 12.5),
            ('4', 4),
        ]
        for raw_exp, expected in cases:
            with self.subTest(raw_exp=type(raw_exp).__name__):
                parsed_dict = {
                    'extracted_skills': [{'skill_name': 'Python', 'match_count': 10 ** 400}],
                    'experience_years': raw_exp,
                    'education_level': 'Bachelors',
                    'certifications': [],
                    'projects': [],
                    'tools_technologies': [],
                }
                with patch.object(service, '_call_openrouter', return_value='{}'), patch.object(
                    service, '_parse_json_response', return_value=parsed_dict
                ):
                    result = service.parse_cv_with_ai('Experienced engineer CV text')
                self.assertTrue(result['success'])
                self.assertEqual(result['experience_years'], expected)
                self.assertEqual(result['extracted_skills'][0]['match_count'], 1)

    def test_parse_cv_persists_normalized_experience_years_to_sqlite(self):
        tmpdir = tempfile.TemporaryDirectory()
        orig_db_path = database.DATABASE_PATH
        try:
            database.DATABASE_PATH = os.path.join(tmpdir.name, 'test_persist.db')
            database.init_db()

            conn = database.get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
                ('persist_user', 'persist@example.com', 'hashed'),
            )
            user_id = cursor.lastrowid
            cursor.execute(
                '''
                INSERT INTO cv_uploads (user_id, filename, original_filename, file_path, is_active)
                VALUES (?, ?, ?, ?, 1)
                ''',
                (user_id, 'cv.pdf', 'cv.pdf', 'uploads/cv.pdf'),
            )
            cv_id = cursor.lastrowid
            conn.commit()
            conn.close()

            parser = CVParserService()
            parser.ai_service = self._make_service()
            long_cv_text = 'Senior Python Engineer with extensive backend systems experience. ' * 5

            for raw_exp, expected in ((1e30, 50), (10 ** 400, 0)):
                with self.subTest(raw_exp=type(raw_exp).__name__):
                    llm_payload = {
                        'extracted_skills': ['Python', {'skill_name': 'SQL'}],
                        'experience_years': raw_exp,
                        'education_level': 'Masters',
                        'certifications': ['AWS SAA'],
                        'projects': ['API Platform'],
                        'tools_technologies': ['Docker'],
                    }
                    with patch.object(parser, 'extract_text_from_file', return_value=long_cv_text), patch.object(
                        parser.ai_service, '_call_openrouter', return_value='{}'
                    ), patch.object(
                        parser.ai_service, '_parse_json_response', return_value=llm_payload
                    ):
                        parse_result = parser.parse_cv('fake.pdf', cv_id)

                    self.assertTrue(parse_result['success'])
                    self.assertEqual(parse_result['experience_years'], expected)

                    # Delete older parsed row after reading to confirm each write round-trips cleanly.
                    stored = parser.get_parsed_cv_data(cv_id)
                    self.assertIsNotNone(stored)
                    self.assertEqual(stored['experience_years'], expected)
                    self.assertEqual(len(stored['extracted_skills']), 2)
                    conn = database.get_db_connection()
                    conn.execute('DELETE FROM parsed_cv_data WHERE cv_upload_id = ?', (cv_id,))
                    conn.commit()
                    conn.close()
        finally:
            database.DATABASE_PATH = orig_db_path
            tmpdir.cleanup()


class TestCVAiGenerateValidation(unittest.TestCase):
    def setUp(self):
        self.app = _build_cv_test_app()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['user_id'] = 1

    def test_invalid_request_bodies_return_400(self):
        resp = self.client.post('/cv/ai-generate', data='not json', content_type='application/json')
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post('/cv/ai-generate', json=['list-body'])
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post('/cv/ai-generate', json={'section': 'summary', 'context': 'bad'})
        self.assertEqual(resp.status_code, 400)

    def test_malformed_ai_responses_return_500(self):
        cases = [
            ('summary', '["not-a-dict"]'),
            ('summary', '{"summary": ["wrong-type"]}'),
            ('summary', '{"summary": "   "}'),
            ('experience', '{"bullets": "not-a-list"}'),
            ('education', '{"bullets": [null, 123, "   "]}'),
            ('skills', '{"skills": null}'),
            ('custom', '{"text": 99}'),
        ]
        for section, raw_response in cases:
            with self.subTest(section=section, raw_response=raw_response):
                mock_service = MagicMock()
                mock_service._call_openrouter.return_value = raw_response
                mock_service._parse_json_response.return_value = json.loads(raw_response)

                with patch(
                    'services.openrouter_cv_service.OpenRouterCVService',
                    return_value=mock_service,
                ):
                    resp = self.client.post('/cv/ai-generate', json={'section': section, 'context': {}})

                self.assertEqual(resp.status_code, 500)
                self.assertFalse(resp.get_json()['success'])

    def test_valid_and_mixed_list_responses_are_normalized(self):
        mock_service = MagicMock()
        mock_service._call_openrouter.return_value = '{}'
        mock_service._parse_json_response.return_value = {
            'bullets': [' Built APIs ', None, 123, '   ', 'Improved latency']
        }

        with patch('services.openrouter_cv_service.OpenRouterCVService', return_value=mock_service):
            resp = self.client.post('/cv/ai-generate', json={'section': 'experience', 'context': {}})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.get_json()['data'],
            {'bullets': ['Built APIs', 'Improved latency']},
        )

        mock_service._parse_json_response.return_value = {'summary': '  Senior engineer.  '}
        with patch('services.openrouter_cv_service.OpenRouterCVService', return_value=mock_service):
            resp = self.client.post('/cv/ai-generate', json={'section': 'summary', 'context': {}})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['data'], {'summary': 'Senior engineer.'})


class TestInterviewReportHardening(unittest.TestCase):
    def setUp(self):
        self.agent = InterviewAgentService()
        self.session_data = {
            'role': 'Backend Engineer',
            'level': 'Mid-Level',
            'turns': [
                {'question': 'Q1', 'answer': 'A1', 'evaluation': {'score': 8}},
                {'question': 'Q2', 'answer': 'A2', 'evaluation': None},
                {'question': 'Q3', 'answer': 'A3', 'evaluation': {'score': 'bad'}},
            ],
        }

    def test_normalizes_malformed_and_partial_report_payload(self):
        malformed = {
            'overall_score': '150',
            'hiring_recommendation': 'Maybe Later',
            'summary': '   ',
            'category_scores': {
                'technical': '92',
                'problem_solving': 'bad',
                'communication': True,
                'experience': -5,
            },
            'key_strengths': [' Strong SQL ', None, 42, '   '],
            'improvement_areas': 'not-a-list',
            'next_steps': [],
        }

        with patch.object(self.agent.ai, '_call_openrouter', return_value=json.dumps(malformed)), patch.object(
            self.agent.ai, '_parse_json_response', return_value=malformed
        ):
            report = self.agent._generate_report(self.session_data)

        self.assertEqual(report['overall_score'], 100)
        self.assertEqual(report['hiring_recommendation'], 'Hire')
        self.assertTrue(len(report['summary']) > 0)
        self.assertEqual(report['category_scores']['technical'], 92)
        self.assertEqual(report['category_scores']['experience'], 0)
        self.assertIsInstance(report['category_scores']['problem_solving'], int)
        self.assertIsInstance(report['category_scores']['communication'], int)
        self.assertEqual(report['key_strengths'], ['Strong SQL'])
        self.assertTrue(len(report['improvement_areas']) > 0)
        self.assertTrue(len(report['next_steps']) > 0)

    def test_falls_back_safely_on_non_dict_and_corrupted_turns(self):
        with patch.object(self.agent.ai, '_call_openrouter', return_value='["oops"]'), patch.object(
            self.agent.ai, '_parse_json_response', return_value=['oops']
        ):
            report = self.agent._generate_report(self.session_data)

        # Only turn 1 had valid numeric score 8 -> avg = round((8+0+0)/3 * 10) = 27
        self.assertEqual(report['overall_score'], 27)
        self.assertEqual(report['hiring_recommendation'], 'Hold')
        self.assertIn('technical', report['category_scores'])

    def test_coerce_bounded_int_handles_numeric_overflow(self):
        self.assertEqual(InterviewAgentService._coerce_bounded_int(10 ** 400, default=42, min_val=0, max_val=100), 42)
        self.assertEqual(InterviewAgentService._coerce_bounded_int(1e30, default=42, min_val=0, max_val=100), 100)
        self.assertEqual(InterviewAgentService._coerce_bounded_int('9' * 400, default=42, min_val=0, max_val=100), 42)


if __name__ == '__main__':
    unittest.main()
