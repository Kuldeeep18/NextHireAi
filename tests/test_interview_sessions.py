import json
import sqlite3
import threading
import time
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from flask import Flask

from data import database
from routes import interview_prep_routes
from services import interview_agent_service
from services.interview_agent_service import InterviewAgentService
from services.openrouter_cv_service import OpenRouterCVService

NOT_FOUND = (404, {'success': False, 'status': 404, 'error': 'Session not found'})


class InterviewSessionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.patch(database, 'DATABASE_PATH', str(Path(folder.name) / 'test.db'))
        database.init_db()
        self.execute('''
            INSERT INTO users (id, username, email)
            VALUES (1, 'anna', 'anna@example.com'), (2, 'ben', 'ben@example.com')
        ''')

        # Without a provider the service uses its own questions, scores and replies.
        self.provider = self.patch(OpenRouterCVService, '_call_openrouter', side_effect=RuntimeError('offline'))

        # Only the blueprint, because the whole app would write to flask_session/.
        self.app = Flask(__name__)
        self.app.secret_key = 'test'
        self.app.config['RATE_LIMIT_ENABLED'] = False
        self.app.register_blueprint(interview_prep_routes.interview_prep_bp, url_prefix='/interview-prep')
        self.anna = self.login(1)
        self.ben = self.login(2)

    def patch(self, target, name, *args, **kwargs):
        patcher = patch.object(target, name, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def login(self, user_id):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = user_id
        return client

    def post(self, client, action, **body):
        response = client.post(f'/interview-prep/live/{action}', json=body)
        return response.status_code, response.get_json()

    def start(self, client, **body):
        status, result = self.post(client, 'start', **{'role': 'Backend Developer', 'max_questions': 3, **body})
        self.assertEqual(status, 200)
        return result['session_id']

    def execute(self, sql, values=()):
        with closing(database.get_db_connection()) as conn, conn:
            return conn.execute(sql, values).fetchall()

    def state(self, session_id):
        rows = self.execute('SELECT state FROM interview_sessions WHERE session_id = ?', (session_id,))
        return json.loads(rows[0]['state'])

    def stored_ids(self):
        return {row['session_id'] for row in self.execute('SELECT session_id FROM interview_sessions')}

    def last_used(self, session_id, hours_ago):
        self.execute(
            "UPDATE interview_sessions SET updated_at = datetime('now', ?) WHERE session_id = ?",
            (f'-{hours_ago} hours', session_id)
        )

    def assert_not_found(self, client, session_id):
        for action, body in (('answer', {'answer': 'text'}), ('interact', {'message': 'a hint'}), ('finish', {})):
            with self.subTest(action=action, session_id=session_id):
                self.assertEqual(self.post(client, action, session_id=session_id, **body), NOT_FOUND)

    def test_login_is_required(self):
        visitor = self.app.test_client()
        session_id = self.start(self.anna)
        for action in ('start', 'answer', 'interact', 'finish'):
            self.assertEqual(self.post(visitor, action, session_id=session_id)[0], 401)

    def test_complete_interview(self):
        session_id = self.start(self.anna)
        questions = self.state(session_id)['questions']
        for number in (1, 2, 3):
            status, result = self.post(self.anna, 'answer', session_id=session_id, answer=f'answer {number}')
            self.assertEqual((status, result['is_complete']), (200, number == 3))

        # It cannot be changed any more, but the owner can still read it.
        status, result = self.post(self.anna, 'answer', session_id=session_id, answer='one more')
        self.assertEqual((status, result['error']), (400, 'Session is already completed'))
        for _ in range(2):
            status, result = self.post(self.anna, 'finish', session_id=session_id)
            self.assertEqual((status, result['report']['overall_score']), (200, 60))
            self.assertEqual([turn['question'] for turn in result['turns']], questions)
            self.assertIn('A3: answer 3', result['transcript'])

    def test_other_user_gets_the_same_404_as_for_an_unknown_id(self):
        session_id = self.start(self.anna)
        self.post(self.anna, 'answer', session_id=session_id, answer='private')
        before = self.execute('SELECT * FROM interview_sessions')

        self.assert_not_found(self.ben, session_id)
        self.assert_not_found(self.ben, '0' * 32)

        self.assertEqual(self.execute('SELECT * FROM interview_sessions'), before)
        self.assertEqual(self.post(self.anna, 'answer', session_id=session_id, answer='goes on')[0], 200)

    def test_unusable_ids(self):
        self.start(self.anna)
        for session_id in (None, '', 7, 10 ** 30, True, ['a'], {'a': 1}, '\u00e4', '\ud800', "' OR 1=1 --"):
            self.assert_not_found(self.anna, session_id)

    def test_every_request_can_go_to_another_worker(self):
        def worker():
            return patch.object(interview_prep_routes, 'interview_agent', InterviewAgentService())

        with worker():
            session_id = self.start(self.anna)
        for number in (1, 2, 3):
            with worker():
                status, _ = self.post(self.anna, 'answer', session_id=session_id, answer=f'answer {number}')
                self.assertEqual(status, 200)
        with worker():
            status, result = self.post(self.anna, 'finish', session_id=session_id)
        self.assertEqual((status, len(result['turns'])), (200, 3))

    def test_state_comes_back_unchanged(self):
        plan = {'opening': 'Hi', 'questions': ['q1', 'q2', 'q3'], 'rubric': [{'dimension': 'Depth', 'weight': 30}]}
        evaluation = {
            'score': 7, 'feedback': 'Tr\u00e8s bien \U0001f44d', 'strengths': ['a', 2.5, None], 'improvements': [],
            'should_follow_up': True, 'follow_up_question': 'Why?', 'competency': 'General',
            'extra': {'1': [True, {'nested': []}]}
        }
        self.provider.side_effect = [json.dumps(plan), json.dumps(evaluation), json.dumps(evaluation), RuntimeError]

        session_id = self.start(self.anna)
        self.assertEqual(self.state(session_id)['rubric'], plan['rubric'])
        half_an_emoji = 'cut off \ud83d'
        _, first = self.post(self.anna, 'answer', session_id=session_id, answer=half_an_emoji)
        self.assertEqual((first['next_question'], first['is_follow_up']), ('Why?', True))
        # There is one follow-up per question, so this one leads to the next question.
        _, second = self.post(self.anna, 'answer', session_id=session_id, answer='because')
        self.assertEqual((second['next_question'], second['is_follow_up']), ('q2', False))

        _, result = self.post(self.anna, 'finish', session_id=session_id)
        self.assertEqual(
            [(turn['question'], turn['answer'], turn['evaluation']) for turn in result['turns']],
            [('q1', half_an_emoji, evaluation), ('Why?', 'because', evaluation)]
        )

    def test_two_answers_at_once(self):
        session_id = self.start(self.anna)
        questions = self.state(session_id)['questions']
        both_evaluating = threading.Barrier(2, timeout=10)
        evaluate, add_turn = InterviewAgentService._evaluate_answer, InterviewAgentService._add_turn
        results = {}

        def evaluate_together(service, **kwargs):
            both_evaluating.wait()
            return evaluate(service, **kwargs)

        def add_turn_slowly(service, *args):
            time.sleep(0.1)  # without the lock the other answer gets in between
            return add_turn(service, *args)

        def answer(text):
            results[text] = self.post(self.login(1), 'answer', session_id=session_id, answer=text)

        with patch.object(InterviewAgentService, '_evaluate_answer', evaluate_together), \
                patch.object(InterviewAgentService, '_add_turn', add_turn_slowly):
            threads = [threading.Thread(target=answer, args=(text,)) for text in ('one', 'two')]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        saved, refused = sorted(results, key=lambda text: results[text][0])
        self.assertEqual((results[saved][0], results[saved][1]['next_question']), (200, questions[1]))
        self.assertEqual((results[refused][0], results[refused][1]['current_question']), (409, questions[1]))
        self.assertIn('not saved', results[refused][1]['error'])

        # The refused answer can be sent again, and no question is skipped.
        self.assertEqual(self.post(self.anna, 'answer', session_id=session_id, answer=refused)[0], 200)
        turns = [(turn['question'], turn['answer']) for turn in self.state(session_id)['turns']]
        self.assertEqual(turns, [(questions[0], saved), (questions[1], refused)])

    def answer_while(self, session_id, action, **body):
        """Send an answer and, while it is being evaluated, another request for the same session."""
        evaluate = InterviewAgentService._evaluate_answer
        meanwhile = []

        def evaluate_later(service, **kwargs):
            meanwhile.append(self.post(self.login(1), action, session_id=session_id, **body))
            return evaluate(service, **kwargs)

        with patch.object(InterviewAgentService, '_evaluate_answer', evaluate_later):
            return self.post(self.anna, 'answer', session_id=session_id, answer='an answer'), meanwhile[0]

    def test_chat_during_an_evaluation(self):
        session_id = self.start(self.anna)
        answer, chat = self.answer_while(session_id, 'interact', message='how much time is left?')
        self.assertEqual((answer[0], chat[0]), (200, 200))
        state = self.state(session_id)
        self.assertEqual([turn['answer'] for turn in state['turns']], ['an answer'])
        self.assertEqual([entry['candidate_message'] for entry in state['interactions']], ['how much time is left?'])

    def test_finish_during_an_evaluation(self):
        session_id = self.start(self.anna)
        answer, finish = self.answer_while(session_id, 'finish')
        self.assertEqual((answer[0], finish[0], finish[1]['turns']), (409, 200, []))
        self.assertEqual(self.state(session_id)['turns'], [])
        self.assertEqual(self.post(self.anna, 'answer', session_id=session_id, answer='too late')[0], 400)

    def test_database_is_not_locked_while_a_provider_answers(self):
        unlocked = []

        def provider(*args, **kwargs):
            with closing(sqlite3.connect(database.DATABASE_PATH, timeout=0)) as conn:
                conn.execute('BEGIN EXCLUSIVE')
            unlocked.append(True)
            raise RuntimeError('offline')

        self.provider.side_effect = provider
        session_id = self.start(self.anna)
        self.post(self.anna, 'answer', session_id=session_id, answer='text')
        self.post(self.anna, 'interact', session_id=session_id, message='a hint')
        self.post(self.anna, 'finish', session_id=session_id)
        self.assertEqual(len(unlocked), 4)

    def test_expired_session(self):
        old, recent = self.start(self.anna), self.start(self.anna)
        self.last_used(old, hours_ago=25)
        self.last_used(recent, hours_ago=23)
        self.assert_not_found(self.anna, old)
        self.assertEqual(self.post(self.anna, 'interact', session_id=recent, message='hello')[0], 200)
        used_now = "SELECT session_id FROM interview_sessions WHERE updated_at > datetime('now', '-1 hour')"
        self.assertEqual([row['session_id'] for row in self.execute(used_now)], [recent])

        # The next interview clears it out, whoever starts it.
        new = self.start(self.ben)
        self.assertEqual(self.stored_ids(), {recent, new})

    def test_limit_per_user(self):
        self.patch(interview_agent_service, 'MAX_SESSIONS_PER_USER', 3)
        bens = self.start(self.ben)
        self.last_used(bens, hours_ago=9)
        first, second, third = [self.start(self.anna) for _ in range(3)]
        for session_id, hours in ((first, 1), (second, 3), (third, 2)):
            self.last_used(session_id, hours_ago=hours)

        self.assertEqual(self.stored_ids(), {bens, first, second, third})
        fourth = self.start(self.anna)
        self.assertEqual(self.stored_ids(), {bens, first, third, fourth})

    def test_long_texts(self):
        session_id = self.start(
            self.anna, role='r' * 1000, level='l' * 1000, candidate_name='c' * 1000, job_description='j' * 1_000_000
        )
        self.assertIn('j' * 2500, self.provider.call_args.args[0])
        state = self.state(session_id)
        lengths = [len(state[key]) for key in ('role', 'level', 'candidate_name', 'job_description')]
        self.assertEqual(lengths, [200, 200, 200, 2500])

        self.assertEqual(self.post(self.anna, 'answer', session_id=session_id, answer='x' * 20_001)[0], 400)
        self.assertEqual(self.post(self.anna, 'interact', session_id=session_id, message='x' * 20_001)[0], 400)
        self.assertEqual(self.state(session_id), state)
        self.assertEqual(self.post(self.anna, 'answer', session_id=session_id, answer='x' * 20_000)[0], 200)

    def test_only_the_latest_chat_messages_are_kept(self):
        self.patch(interview_agent_service, 'MAX_INTERACTIONS', 2)
        session_id = self.start(self.anna)
        for message in ('first', 'second', 'third'):
            self.post(self.anna, 'interact', session_id=session_id, message=message)
        messages = [entry['candidate_message'] for entry in self.state(session_id)['interactions']]
        self.assertEqual(messages, ['second', 'third'])

    def test_replies_of_a_provider_are_stored(self):
        session_id = self.start(self.anna)
        replies = ['As JSON.', 'As plain text.']
        self.provider.side_effect = [json.dumps({'reply': replies[0], 'intent': 'clarify'}), replies[1]]
        for reply in replies:
            with redirect_stdout(StringIO()):  # the service prints replies that are not JSON
                status, result = self.post(self.anna, 'interact', session_id=session_id, message='what do you mean?')
            self.assertEqual((status, result['reply']), (200, reply))
        stored = [entry['interviewer_reply'] for entry in self.state(session_id)['interactions']]
        self.assertEqual(stored, replies)

    def test_provider_errors_are_not_stored(self):
        self.provider.side_effect = RuntimeError('failed for url: https://provider.example/?key=not-for-the-table')
        session_id = self.start(self.anna)
        self.assertEqual(self.post(self.anna, 'interact', session_id=session_id, message='a hint')[0], 200)
        self.assertNotIn('not-for-the-table', json.dumps(self.state(session_id)))

    def test_damaged_rows(self):
        session_id = self.start(self.anna)
        state = json.dumps(self.state(session_id))
        for damaged in ('', state[:-20], '[]', 'null', '{}', state.replace('"turns": []', '"turns": null')):
            self.execute('UPDATE interview_sessions SET state = ?', (damaged,))
            self.assert_not_found(self.anna, session_id)
        self.start(self.anna)

    def test_existing_database_gets_the_table(self):
        self.execute('DROP TABLE interview_sessions')
        database.init_db()
        self.start(self.anna)
        indexes = {row['name'] for row in self.execute("PRAGMA index_list('interview_sessions')")}
        self.assertLessEqual({'idx_interview_sessions_user_id', 'idx_interview_sessions_updated_at'}, indexes)
        self.assertEqual(self.execute('SELECT COUNT(*) FROM users')[0][0], 2)


if __name__ == '__main__':
    unittest.main()
