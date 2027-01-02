"""
Interview Prep Routes
AI-powered interview preparation toolkit and live interview agent.
"""

import os
from flask import Blueprint, request, jsonify, render_template, session
from routes.auth_routes import require_auth
from services.openrouter_cv_service import OpenRouterCVService
from services.interview_agent_service import InterviewAgentService
from utils.rate_limiter import rate_limit

interview_prep_bp = Blueprint('interview_prep', __name__)
interview_agent = InterviewAgentService(deepgram_api_key=os.getenv('DEEPGRAM_API_KEY', ''))


@interview_prep_bp.route('/')
@require_auth
def index():
    """Interview prep page."""
    return render_template('interview_prep/index.html')


@interview_prep_bp.route('/generate', methods=['POST'])
@require_auth
@rate_limit('interview_generate', user_config_key='RATE_LIMIT_INTERVIEW_GENERATE_USER', methods=('POST',))
def generate_interview_prep():
    """Generate role-based interview prep kit with AI."""
    try:
        data = request.get_json() or {}
        role = (data.get('role') or '').strip()
        level = (data.get('level') or 'Mid-Level').strip()
        focus = (data.get('focus') or 'General').strip()

        if not role:
            return jsonify({'success': False, 'error': 'Role is required'}), 400

        prompt = f"""You are a senior interview coach.
Create a practical interview prep kit for this candidate profile.

Role: {role}
Level: {level}
Focus: {focus}

Return ONLY valid JSON with this exact structure:
{{
  "summary": "<short prep strategy summary>",
  "question_sets": [
    {{
      "category": "Technical",
      "questions": [
        {{"question": "<question>", "what_interviewer_checks": "<intent>", "sample_outline": "<answer outline>"}}
      ]
    }},
    {{
      "category": "Behavioral",
      "questions": [
        {{"question": "<question>", "what_interviewer_checks": "<intent>", "sample_outline": "<answer outline>"}}
      ]
    }}
  ],
  "must_revise_topics": ["<topic1>", "<topic2>"],
  "mock_round_plan": [
    {{"round": "Round 1", "goal": "<goal>", "duration_minutes": 45}},
    {{"round": "Round 2", "goal": "<goal>", "duration_minutes": 60}}
  ],
  "final_day_checklist": ["<item1>", "<item2>"]
}}

Requirements:
- Include at least 5 technical and 4 behavioral questions.
- Keep advice actionable and concise.
"""

        service = OpenRouterCVService()
        raw = service._call_openrouter(prompt, max_tokens=2600)
        parsed = service._parse_json_response(raw)

        if not parsed:
            return jsonify({'success': False, 'error': 'AI returned invalid prep response'}), 500

        return jsonify({'success': True, 'data': parsed})

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@interview_prep_bp.route('/live/start', methods=['POST'])
@require_auth
@rate_limit('interview_live_start', user_config_key='RATE_LIMIT_INTERVIEW_LIVE_START_USER', methods=('POST',))
def start_live_interview():
    """Start live interview session."""
    try:
        data = request.get_json() or {}
        result = interview_agent.start_session(
            user_id=session['user_id'],
            role=(data.get('role') or '').strip(),
            level=(data.get('level') or 'Mid-Level').strip(),
            job_description=(data.get('job_description') or '').strip(),
            candidate_name=(data.get('candidate_name') or 'Candidate').strip(),
            max_questions=data.get('max_questions', 6)
        )
        status = 200 if result.get('success') else 400
        return jsonify(result), status
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@interview_prep_bp.route('/live/answer', methods=['POST'])
@require_auth
@rate_limit('interview_live_answer', user_config_key='RATE_LIMIT_INTERVIEW_LIVE_ANSWER_USER', methods=('POST',))
def submit_live_answer():
    """Submit an interview answer and fetch next/follow-up question."""
    try:
        data = request.get_json() or {}
        session_id = data.get('session_id')
        answer = (data.get('answer') or '').strip()
        result = interview_agent.submit_answer(session_id=session_id, user_id=session['user_id'], answer=answer)
        status = 200 if result.get('success') else result.get('status', 400)
        return jsonify(result), status
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@interview_prep_bp.route('/live/interact', methods=['POST'])
@require_auth
@rate_limit('interview_live_interact', user_config_key='RATE_LIMIT_INTERVIEW_LIVE_INTERACT_USER', methods=('POST',))
def interact_live_interviewer():
    """Allow candidate to ask interviewer and get conversational response."""
    try:
        data = request.get_json() or {}
        session_id = data.get('session_id')
        message = (data.get('message') or '').strip()
        result = interview_agent.interact(session_id=session_id, user_id=session['user_id'], message=message)
        status = 200 if result.get('success') else result.get('status', 400)
        return jsonify(result), status
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@interview_prep_bp.route('/live/finish', methods=['POST'])
@require_auth
@rate_limit('interview_live_finish', user_config_key='RATE_LIMIT_INTERVIEW_LIVE_FINISH_USER', methods=('POST',))
def finish_live_interview():
    """Finish interview and produce full report/transcript."""
    try:
        data = request.get_json() or {}
        session_id = data.get('session_id')
        result = interview_agent.finish_session(session_id=session_id, user_id=session['user_id'])
        status = 200 if result.get('success') else result.get('status', 400)
        return jsonify(result), status
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@interview_prep_bp.route('/live/transcribe', methods=['POST'])
@require_auth
@rate_limit('interview_transcribe', user_config_key='RATE_LIMIT_INTERVIEW_TRANSCRIBE_USER', methods=('POST',))
def transcribe_live_audio():
    """Transcribe uploaded audio with Deepgram."""
    try:
        if 'audio' not in request.files:
            return jsonify({'success': False, 'error': 'Audio file is required'}), 400

        audio_file = request.files['audio']
        audio_bytes = audio_file.read()
        mime_type = audio_file.mimetype or 'audio/webm'

        if not audio_bytes:
            return jsonify({'success': False, 'error': 'Empty audio file'}), 400

        result = interview_agent.transcribe_audio(audio_bytes=audio_bytes, mime_type=mime_type)
        status = 200 if result.get('success') else 400
        return jsonify(result), status
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
