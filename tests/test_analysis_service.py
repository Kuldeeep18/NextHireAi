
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

        self.raw_text = 'This is the original extracted CV text.'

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
                json.dumps(['Python']),
                2,
                'Bachelors',
                json.dumps([]),
                json.dumps([]),
                json.dumps(['Python']),
            ),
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


if __name__ == '__main__':
    unittest.main()
