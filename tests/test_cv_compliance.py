"""Offline tests for CVEssentialsComplianceService rule-based evaluation and fallback (#49)."""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from flask import Flask

import data.database as database
from routes.dashboard_routes import dashboard_bp
from services.cv_essentials_compliance_service import CVEssentialsComplianceService


SAMPLE_CV_TEXT = """Jane Doe
jane.doe@example.com | +91 9876543210 | Bangalore, India
https://github.com/janedoe | https://linkedin.com/in/janedoe

Education
B.Tech in Computer Science, Example Institute of Technology
2020 - 2024

Skills
Python, SQL, Flask, Docker, Git, React, PostgreSQL

Experience
Software Developer Intern, Acme Corp
Jun 2023 - Aug 2023
- Developed REST APIs using Flask and PostgreSQL serving 10k daily requests.
- Implemented automated testing pipelines with Docker and Git.

Projects
Task Tracker Application
- Built a full-stack task management web application using Python, React, and SQL.

Certifications
AWS Certified Cloud Practitioner - Amazon Web Services (2024)
"""


def _build_dashboard_test_app():
    templates_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '..', 'templates')
    )
    app = Flask(__name__, template_folder=templates_dir)
    app.config.update(TESTING=True, SECRET_KEY='test-secret-key')
    app.register_blueprint(dashboard_bp, url_prefix='/dashboard')
    return app


