"""Offline tests for read-only, role-specific career progression estimates (#79)."""

import json
import os
import tempfile
import unittest

from flask import Flask

import data.database as database
from routes.dashboard_routes import dashboard_bp


def _build_dashboard_app():
    templates_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '..', 'templates')
    )
    app = Flask(__name__, template_folder=templates_dir)
    app.config.update(TESTING=True, SECRET_KEY='test-secret-key')
    app.register_blueprint(dashboard_bp, url_prefix='/dashboard')
    return app


class TestDashboardCareerProgression(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, 'test_career_prog.db')
        self._orig_db_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.db_path
        database.init_db()

        conn = database.get_db_connection()
        cursor = conn.cursor()

        # Wipe default seeded roles/skills so fixtures are exact and deterministic.
        cursor.execute('DELETE FROM job_role_skills')
        cursor.execute('DELETE FROM job_roles')
        cursor.execute('DELETE FROM skills_taxonomy')

        skills = [
            ('Python', 'Programming', 'Backend', json.dumps(['py']), 1.0),
            ('PostgreSQL', 'Database', 'Relational', json.dumps(['postgres']), 1.0),
            ('Docker', 'DevOps', 'Containerization', json.dumps(['docker containers']), 0.9),
            ('React', 'Frontend', 'Framework', json.dumps(['reactjs']), 1.0),
            ('TypeScript', 'Programming', 'Frontend', json.dumps(['ts']), 0.9),
            ('Figma', 'Design', 'UI', json.dumps([]), 0.7),
            ('Excel', 'Analytics', 'Spreadsheets', json.dumps([]), 0.6),
            ('Photoshop', 'Design', 'Graphics', json.dumps([]), 0.5),
            ('Kubernetes', 'DevOps', 'Orchestration', json.dumps(['k8s']), 1.0),
        ]
        skill_ids = {}
        for name, cat, sub, syn, weight in skills:
            cursor.execute(
                '''
                INSERT INTO skills_taxonomy (skill_name, category, subcategory, synonyms, weight)
                VALUES (?, ?, ?, ?, ?)
                ''',
                (name, cat, sub, syn, weight),
            )
            skill_ids[name] = cursor.lastrowid

        roles = [
            ('Backend Developer', 'Software Development', 'Mid', 'Backend APIs'),
            ('Frontend Developer', 'Software Development', 'Mid', 'UI dev'),
            ('Unseeded Mid Role', 'Operations', 'Mid', 'No requirements seeded'),
            ('Senior Backend Engineer', 'Software Development', 'Senior', 'Senior backend'),
            ('Lead Architect', 'Infrastructure', 'Lead', 'Lead architecture'),
            ('Principal Engineer', 'Infrastructure', 'Principal', 'Principal IC'),
        ]
        role_ids = {}
        for name, cat, level, desc in roles:
            cursor.execute(
                '''
                INSERT INTO job_roles (role_name, role_category, experience_level, description)
                VALUES (?, ?, ?, ?)
                ''',
                (name, cat, level, desc),
            )
            role_ids[name] = cursor.lastrowid

        # Backend Developer (Mid): Python (1.0, mandatory), PostgreSQL (1.0), Docker (0.5)
        cursor.executemany(
            '''
            INSERT INTO job_role_skills (job_role_id, skill_id, importance_weight, is_mandatory)
            VALUES (?, ?, ?, ?)
            ''',
            [
                (role_ids['Backend Developer'], skill_ids['Python'], 1.0, 1),
                (role_ids['Backend Developer'], skill_ids['PostgreSQL'], 1.0, 0),
                (role_ids['Backend Developer'], skill_ids['Docker'], 0.5, 0),
                (role_ids['Frontend Developer'], skill_ids['React'], 1.0, 1),
                (role_ids['Frontend Developer'], skill_ids['TypeScript'], 1.0, 0),
                (role_ids['Senior Backend Engineer'], skill_ids['Python'], 1.0, 1),
                (role_ids['Senior Backend Engineer'], skill_ids['Kubernetes'], 1.0, 1),
            ],
        )
        # Note: Unseeded Mid Role, Lead Architect, and Principal Engineer have NO requirements.

        conn.commit()
        conn.close()

        self.app = _build_dashboard_app()
        self.client = self.app.test_client()

    def tearDown(self):
        database.DATABASE_PATH = self._orig_db_path
        self.tmpdir.cleanup()

    def _create_user_with_cv(self, username, experience_years, skills, parsed_at='2027-01-02 10:00:00'):
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
            (username, f'{username}@example.com', 'hashed'),
        )
        user_id = cursor.lastrowid
        cursor.execute(
            '''
            INSERT INTO cv_uploads (user_id, filename, original_filename, file_path, is_active)
            VALUES (?, ?, ?, ?, 1)
            ''',
            (user_id, f'{username}.pdf', f'{username}.pdf', f'uploads/{username}.pdf'),
        )
        cv_id = cursor.lastrowid
        skill_payload = [{'skill_name': s} for s in skills]
        cursor.execute(
            '''
            INSERT INTO parsed_cv_data
            (cv_upload_id, raw_text, extracted_skills, experience_years, education_level,
             certifications, projects, tools_technologies, parsed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                cv_id,
                'Synthetic CV text',
                json.dumps(skill_payload),
                experience_years,
                'Bachelors',
                json.dumps([]),
                json.dumps([]),
                json.dumps(skills),
                parsed_at,
            ),
        )
        conn.commit()
        conn.close()
        return user_id, cv_id

    def _fetch_progression(self, user_id):
        with self.client.session_transaction() as sess:
            sess['user_id'] = user_id
        return self.client.get('/dashboard/career-progression-data')

    def test_equal_skill_count_scores_differ_by_role_relevance_and_synonyms(self):
        # Both users have exactly 3 skills.
        user_backend, _ = self._create_user_with_cv(
            'backend_u', experience_years=3, skills=['Python', 'postgres', 'Docker']
        )
        user_unrelated, _ = self._create_user_with_cv(
            'unrelated_u', experience_years=3, skills=['Figma', 'Excel', 'Photoshop']
        )

        resp_a = self._fetch_progression(user_backend)
        resp_b = self._fetch_progression(user_unrelated)
        self.assertEqual(resp_a.status_code, 200)
        self.assertEqual(resp_b.status_code, 200)

        opps_a = {r['role_name']: r for r in resp_a.get_json()['career_progression']['current_level_opportunities']}
        opps_b = {r['role_name']: r for r in resp_b.get_json()['career_progression']['current_level_opportunities']}

        self.assertEqual(opps_a['Backend Developer']['estimated_readiness'], 100)
        self.assertEqual(opps_a['Backend Developer']['matched_skills_count'], 3)
        self.assertEqual(opps_a['Backend Developer']['mandatory_skills_met'], 1)
        self.assertEqual(opps_a['Frontend Developer']['estimated_readiness'], 0)

        self.assertEqual(opps_b['Backend Developer']['estimated_readiness'], 0)
        self.assertIn('Missing mandatory skills', opps_b['Backend Developer']['recommendation'])

        # Next-level target uses actual Senior Backend Engineer requirements (Python + Kubernetes)
        next_a = {r['role_name']: r for r in resp_a.get_json()['career_progression']['next_level_targets']}
        self.assertEqual(next_a['Senior Backend Engineer']['estimated_readiness'], 50)
        self.assertEqual(next_a['Senior Backend Engineer']['missing_skills'], ['Kubernetes'])
        self.assertEqual(resp_a.get_json()['career_progression']['next_level']['skill_gap_estimate'], 1)

    def test_missing_role_requirements_report_explicit_unavailable_state(self):
        user_id, _ = self._create_user_with_cv(
            'unseeded_u', experience_years=3, skills=['Python', 'React', 'Docker']
        )
        resp = self._fetch_progression(user_id)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()['career_progression']

        opps = {r['role_name']: r for r in data['current_level_opportunities']}
        unseeded = opps['Unseeded Mid Role']
        self.assertFalse(unseeded['readiness_available'])
        self.assertIsNone(unseeded['estimated_readiness'])
        self.assertIsNone(unseeded['skill_coverage_percentage'])
        self.assertIn('unavailable', unseeded['recommendation'].lower())

        # At age 5 (Senior -> Lead), Lead Architect has no seeded requirements -> gap is None
        senior_u, _ = self._create_user_with_cv(
            'senior_unseeded', experience_years=5, skills=['Python', 'Docker']
        )
        resp_s = self._fetch_progression(senior_u)
        data_s = resp_s.get_json()['career_progression']
        self.assertIsNone(data_s['next_level']['skill_gap_estimate'])
        lead_target = {r['role_name']: r for r in data_s['next_level_targets']}['Lead Architect']
        self.assertFalse(lead_target['readiness_available'])
        self.assertIsNone(lead_target['estimated_readiness'])

    def test_boundary_experience_years_use_consistent_thresholds(self):
        expected_cases = [
            (0, 'Junior', 'Mid', 2),
            (1, 'Junior', 'Mid', 1),
            (2, 'Mid', 'Senior', 3),
            (4, 'Mid', 'Senior', 1),
            (5, 'Senior', 'Lead', 3),
            (7, 'Senior', 'Lead', 1),
            (8, 'Lead', 'Principal', 2),
            (9, 'Lead', 'Principal', 1),
            (10, 'Principal', None, 0),
            (12, 'Principal', None, 0),
        ]
        for idx, (years, exp_cur, exp_next, exp_req) in enumerate(expected_cases):
            with self.subTest(years=years):
                uid, _ = self._create_user_with_cv(f'bound_{idx}', years, ['Python'])
                resp = self._fetch_progression(uid)
                self.assertEqual(resp.status_code, 200)
                prog = resp.get_json()['career_progression']
                self.assertEqual(prog['current_status']['level'], exp_cur)
                self.assertEqual(prog['next_level']['level'], exp_next)
                self.assertEqual(prog['next_level']['years_required'], exp_req)
                for target in prog['next_level_targets']:
                    self.assertEqual(target['years_to_readiness'], exp_req)

    def test_endpoint_is_read_only_and_owner_scoped(self):
        uid_with_cv, cv_id = self._create_user_with_cv('owner_u', 3, ['Python'])
        # Insert a newer parsed row for the same CV to verify latest snapshot is picked.
        conn = database.get_db_connection()
        conn.execute(
            '''
            INSERT INTO parsed_cv_data
            (cv_upload_id, raw_text, extracted_skills, experience_years, education_level,
             certifications, projects, tools_technologies, parsed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                cv_id,
                'Updated CV',
                json.dumps([{'skill_name': 'Python'}, {'skill_name': 'PostgreSQL'}, {'skill_name': 'Docker'}]),
                3,
                'Bachelors',
                json.dumps([]),
                json.dumps([]),
                json.dumps([]),
                '2027-01-02 12:00:00',
            ),
        )
        # Second user without any CV
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
            ('no_cv_u', 'no_cv_u@example.com', 'hashed'),
        )
        uid_no_cv = cursor.lastrowid
        before_count = conn.execute('SELECT COUNT(*) FROM cv_analysis_results').fetchone()[0]
        conn.commit()
        conn.close()

        resp = self._fetch_progression(uid_with_cv)
        self.assertEqual(resp.status_code, 200)
        opps = {r['role_name']: r for r in resp.get_json()['career_progression']['current_level_opportunities']}
        self.assertEqual(opps['Backend Developer']['estimated_readiness'], 100)

        # Confirm zero analysis history rows were written.
        conn = database.get_db_connection()
        after_count = conn.execute('SELECT COUNT(*) FROM cv_analysis_results').fetchone()[0]
        conn.close()
        self.assertEqual(before_count, after_count)

        # Other user without CV cannot read owner_u's CV.
        resp_other = self._fetch_progression(uid_no_cv)
        self.assertEqual(resp_other.status_code, 404)


if __name__ == '__main__':
    unittest.main()
