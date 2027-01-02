
import json
import os
import tempfile
import unittest

import data.database as database
from services.analysis_service import AnalysisService


class TestAnalysisService(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, 'test_analysis.db')

        self.original_db_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.db_path
        database.init_db()

        conn = database.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            '''
            INSERT INTO users (username, email, password_hash)
            VALUES (?, ?, ?)
            ''',
            ('testuser', 'test@example.com', 'hashed'),
        )
        user_id = cursor.lastrowid

        cursor.execute(
            '''
            INSERT INTO cv_uploads
            (user_id, filename, original_filename, file_path, is_active)
            VALUES (?, ?, ?, ?, 1)
            ''',
            (user_id, 'test.pdf', 'Test_CV.pdf', 'uploads/test.pdf'),
        )
        self.cv_id = cursor.lastrowid

        self.raw_text = """Alex Example
Email: alex@example.com
Phone: 123-456-7890

PROFESSIONAL SUMMARY
Motivated software developer with practical experience in Python
programming, problem solving, and application development.

EXPERIENCE
Software Developer Intern
Worked on Python applications, debugging, testing, and development.
Contributed to improving application functionality and code quality.

EDUCATION
Bachelor of Technology in Computer Science
University education with coursework in programming and databases.

SKILLS
Python, SQL, Git, Problem Solving, Software Development

PROJECTS
Python Application
Developed a Python project involving data processing and testing.
"""

        cursor.execute(
            '''
            INSERT INTO parsed_cv_data
            (cv_upload_id, raw_text, extracted_skills, experience_years,
             education_level, certifications, projects, tools_technologies)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                self.cv_id,
                self.raw_text,
                json.dumps([
                    {
                        'skill_name': 'Python',
                        'confidence_score': 0.95
                    }
                ]),
                2,
                'Bachelors',
                json.dumps([]),
                json.dumps(['Python Application']),
                json.dumps(['Python']),
            ),
        )

        cursor.execute(
            '''
            INSERT INTO job_roles
            (role_name, role_category, experience_level, description)
            VALUES (?, ?, ?, ?)
            ''',
            (
                'Junior Python Developer',
                'Software Development',
                'Junior',
                'Entry-level Python developer role',
            ),
        )
        self.job_role_id = cursor.lastrowid

        cursor.execute(
            '''
            INSERT INTO skills_taxonomy (skill_name, category)
            VALUES (?, ?)
            ''',
            ('Python', 'Programming'),
        )
        skill_id = cursor.lastrowid

        cursor.execute(
            '''
            INSERT INTO job_role_skills
            (job_role_id, skill_id, importance_weight,
             proficiency_required, is_mandatory)
            VALUES (?, ?, ?, ?, ?)
            ''',
            (self.job_role_id, skill_id, 1.0, 'Intermediate', 1),
        )

        conn.commit()
        conn.close()

    def tearDown(self):
        database.DATABASE_PATH = self.original_db_path
        self.tmpdir.cleanup()

    def test_get_cv_data_returns_raw_text(self):
        service = AnalysisService()

        cv_data = service._get_cv_data(self.cv_id)

        self.assertIsNotNone(cv_data)
        self.assertEqual(cv_data['raw_text'], self.raw_text)

    def test_get_cv_data_normalizes_nullable_json_fields(self):
        conn = database.get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            '''
            UPDATE parsed_cv_data
            SET certifications = NULL,
                projects = NULL,
                tools_technologies = NULL
            WHERE cv_upload_id = ?
            ''',
            (self.cv_id,),
        )

        conn.commit()
        conn.close()

        service = AnalysisService()
        cv_data = service._get_cv_data(self.cv_id)

        self.assertEqual(cv_data['certifications'], [])
        self.assertEqual(cv_data['projects'], [])
        self.assertEqual(cv_data['tools_technologies'], [])

    def test_analyze_cv_for_job_role_uses_raw_text_for_ats_scores(self):
        service = AnalysisService()

        result = service.analyze_cv_for_job_role(
            self.cv_id,
            self.job_role_id,
        )

        self.assertTrue(result['success'], result.get('error'))

        score_components = result['ats_compatibility_score']['score_components']

        self.assertGreater(
            score_components['keyword_density'],
            0,
        )

        self.assertGreater(
            score_components['format_compatibility'],
            60,
        )


if __name__ == '__main__':
    unittest.main()
