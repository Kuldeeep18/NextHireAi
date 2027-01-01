import sqlite3
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from data import database


class HealthTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test db.sqlite'
        db_path = patch.object(database, 'DATABASE_PATH', str(self.path))
        db_path.start()
        self.addCleanup(db_path.stop)

        # Importing app initializes the database, so redirect it first.
        from app import app
        self.client = app.test_client()

    def test_healthy(self):
        sqlite3.connect(self.path).close()
        response = self.client.get('/api/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['status'], 'healthy')
        self.assertEqual(response.json['database'], 'connected')
        timestamp = datetime.fromisoformat(response.json['timestamp'])
        self.assertEqual(timestamp.utcoffset(), timedelta(0))

    def test_missing_database_is_not_recreated(self):
        self.path.unlink(missing_ok=True)
        response = self.client.get('/api/health')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json['status'], 'unhealthy')
        self.assertEqual(response.json['database'], 'unavailable')
        self.assertIn('timestamp', response.json)
        self.assertFalse(self.path.exists())
