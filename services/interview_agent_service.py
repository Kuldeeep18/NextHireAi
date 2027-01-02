"""
AI Interview Agent Service
Provides live interview session orchestration with dynamic follow-ups and scoring.
"""

import json
import math
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
import requests
from data.database import get_db_connection
from services.openrouter_cv_service import OpenRouterCVService

# A session nobody touches is kept as long as a login (PERMANENT_SESSION_LIFETIME in app.py).
SESSION_MAX_AGE = '-24 hours'
MAX_SESSIONS_PER_USER = 20
MAX_INTERACTIONS = 50

# Longer fields and job descriptions are cut, longer answers and messages are refused.
MAX_FIELD_LENGTH = 200
MAX_JOB_DESCRIPTION_LENGTH = 2500
MAX_MESSAGE_LENGTH = 20000

# The fields the service works with. A stored state without them counts as damaged.
STATE_TYPES = {
    'role': str, 'level': str, 'max_questions': int, 'questions': list, 'current_index': int,
    'current_question': str, 'turns': list, 'interactions': list
}


class InterviewAgentService:
    """Live interview orchestration service."""

    def __init__(self, deepgram_api_key=''):
        self.ai = OpenRouterCVService()
        self.deepgram_api_key = (deepgram_api_key or '').strip()

    def start_session(self, user_id, role, level='Mid-Level', job_description='', candidate_name='Candidate', max_questions=6):
        """Start a new interview session and return first question."""
        role = (role or '').strip()[:MAX_FIELD_LENGTH]
        if not role:
            return {'success': False, 'error': 'Role is required'}

        level = level[:MAX_FIELD_LENGTH]
        candidate_name = candidate_name[:MAX_FIELD_LENGTH]
        job_description = job_description[:MAX_JOB_DESCRIPTION_LENGTH]
        max_questions = max(3, min(10, int(max_questions or 6)))

        plan = self._generate_question_plan(role, level, job_description, max_questions)
        if not plan.get('success'):
            return plan

        session_id = uuid.uuid4().hex
        session_data = {
            'session_id': session_id,
            'created_at': datetime.utcnow().isoformat(),
            'role': role,
            'level': level,
            'job_description': job_description,
            'candidate_name': candidate_name,
            'max_questions': max_questions,
            'questions': plan['questions'],
            'rubric': plan.get('rubric', []),
            'current_index': 0,
            'current_question': plan['questions'][0] if plan['questions'] else 'Tell me about yourself.',
            'turns': [],
            'interactions': [],
            'completed': False
        }

        self._create_session(session_id, user_id, session_data)

        return {
            'success': True,
            'session_id': session_id,
            'opening': plan.get('opening', 'Welcome to your interview simulation.'),
            'current_question': session_data['current_question'],
            'remaining_questions': len(plan['questions'])
        }

    def submit_answer(self, session_id, user_id, answer):
        """Evaluate answer, ask dynamic follow-up, and continue interview."""
        answer = (answer or '').strip()
        if not answer:
            return {'success': False, 'error': 'Answer is required'}
        if len(answer) > MAX_MESSAGE_LENGTH:
            return {'success': False, 'error': f'Answer is too long (limit: {MAX_MESSAGE_LENGTH} characters)'}

        session_data, version = self._load_session(session_id, user_id)
        if not session_data:
            return self._session_not_found()

        if session_data.get('completed'):
            return {'success': False, 'error': 'Session is already completed'}

        current_question = session_data.get('current_question') or 'Please continue.'
        evaluation = self._evaluate_answer(
            role=session_data['role'],
            level=session_data['level'],
            question=current_question,
            answer=answer,
            transcript=self._build_transcript(session_data)
        )

        turn = {
            'question': current_question,
            'answer': answer,
            'evaluation': evaluation,
            'timestamp': datetime.utcnow().isoformat()
        }

        # The evaluation can take minutes. If the interview has moved on since then, the answer
        # belongs to a question that is no longer open.
        with self._write_transaction() as conn:
            session_data, latest_version = self._read_session(conn, session_id, user_id)
            if not session_data:
                return self._session_not_found()
            if latest_version != version:
                return {
                    'success': False,
                    'status': 409,
                    'error': 'The interview has already moved on, so this answer was not saved.',
                    'current_question': session_data.get('current_question')
                }
            result = self._add_turn(session_data, turn)
            self._write_session(conn, session_id, user_id, session_data, version + 1)
        return result

    def _add_turn(self, session_data, turn):
        """Record the answer and move on to a follow-up, the next question or the end."""
        evaluation = turn['evaluation']
        session_data['turns'].append(turn)

        # Dynamic follow-up once per core question, if suggested.
        follow_up = (evaluation.get('follow_up_question') or '').strip()
        should_follow = bool(evaluation.get('should_follow_up', False)) and bool(follow_up)

        if should_follow and not session_data.get('follow_up_pending'):
            session_data['follow_up_pending'] = True
            session_data['current_question'] = follow_up
            return {
                'success': True,
                'evaluation': evaluation,
                'next_question': follow_up,
                'is_follow_up': True,
                'is_complete': False
            }

        # Move to next core question
        session_data['follow_up_pending'] = False
        session_data['current_index'] += 1

        if session_data['current_index'] >= len(session_data['questions']):
            session_data['completed'] = True
            return {
                'success': True,
                'evaluation': evaluation,
                'next_question': None,
                'is_follow_up': False,
                'is_complete': True
            }

        next_question = session_data['questions'][session_data['current_index']]
        session_data['current_question'] = next_question

        return {
            'success': True,
            'evaluation': evaluation,
            'next_question': next_question,
            'is_follow_up': False,
            'is_complete': False
        }

    def finish_session(self, session_id, user_id):
        """Finalize interview and generate report."""
        with self._write_transaction() as conn:
            session_data, version = self._read_session(conn, session_id, user_id)
            if not session_data:
                return self._session_not_found()
            session_data['completed'] = True
            self._write_session(conn, session_id, user_id, session_data, version + 1)

        report = self._generate_report(session_data)

        return {
            'success': True,
            'report': report,
            'transcript': self._build_transcript(session_data),
            'turns': session_data['turns']
        }

    def interact(self, session_id, user_id, message):
        """Respond conversationally as the interviewer during live session."""
        message = (message or '').strip()
        if not message:
            return {'success': False, 'error': 'Message is required'}
        if len(message) > MAX_MESSAGE_LENGTH:
            return {'success': False, 'error': f'Message is too long (limit: {MAX_MESSAGE_LENGTH} characters)'}

        session_data, _ = self._load_session(session_id, user_id)
        if not session_data:
            return self._session_not_found()

        transcript = self._build_transcript(session_data)
        current_question = session_data.get('current_question') or ''

        prompt = f"""You are a professional interviewer in a live interview simulation.

Role: {session_data.get('role', '')}
Level: {session_data.get('level', '')}
Candidate Name: {session_data.get('candidate_name', 'Candidate')}
Current Interview Question: {current_question}
Interview Transcript So Far:
{transcript[-3500:]}

Candidate Message:
{message}

Behavior rules:
- Sound like a real interviewer: concise, warm, and professional.
- If candidate asks for clarification, rephrase current question simply.
- If candidate asks for a hint, provide one high-level hint without giving full answer.
- If candidate asks non-interview logistics (time, format), answer briefly and bring focus back.
- Encourage candidate to continue answering the current question.
- Keep response under 90 words.

Return ONLY valid JSON with this exact structure:
{{
  "reply": "<interviewer response>",
  "intent": "<clarify|hint|logistics|motivate|other>",
  "should_continue_current_question": <true|false>
}}
"""

        try:
            raw = self.ai._call_openrouter(prompt, max_tokens=500)
            parsed = self.ai._parse_json_response(raw)
            if isinstance(parsed, dict):
                reply = str(parsed.get('reply', '')).strip()
                intent = str(parsed.get('intent', 'other')).strip() or 'other'
                should_continue = bool(parsed.get('should_continue_current_question', True))
                if reply:
                    self._log_interaction(session_id, user_id, {
                        'candidate_message': message,
                        'interviewer_reply': reply,
                        'intent': intent,
                        'timestamp': datetime.utcnow().isoformat()
                    })
                    return {
                        'success': True,
                        'reply': reply,
                        'intent': intent,
                        'should_continue_current_question': should_continue,
                        'current_question': current_question
                    }

            # If JSON parsing fails but provider returned text, use that text.
            text_reply = (raw or '').strip()
            if text_reply:
                text_reply = text_reply.replace('```json', '').replace('```', '').strip()
                if text_reply:
                    self._log_interaction(session_id, user_id, {
                        'candidate_message': message,
                        'interviewer_reply': text_reply,
                        'intent': 'other',
                        'timestamp': datetime.utcnow().isoformat()
                    })
                    return {
                        'success': True,
                        'reply': text_reply,
                        'intent': 'other',
                        'should_continue_current_question': True,
                        'current_question': current_question
                    }
        except Exception:
            # The error text is not stored, it can contain the request URL with an API key.
            pass

        fallback = self._build_interaction_fallback(session_data, message, current_question)
        fallback_reply = fallback['reply']
        self._log_interaction(session_id, user_id, {
            'candidate_message': message,
            'interviewer_reply': fallback_reply,
            'intent': fallback['intent'],
            'timestamp': datetime.utcnow().isoformat()
        })
        return {
            'success': True,
            'reply': fallback_reply,
            'intent': fallback['intent'],
            'should_continue_current_question': fallback['should_continue_current_question'],
            'current_question': current_question
        }

    def transcribe_audio(self, audio_bytes, mime_type='audio/webm'):
        """Transcribe interview audio with Deepgram."""
        if not self.deepgram_api_key:
            return {'success': False, 'error': 'Deepgram API key is not configured'}

        url = 'https://api.deepgram.com/v1/listen?model=nova-2&smart_format=true&punctuate=true'
        headers = {
            'Authorization': f'Token {self.deepgram_api_key}',
            'Content-Type': mime_type or 'application/octet-stream'
        }

        try:
            response = requests.post(url, headers=headers, data=audio_bytes, timeout=45)
            response.raise_for_status()
            payload = response.json()
            transcript = (
                payload.get('results', {})
                .get('channels', [{}])[0]
                .get('alternatives', [{}])[0]
                .get('transcript', '')
            )
            return {'success': True, 'transcript': transcript, 'raw': payload}
        except Exception as e:
            return {'success': False, 'error': f'Deepgram transcription failed: {str(e)}'}

    def _session_not_found(self):
        """Same answer for an unknown, an expired and somebody else's session."""
        return {'success': False, 'status': 404, 'error': 'Session not found'}

    @contextmanager
    def _write_transaction(self):
        """Hold the write lock while a session is read, changed and written back.

        Everybody else who writes to the database waits meanwhile, so never call a provider in here.
        """
        with closing(get_db_connection()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            yield conn

    def _create_session(self, session_id, user_id, session_data):
        """Store a new session and remove the ones that are too old or too many."""
        with self._write_transaction() as conn:
            conn.execute("DELETE FROM interview_sessions WHERE updated_at < datetime('now', ?)", (SESSION_MAX_AGE,))
            conn.execute('''
                DELETE FROM interview_sessions WHERE session_id IN (
                    SELECT session_id FROM interview_sessions WHERE user_id = ?
                    ORDER BY updated_at DESC, rowid DESC LIMIT -1 OFFSET ?
                )
            ''', (user_id, MAX_SESSIONS_PER_USER - 1))
            conn.execute('''
                INSERT INTO interview_sessions (session_id, user_id, state)
                VALUES (?, ?, ?)
            ''', (session_id, user_id, json.dumps(session_data)))

    def _load_session(self, session_id, user_id):
        """Read a session without locking it."""
        with closing(get_db_connection()) as conn:
            return self._read_session(conn, session_id, user_id)

    def _read_session(self, conn, session_id, user_id):
        """Return the state and version, or (None, None) if this user has no such session."""
        # Anything but plain ASCII text cannot be an id, and SQLite does not accept all of it.
        if not isinstance(session_id, str) or not session_id.isascii():
            return None, None

        row = conn.execute('''
            SELECT state, version FROM interview_sessions
            WHERE session_id = ? AND user_id = ? AND updated_at >= datetime('now', ?)
        ''', (session_id, user_id, SESSION_MAX_AGE)).fetchone()
        if not row:
            return None, None

        try:
            session_data = json.loads(row['state'])
        except ValueError:
            return None, None
        if not isinstance(session_data, dict) or not all(
            isinstance(session_data.get(key), expected) for key, expected in STATE_TYPES.items()
        ):
            return None, None
        return session_data, row['version']

    def _write_session(self, conn, session_id, user_id, session_data, version):
        conn.execute('''
            UPDATE interview_sessions
            SET state = ?, version = ?, updated_at = CURRENT_TIMESTAMP
            WHERE session_id = ? AND user_id = ?
        ''', (json.dumps(session_data), version, session_id, user_id))

    def _log_interaction(self, session_id, user_id, interaction):
        """Add a chat message. The version stays, so it does not get in the way of an answer."""
        with self._write_transaction() as conn:
            session_data, version = self._read_session(conn, session_id, user_id)
            if session_data:
                session_data['interactions'] = (session_data['interactions'] + [interaction])[-MAX_INTERACTIONS:]
                self._write_session(conn, session_id, user_id, session_data, version)

    def _generate_question_plan(self, role, level, job_description, max_questions):
        prompt = f"""You are an expert interviewer.
Generate a focused interview plan.

Role: {role}
Level: {level}
Job Description: {job_description}
Question Count: {max_questions}

Return ONLY valid JSON with this exact structure:
{{
  "opening": "<short welcome line>",
  "questions": ["<q1>", "<q2>", "<q3>"],
  "rubric": [
    {{"dimension": "Technical Depth", "weight": 30}},
    {{"dimension": "Problem Solving", "weight": 25}},
    {{"dimension": "Communication", "weight": 20}},
    {{"dimension": "Practical Experience", "weight": 25}}
  ]
}}

Constraints:
- questions length must be exactly {max_questions}
- include mix of technical + behavioral
- make questions role-specific
"""

        try:
            raw = self.ai._call_openrouter(prompt, max_tokens=1800)
            parsed = self.ai._parse_json_response(raw)
            if isinstance(parsed, dict) and isinstance(parsed.get('questions'), list) and parsed['questions']:
                questions = [str(q).strip() for q in parsed['questions'] if str(q).strip()]
                if len(questions) < max_questions:
                    questions.extend(self._fallback_questions(role, max_questions - len(questions)))
                return {
                    'success': True,
                    'opening': parsed.get('opening', 'Welcome to your interview simulation.'),
                    'questions': questions[:max_questions],
                    'rubric': parsed.get('rubric', [])
                }
        except Exception:
            pass

        return {
            'success': True,
            'opening': 'Welcome. I will ask structured interview questions and adapt based on your answers.',
            'questions': self._fallback_questions(role, max_questions),
            'rubric': [
                {'dimension': 'Technical Depth', 'weight': 30},
                {'dimension': 'Problem Solving', 'weight': 25},
                {'dimension': 'Communication', 'weight': 20},
                {'dimension': 'Practical Experience', 'weight': 25}
            ]
        }

    def _evaluate_answer(self, role, level, question, answer, transcript):
        prompt = f"""You are an interview evaluator.

Role: {role}
Level: {level}
Question: {question}
Candidate Answer: {answer}
Interview So Far: {transcript[-3000:]}

Return ONLY valid JSON with this exact structure:
{{
  "score": <integer 0-10>,
  "feedback": "<brief feedback>",
  "strengths": ["<s1>", "<s2>"],
  "improvements": ["<i1>", "<i2>"],
  "should_follow_up": <true|false>,
  "follow_up_question": "<next probing question or empty string>",
  "competency": "<primary competency being evaluated>"
}}
"""

        try:
            raw = self.ai._call_openrouter(prompt, max_tokens=1200)
            parsed = self.ai._parse_json_response(raw)
            if isinstance(parsed, dict):
                parsed['score'] = int(max(0, min(10, int(parsed.get('score', 0)))))
                parsed['feedback'] = str(parsed.get('feedback', ''))
                parsed['strengths'] = parsed.get('strengths', []) if isinstance(parsed.get('strengths'), list) else []
                parsed['improvements'] = parsed.get('improvements', []) if isinstance(parsed.get('improvements'), list) else []
                parsed['should_follow_up'] = bool(parsed.get('should_follow_up', False))
                parsed['follow_up_question'] = str(parsed.get('follow_up_question', ''))
                parsed['competency'] = str(parsed.get('competency', 'General'))
                return parsed
        except Exception:
            pass

        return {
            'score': 6,
            'feedback': 'Your answer has useful points but can be more structured and specific.',
            'strengths': ['Shows basic understanding'],
            'improvements': ['Add concrete examples', 'Quantify impact where possible'],
            'should_follow_up': False,
            'follow_up_question': '',
            'competency': 'General'
        }

    _HIRING_RECOMMENDATIONS = {
        'strong hire': 'Strong Hire',
        'hire': 'Hire',
        'hold': 'Hold',
        'no hire': 'No Hire',
    }

    @staticmethod
    def _coerce_bounded_int(value, default, min_val=0, max_val=100):
        """Safely convert an untrusted value to a bounded int, rejecting booleans."""
        if isinstance(value, bool) or value is None:
            return default
        try:
            num = float(str(value).strip()) if isinstance(value, str) else float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(num):
            return default
        return int(max(min_val, min(max_val, round(num))))

    @staticmethod
    def _normalize_string_list(value, default):
        """Normalize an untrusted list field into non-empty strings, falling back when empty."""
        if not isinstance(value, list):
            return list(default)
        items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        return items if items else list(default)

    @classmethod
    def _normalize_report(cls, parsed, fallback_report):
        """Validate and normalize an LLM-generated interview report dict."""
        overall_score = cls._coerce_bounded_int(
            parsed.get('overall_score'),
            default=fallback_report['overall_score'],
            min_val=0,
            max_val=100,
        )

        raw_rec = parsed.get('hiring_recommendation')
        if isinstance(raw_rec, str) and raw_rec.strip().lower() in cls._HIRING_RECOMMENDATIONS:
            recommendation = cls._HIRING_RECOMMENDATIONS[raw_rec.strip().lower()]
        else:
            recommendation = 'Hold' if overall_score < 70 else 'Hire'

        raw_summary = parsed.get('summary')
        summary = (
            raw_summary.strip()
            if isinstance(raw_summary, str) and raw_summary.strip()
            else fallback_report['summary']
        )

        raw_categories = parsed.get('category_scores')
        category_scores = {}
        for key, fallback_score in fallback_report['category_scores'].items():
            raw_cat = raw_categories.get(key) if isinstance(raw_categories, dict) else None
            category_scores[key] = cls._coerce_bounded_int(
                raw_cat,
                default=fallback_score,
                min_val=0,
                max_val=100,
            )

        return {
            'overall_score': overall_score,
            'hiring_recommendation': recommendation,
            'summary': summary,
            'category_scores': category_scores,
            'key_strengths': cls._normalize_string_list(
                parsed.get('key_strengths'), fallback_report['key_strengths']
            ),
            'improvement_areas': cls._normalize_string_list(
                parsed.get('improvement_areas'), fallback_report['improvement_areas']
            ),
            'next_steps': cls._normalize_string_list(
                parsed.get('next_steps'), fallback_report['next_steps']
            ),
        }

    def _generate_report(self, session_data):
        transcript = self._build_transcript(session_data)
        turns = session_data.get('turns') if isinstance(session_data.get('turns'), list) else []
        scores = []
        for turn in turns:
            if not isinstance(turn, dict):
                continue
            evaluation = turn.get('evaluation')
            raw_score = evaluation.get('score') if isinstance(evaluation, dict) else 0
            scores.append(self._coerce_bounded_int(raw_score, default=0, min_val=0, max_val=10))
        avg = int(round((sum(scores) / max(1, len(scores))) * 10))
        fallback_report = {
            'overall_score': avg,
            'hiring_recommendation': 'Hold' if avg < 70 else 'Hire',
            'summary': 'Interview completed. Candidate showed partial competency across evaluated areas.',
            'category_scores': {
                'technical': avg,
                'problem_solving': max(0, avg - 5),
                'communication': min(100, avg + 3),
                'experience': max(0, avg - 2)
            },
            'key_strengths': ['Completed interview flow', 'Provided responses to core questions'],
            'improvement_areas': ['Add deeper examples', 'Improve answer structure'],
            'next_steps': ['Practice STAR format', 'Do a focused mock on weak areas']
        }

        prompt = f"""You are an interview report generator.

Role: {session_data['role']}
Level: {session_data['level']}
Transcript:
{transcript[-9000:]}

Return ONLY valid JSON with this exact structure:
{{
  "overall_score": <integer 0-100>,
  "hiring_recommendation": "<Strong Hire|Hire|Hold|No Hire>",
  "summary": "<comprehensive summary in 4-6 lines>",
  "category_scores": {{
    "technical": <0-100>,
    "problem_solving": <0-100>,
    "communication": <0-100>,
    "experience": <0-100>
  }},
  "key_strengths": ["<s1>", "<s2>", "<s3>"],
  "improvement_areas": ["<i1>", "<i2>", "<i3>"],
  "next_steps": ["<n1>", "<n2>"]
}}
"""

        try:
            raw = self.ai._call_openrouter(prompt, max_tokens=1700)
            parsed = self.ai._parse_json_response(raw)
            if isinstance(parsed, dict):
                return self._normalize_report(parsed, fallback_report)
        except Exception:
            pass

        return fallback_report

    def _build_transcript(self, session_data):
        lines = []
        for i, turn in enumerate(session_data.get('turns', []), start=1):
            lines.append(f"Q{i}: {turn.get('question', '')}")
            lines.append(f"A{i}: {turn.get('answer', '')}")
        return '\n'.join(lines)

    def _fallback_questions(self, role, count):
        base = [
            f"Walk me through your recent project relevant to {role}.",
            "Describe a technically challenging problem you solved and your approach.",
            "How do you prioritize trade-offs between speed, quality, and scalability?",
            "Tell me about a time you handled disagreement in a team.",
            "How do you debug production issues under time pressure?",
            "What would your 30-60-90 day plan look like for this role?",
            "Explain one core concept in your stack to a non-technical stakeholder."
        ]
        return base[:count]

    def _detect_interaction_intent(self, message):
        text = (message or '').strip().lower()
        if not text:
            return 'other'

        if any(k in text for k in ['hint', 'clue', 'help me', 'nudge']):
            return 'hint'
        if any(k in text for k in ['clarify', 'rephrase', 'repeat', "didn't understand", 'what do you mean']):
            return 'clarify'
        if any(k in text for k in ['how many', 'time', 'minutes', 'format', 'round', 'schedule', 'duration']):
            return 'logistics'
        if any(k in text for k in ['yes or no', 'are you listening', 'can you hear me']):
            return 'motivate'

        return 'other'

    def _rephrase_current_question(self, current_question):
        question = (current_question or '').strip()
        if not question:
            return 'Please share one concrete example from your experience and the result you achieved.'

        question_lower = question.lower()
        if 'project' in question_lower:
            return 'Pick one project, explain your role, key decisions, and measurable impact.'
        if 'challenge' in question_lower or 'problem' in question_lower:
            return 'Describe one specific challenge, your approach, and the outcome.'
        if 'trade-off' in question_lower:
            return 'Explain the options you considered, what you prioritized, and why.'

        return f"In simpler terms: {question}"

    def _high_level_hint(self, current_question):
        question_lower = (current_question or '').lower()
        if 'project' in question_lower:
            return 'Use STAR: Situation, Task, Action, Result. Focus on your personal contribution and one metric.'
        if 'challenge' in question_lower or 'problem' in question_lower:
            return 'Start with context, then explain your decision process and the impact of your solution.'
        if 'debug' in question_lower or 'issue' in question_lower:
            return 'Walk through your debugging order: reproduce, isolate, test hypotheses, and verify the fix.'
        return 'Use a concise STAR structure and include one concrete outcome.'

    def _build_interaction_fallback(self, session_data, message, current_question):
        intent = self._detect_interaction_intent(message)
        asked_count = len(session_data.get('turns', []))
        remaining = max(0, int(session_data.get('max_questions', 0)) - asked_count)

        if intent == 'clarify':
            reply = f"Sure. {self._rephrase_current_question(current_question)}"
            return {
                'reply': reply,
                'intent': 'clarify',
                'should_continue_current_question': True
            }

        if intent == 'hint':
            reply = f"High-level hint: {self._high_level_hint(current_question)}"
            return {
                'reply': reply,
                'intent': 'hint',
                'should_continue_current_question': True
            }

        if intent == 'logistics':
            reply = f"We are in the current interview question now. You have about {remaining} core question(s) left after this one. Please continue your answer when ready."
            return {
                'reply': reply,
                'intent': 'logistics',
                'should_continue_current_question': True
            }

        if intent == 'motivate':
            reply = 'Yes, I am listening. Please continue with a specific example and its result in one or two concise points.'
            return {
                'reply': reply,
                'intent': 'motivate',
                'should_continue_current_question': True
            }

        variants = [
            'Thanks, keep going. Focus on your exact actions and the measurable outcome.',
            'Good direction. Tighten your answer with one concrete example and impact metric.',
            'You are on the right track. Please structure the rest as situation, action, and result.'
        ]
        reply = variants[asked_count % len(variants)]
        return {
            'reply': reply,
            'intent': 'other',
            'should_continue_current_question': True
        }