class TestCVEssentialsCompliance(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, 'test_compliance.db')
        self._orig_db_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.db_path
        database.init_db()

        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO users (username, email, password_hash)
            VALUES (?, ?, ?)
            ''',
            ('janedoe', 'jane.doe@example.com', 'hashed'),
        )
        self.user_id = cursor.lastrowid
        cursor.execute(
            '''
            INSERT INTO cv_uploads (user_id, filename, original_filename, file_path, is_active)
            VALUES (?, ?, ?, ?, 1)
            ''',
            (self.user_id, 'jane_cv.pdf', 'Jane_Doe_CV.pdf', 'uploads/jane_cv.pdf'),
        )
        self.cv_id = cursor.lastrowid
        cursor.execute(
            '''
            INSERT INTO parsed_cv_data
            (cv_upload_id, raw_text, extracted_skills, experience_years, education_level,
             certifications, projects, tools_technologies, parsed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                self.cv_id,
                SAMPLE_CV_TEXT,
                json.dumps([{'skill_name': 'Python'}, {'skill_name': 'SQL'}]),
                1,
                'Bachelors',
                json.dumps([]),
                json.dumps([]),
                json.dumps(['Python', 'Flask']),
                '2027-01-01 10:00:00',
            ),
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        database.DATABASE_PATH = self._orig_db_path
        self.tmpdir.cleanup()

    def test_get_cv_data_returns_latest_parsed_row(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO parsed_cv_data
            (cv_upload_id, raw_text, extracted_skills, experience_years, education_level,
             certifications, projects, tools_technologies, parsed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                self.cv_id,
                'LATEST PARSED CV SNAPSHOT ' + SAMPLE_CV_TEXT,
                json.dumps([{'skill_name': 'Docker'}]),
                2,
                'Bachelors',
                json.dumps([]),
                json.dumps([]),
                json.dumps(['Docker']),
                '2027-01-01 12:00:00',
            ),
        )
        conn.commit()
        conn.close()

        service = CVEssentialsComplianceService()
        cv_data = service._get_cv_data(self.cv_id)
        self.assertIsNotNone(cv_data)
        self.assertTrue(cv_data['extracted_text'].startswith('LATEST PARSED CV SNAPSHOT'))

    def test_fallback_when_ai_unavailable_returns_nonzero_score_and_checklist(self):
        mock_ai = MagicMock()
        mock_ai.analyze_cv_compliance.return_value = {
            'ai_available': False,
            'overall_assessment': 'unavailable',
            'full_summary': '',
            'ats_readiness_score': None,
            'strengths': [],
            'critical_gaps': [],
            'checklist': [],
            'section_feedback': {},
            'ats_issues': [],
            'recommended_actions': [],
        }

        with patch(
            'services.cv_essentials_compliance_service.OpenRouterCVService',
            return_value=mock_ai,
        ):
            result = CVEssentialsComplianceService().evaluate_cv_compliance(self.cv_id)

        self.assertTrue(result['success'])
        compliance = result['compliance']
        self.assertGreater(compliance['final_score'], 0)
        self.assertEqual(compliance['final_score'], compliance['rule_based_score'])
        self.assertEqual(compliance['score_source'], 'rule_based')
        self.assertTrue(len(compliance['checklist']) > 0)
        self.assertTrue(len(compliance['section_scores']) == 6)

        ai = compliance['ai_analysis']
        self.assertFalse(ai['ai_available'])
        self.assertTrue(len(ai['checklist']) > 0)
        self.assertTrue(len(ai['strengths']) > 0)
        self.assertIn('experience', ai['section_feedback'])

    def test_fallback_when_ai_raises_exception(self):
        mock_ai = MagicMock()
        mock_ai.analyze_cv_compliance.side_effect = RuntimeError('API timeout')

        with patch(
            'services.cv_essentials_compliance_service.OpenRouterCVService',
            return_value=mock_ai,
        ):
            result = CVEssentialsComplianceService().evaluate_cv_compliance(self.cv_id)

        self.assertTrue(result['success'])
        compliance = result['compliance']
        self.assertGreater(compliance['final_score'], 0)
        self.assertEqual(compliance['score_source'], 'rule_based')
        self.assertFalse(compliance['ai_analysis']['ai_available'])

    def test_rule_based_context_passed_to_ai_service(self):
        mock_ai = MagicMock()
        mock_ai.analyze_cv_compliance.return_value = {
            'ai_available': True,
            'overall_assessment': 'Strong CV.',
            'full_summary': 'Solid technical alignment.',
            'ats_readiness_score': 88,
            'strengths': ['Clear structure'],
            'critical_gaps': [],
            'checklist': [],
            'section_feedback': {'summary': 'Good'},
            'ats_issues': [],
            'recommended_actions': [],
        }

        with patch(
            'services.cv_essentials_compliance_service.OpenRouterCVService',
            return_value=mock_ai,
        ):
            result = CVEssentialsComplianceService().evaluate_cv_compliance(self.cv_id)

        self.assertTrue(result['success'])
        compliance = result['compliance']
        self.assertEqual(compliance['final_score'], 88)
        self.assertEqual(compliance['score_source'], 'ai')
        self.assertGreater(compliance['rule_based_score'], 0)
        # Empty AI checklist should be backfilled with deterministic checklist
        self.assertTrue(len(compliance['ai_analysis']['checklist']) > 0)

        self.assertEqual(mock_ai.analyze_cv_compliance.call_count, 1)
        _, passed_context = mock_ai.analyze_cv_compliance.call_args.args
        self.assertEqual(passed_context['cv_filename'], 'Jane_Doe_CV.pdf')
        self.assertEqual(passed_context['rule_based_score'], compliance['rule_based_score'])
        self.assertIn('section_scores', passed_context)
        self.assertIn('missing_essentials', passed_context)
        self.assertIn('improvement_tips', passed_context)
        self.assertIn('section_details', passed_context)

    def test_missing_essentials_and_tips_populated_for_sparse_cv(self):
        sparse_text = (
            'Candidate Resume\n'
            'I am interested in software development opportunities and enjoy learning new tools daily.'
        )
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO parsed_cv_data
            (cv_upload_id, raw_text, extracted_skills, experience_years, education_level,
             certifications, projects, tools_technologies, parsed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                self.cv_id,
                sparse_text,
                json.dumps([]),
                0,
                'Not Specified',
                json.dumps([]),
                json.dumps([]),
                json.dumps([]),
                '2027-01-01 13:00:00',
            ),
        )
        conn.commit()
        conn.close()

        mock_ai = MagicMock()
        mock_ai.analyze_cv_compliance.return_value = {'ai_available': False}

        with patch(
            'services.cv_essentials_compliance_service.OpenRouterCVService',
            return_value=mock_ai,
        ):
            result = CVEssentialsComplianceService().evaluate_cv_compliance(self.cv_id)

        self.assertTrue(result['success'])
        compliance = result['compliance']
        self.assertTrue(len(compliance['missing_essentials']) > 0)
        self.assertTrue(len(compliance['improvement_tips']) > 0)
        self.assertTrue(len(compliance['ai_analysis']['recommended_actions']) > 0)
        self.assertEqual(
            compliance['ai_analysis']['critical_gaps'],
            compliance['missing_essentials'],
        )

    def test_dashboard_cv_compliance_endpoint_offline(self):
        app = _build_dashboard_test_app()
        client = app.test_client()
        with client.session_transaction() as sess:
            sess['user_id'] = self.user_id

        mock_ai = MagicMock()
        mock_ai.analyze_cv_compliance.return_value = {'ai_available': False}

        with patch(
            'services.cv_essentials_compliance_service.OpenRouterCVService',
            return_value=mock_ai,
        ):
            resp = client.get('/dashboard/cv-compliance')

        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload['success'])
        self.assertGreater(payload['compliance']['final_score'], 0)
        self.assertTrue(len(payload['compliance']['checklist']) > 0)


if __name__ == '__main__':
    unittest.main()
