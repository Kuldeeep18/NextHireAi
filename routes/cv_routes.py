"""
CV upload and management routes
Handles file uploads, parsing, and CV data management
"""

from flask import Blueprint, request, jsonify, session, render_template, redirect, url_for, flash,current_app
import os
import uuid
from werkzeug.utils import secure_filename
from datetime import datetime
from data.database import get_db_connection
from services.cv_parser_service import CVParserService
from routes.auth_routes import require_auth
from werkzeug.exceptions import HTTPException

cv_bp = Blueprint('cv', __name__)

# Allowed file extensions
ALLOWED_EXTENSIONS = {'pdf', 'docx','txt'}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5MB
CHUNK_SIZE = 64* 1024  #64 KB

def allowed_file(filename):
    """Check if file extension is allowed"""
    if not filename or not isinstance(filename, str):
        return False
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_file_size(file):
    """Return stream size in bytes when seekable, resetting position afterward."""
    stream=getattr(file,'stream',file)
    if hasattr(stream,'seek') and hasattr(stream,'tell'):
        try:
            current=stream.tell()
            stream.seek(0,os.SEEK_END)  # Seek to end
            size=stream.tell()
            stream.seek(current)  # Reset to original position
            return size
        except (OSError,ValueError):
            pass
    return None # Size unknown if not seekable
def save_upload(file, file_path, max_bytes=MAX_FILE_SIZE, chunk_size=CHUNK_SIZE):
    """Save uploaded file to disk in chunks in a single bounded pass, ensuring it doesn't exceed max_bytes."""
    stream=getattr(file,'stream',file)
    if hasattr(stream,'seek'):
        try:
            stream.seek(0)
        except (OSError,ValueError):
            pass
    total_bytes=0
    try:
        with open(file_path, 'wb')as out_file:
            while True:
                chunk =stream.read(chunk_size)
                if not chunk:
                    break  
                total_bytes+=len(chunk)
                if total_bytes>max_bytes:
                    raise OverflowError("File exceeds maximum allowed size ")
                out_file.write(chunk)
    except OverflowError:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except OSError:
            pass
        return False,total_bytes,'file_too_large'
    except Exception:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except OSError:
            pass
        raise
    if total_bytes==0:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except OSError:
            pass
        return False,0,'empty'
    return True,total_bytes,None    


@cv_bp.route('/upload', methods=['GET', 'POST'])
@require_auth
def upload_cv():
    """Upload and parse CV"""
    if request.method == 'GET':
        return render_template('cv/upload.html')
    
    try:
        #Rejecting Oversized requests early when Content-Length is provided
        content_length=request.content_length
        if content_length is not None and content_length>MAX_FILE_SIZE + (1024*1024):
            return jsonify({
                'success': False,
                'error': f'File too large. Maximum size is {MAX_FILE_SIZE // (1024*1024)}MB.'
            }), 413
            
        # Check if file is present
        if 'cv_file' not in request.files:
            return jsonify({
                'success': False,
                'error': 'No file selected'
            }), 400
        
        file = request.files['cv_file']
        
        if not file or file.filename == '':
            return jsonify({
                'success': False,
                'error': 'No file selected'
            }), 400
        
        # Validate file
        if not allowed_file(file.filename):
            return jsonify({
                'success': False,
                'error': 'Invalid file type. Please upload PDF or DOCX files only.'
            }), 400
        

        # Generate unique filename
        original_filename = secure_filename(file.filename)
        file_extension = original_filename.rsplit('.', 1)[1].lower()
        unique_filename = f"{uuid.uuid4().hex}.{file_extension}"
        
        # Create user-specific upload directory
        user_upload_dir = os.path.join('uploads', str(session['user_id']))
        os.makedirs(user_upload_dir, exist_ok=True)
        
        file_path = os.path.join(user_upload_dir, unique_filename)
        
        ok,file_size,reason=save_upload(file,file_path,max_bytes=MAX_FILE_SIZE,chunk_size=CHUNK_SIZE)
        if not ok and reason=='file_too_large':
            return jsonify({
                'success': False,
                'error': f'File too large. Maximum size is {MAX_FILE_SIZE // (1024*1024)}MB.'
            }), 413
        if not ok and reason=='empty':
            return jsonify({
                'success': False, 
                'error': 'File is empty' 
            }), 400
        
        # Store upload record in database
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Deactivate previous CVs for this user
        cursor.execute('''
            UPDATE cv_uploads 
            SET is_active = 0 
            WHERE user_id = ?
        ''', (session['user_id'],))
        
        # Insert new CV upload record
        cursor.execute('''
            INSERT INTO cv_uploads (user_id, filename, original_filename, file_path, is_active)
            VALUES (?, ?, ?, ?, 1)
        ''', (session['user_id'], unique_filename, original_filename, file_path))
        
        cv_upload_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        # Parse CV asynchronously (in a real app, you'd use Celery or similar)
        parser_service = CVParserService()
        parsing_result = parser_service.parse_cv(file_path, cv_upload_id)
        
        if not parsing_result['success']:
            # Delete the uploaded file if parsing failed
            try:
                os.remove(file_path)
            except:
                pass
            
            # Remove database record
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute('DELETE FROM cv_uploads WHERE id = ?', (cv_upload_id,))
            conn.commit()
            conn.close()
            
            return jsonify({
                'success': False,
                'error': f'CV parsing failed: {parsing_result["error"]}'
            }), 400
        
        # --- OpenRouter AI Verification ---
        ai_analysis = None
        try:
            from services.openrouter_cv_service import OpenRouterCVService
            openrouter_service = OpenRouterCVService()
            
            # Get the raw text from the parsing result for AI analysis
            raw_text = parser_service.extract_text_from_file(file_path)
            ai_analysis = openrouter_service.analyze_cv(raw_text)
            print("✓ OpenRouter AI CV verification completed")
        except Exception as e:
            print(f"⚠ OpenRouter AI analysis skipped: {str(e)}")
            ai_analysis = {
                "quality_score": None,
                "professional_summary": "AI analysis is temporarily unavailable. Your CV has been parsed successfully.",
                "verified_skills": [],
                "strengths": [],
                "improvement_suggestions": [],
                "ats_tips": [],
                "is_valid_cv": True,
                "verification_notes": "AI verification skipped.",
                "ai_available": False
            }
        
        return jsonify({
            'success': True,
            'message': 'CV uploaded and parsed successfully',
            'cv_upload_id': cv_upload_id,
            'parsing_result': {
                'skill_count': parsing_result['skill_count'],
                'experience_years': parsing_result['experience_years'],
                'education_level': parsing_result['education_level'],
                'text_length': parsing_result['text_length']
            },
            'ai_analysis': ai_analysis,
            'redirect_url': url_for('dashboard.main')
        })
    
    except HTTPException:
        raise
    except Exception:
        current_app.logger.exception("Unexpected error during CV upload")
        try:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
        except OSError:
            pass
        return jsonify({
            'success': False,
            'error': 'Upload failed due to an internal server error.'
        }), 500

@cv_bp.route('/list')
@require_auth
def list_cvs():
    """List user's uploaded CVs"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT cu.id, cu.original_filename, cu.upload_date, cu.is_active,
                   pcd.experience_years, pcd.education_level,
                   json_array_length(pcd.extracted_skills) as skill_count
            FROM cv_uploads cu
            LEFT JOIN parsed_cv_data pcd ON cu.id = pcd.cv_upload_id
            WHERE cu.user_id = ?
            ORDER BY cu.upload_date DESC
        ''', (session['user_id'],))
        
        cvs = cursor.fetchall()
        conn.close()
        
        cv_list = []
        for cv in cvs:
            cv_list.append({
                'id': cv['id'],
                'filename': cv['original_filename'],
                'upload_date': cv['upload_date'],
                'is_active': bool(cv['is_active']),
                'experience_years': cv['experience_years'] or 0,
                'education_level': cv['education_level'] or 'Not Specified',
                'skill_count': cv['skill_count'] or 0
            })
        
        return jsonify({
            'success': True,
            'cvs': cv_list
        })
    
    except Exception:
        return jsonify({
            'success': False,
            'error': 'Failed to retrieve CVs'
        }), 500

@cv_bp.route('/details/<int:cv_id>')
@require_auth
def cv_details(cv_id):
    """Get detailed CV information"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Verify CV belongs to user
        cursor.execute('''
            SELECT cu.*, pcd.*
            FROM cv_uploads cu
            LEFT JOIN parsed_cv_data pcd ON cu.id = pcd.cv_upload_id
            WHERE cu.id = ? AND cu.user_id = ?
        ''', (cv_id, session['user_id']))
        
        cv_data = cursor.fetchone()
        
        if not cv_data:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'CV not found'
            }), 404
        
        # Get analysis history for this CV
        cursor.execute('''
            SELECT car.*, jr.role_name, c.company_name
            FROM cv_analysis_results car
            JOIN job_roles jr ON car.job_role_id = jr.id
            LEFT JOIN companies c ON car.company_id = c.id
            WHERE car.cv_upload_id = ?
            ORDER BY car.analysis_date DESC
            LIMIT 10
        ''', (cv_id,))
        
        analyses = cursor.fetchall()
        conn.close()
        
        # Parse JSON fields
        import json
        
        cv_details = {
            'id': cv_data['id'],
            'filename': cv_data['original_filename'],
            'upload_date': cv_data['upload_date'],
            'is_active': bool(cv_data['is_active']),
            'experience_years': cv_data['experience_years'] or 0,
            'education_level': cv_data['education_level'] or 'Not Specified',
            'extracted_skills': json.loads(cv_data['extracted_skills']) if cv_data['extracted_skills'] else [],
            'certifications': json.loads(cv_data['certifications']) if cv_data['certifications'] else [],
            'projects': json.loads(cv_data['projects']) if cv_data['projects'] else [],
            'tools_technologies': json.loads(cv_data['tools_technologies']) if cv_data['tools_technologies'] else [],
            'parsed_at': cv_data['parsed_at']
        }
        
        analysis_history = []
        for analysis in analyses:
            analysis_history.append({
                'id': analysis['id'],
                'job_role': analysis['role_name'],
                'company': analysis['company_name'],
                'overall_match': analysis['overall_match_percentage'],
                'skill_match': analysis['skill_match_percentage'],
                'experience_match': analysis['experience_match_percentage'],
                'ats_score': analysis['ats_compatibility_score'],
                'analysis_date': analysis['analysis_date']
            })
        
        return jsonify({
            'success': True,
            'cv_details': cv_details,
            'analysis_history': analysis_history
        })
    
    except Exception:
        return jsonify({
            'success': False,
            'error': 'Failed to retrieve CV details'
        }), 500

@cv_bp.route('/activate/<int:cv_id>', methods=['POST'])
@require_auth
def activate_cv(cv_id):
    """Set a CV as the active one for analysis"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Verify CV belongs to user
        cursor.execute('''
            SELECT id FROM cv_uploads 
            WHERE id = ? AND user_id = ?
        ''', (cv_id, session['user_id']))
        
        if not cursor.fetchone():
            conn.close()
            return jsonify({
                'success': False,
                'error': 'CV not found'
            }), 404
        
        # Deactivate all CVs for this user
        cursor.execute('''
            UPDATE cv_uploads 
            SET is_active = 0 
            WHERE user_id = ?
        ''', (session['user_id'],))
        
        # Activate the selected CV
        cursor.execute('''
            UPDATE cv_uploads 
            SET is_active = 1 
            WHERE id = ? AND user_id = ?
        ''', (cv_id, session['user_id']))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': 'CV activated successfully'
        })
    
    except Exception:
        return jsonify({
            'success': False,
            'error': 'Failed to activate CV'
        }), 500

@cv_bp.route('/delete/<int:cv_id>', methods=['DELETE'])
@require_auth
def delete_cv(cv_id):
    """Delete a CV and its associated data"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get CV file path and verify ownership
        cursor.execute('''
            SELECT file_path FROM cv_uploads 
            WHERE id = ? AND user_id = ?
        ''', (cv_id, session['user_id']))
        
        cv_data = cursor.fetchone()
        
        if not cv_data:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'CV not found'
            }), 404
        
        file_path = cv_data['file_path']
        
        # Delete from database (cascade will handle related records)
        cursor.execute('DELETE FROM cv_uploads WHERE id = ?', (cv_id,))
        conn.commit()
        conn.close()
        
        # Delete physical file
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except Exception as e:
            # Log the error but don't fail the request
            print(f"Warning: Could not delete file {file_path}: {str(e)}")
        
        return jsonify({
            'success': True,
            'message': 'CV deleted successfully'
        })
    
    except Exception:
        return jsonify({
            'success': False,
            'error': 'Failed to delete CV'
        }), 500

@cv_bp.route('/reparse/<int:cv_id>', methods=['POST'])
@require_auth
def reparse_cv(cv_id):
    """Reparse an existing CV"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get CV file path and verify ownership
        cursor.execute('''
            SELECT file_path FROM cv_uploads 
            WHERE id = ? AND user_id = ?
        ''', (cv_id, session['user_id']))
        
        cv_data = cursor.fetchone()
        
        if not cv_data:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'CV not found'
            }), 404
        
        file_path = cv_data['file_path']
        
        # Check if file still exists
        if not os.path.exists(file_path):
            conn.close()
            return jsonify({
                'success': False,
                'error': 'CV file not found on disk'
            }), 404
        
        # Delete existing parsed data
        cursor.execute('DELETE FROM parsed_cv_data WHERE cv_upload_id = ?', (cv_id,))
        conn.commit()
        conn.close()
        
        # Reparse CV
        parser_service = CVParserService()
        parsing_result = parser_service.parse_cv(file_path, cv_id)
        
        if not parsing_result['success']:
            return jsonify({
                'success': False,
                'error': f'CV reparsing failed: {parsing_result["error"]}'
            }), 400
        
        return jsonify({
            'success': True,
            'message': 'CV reparsed successfully',
            'parsing_result': {
                'skill_count': parsing_result['skill_count'],
                'experience_years': parsing_result['experience_years'],
                'education_level': parsing_result['education_level'],
                'text_length': parsing_result['text_length']
            }
        })
    
    except Exception:
        return jsonify({
            'success': False,
            'error': 'Failed to reparse CV'
        }), 500

@cv_bp.route('/active')
@require_auth
def get_active_cv():
    """Get the currently active CV for the user"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT cu.id, cu.original_filename, cu.upload_date,
                   pcd.experience_years, pcd.education_level,
                   json_array_length(pcd.extracted_skills) as skill_count
            FROM cv_uploads cu
            LEFT JOIN parsed_cv_data pcd ON cu.id = pcd.cv_upload_id
            WHERE cu.user_id = ? AND cu.is_active = 1
            ORDER BY cu.upload_date DESC
            LIMIT 1
        ''', (session['user_id'],))
        
        active_cv = cursor.fetchone()
        conn.close()
        
        if not active_cv:
            return jsonify({
                'success': False,
                'error': 'No active CV found. Please upload a CV first.'
            }), 404
        
        return jsonify({
            'success': True,
            'active_cv': {
                'id': active_cv['id'],
                'filename': active_cv['original_filename'],
                'upload_date': active_cv['upload_date'],
                'experience_years': active_cv['experience_years'] or 0,
                'education_level': active_cv['education_level'] or 'Not Specified',
                'skill_count': active_cv['skill_count'] or 0
            }
        })
    
    except Exception:
        return jsonify({
            'success': False,
            'error': 'Failed to retrieve active CV'
        }), 500


@cv_bp.route('/maker')
@require_auth
def cv_maker():
    """CV Maker page - build a CV from scratch with AI assistance"""
    return render_template('cv/maker.html')


def _normalize_ai_section_response(section, result):
    """Validate and normalize LLM JSON output for CV Maker sections."""
    if not isinstance(result, dict):
        return None

    def _clean_string_list(value):
        if not isinstance(value, list):
            return []
        cleaned = []
        for item in value:
            if isinstance(item, str):
                text = item.strip()
                if text:
                    cleaned.append(text)
        return cleaned

    if section == 'summary':
        summary = result.get('summary')
        if not isinstance(summary, str) or not summary.strip():
            return None
        return {'summary': summary.strip()}

    if section in ('experience', 'education'):
        bullets = _clean_string_list(result.get('bullets'))
        if not bullets:
            return None
        return {'bullets': bullets}

    if section == 'skills':
        skills = _clean_string_list(result.get('skills'))
        if not skills:
            return None
        return {'skills': skills}

    text = result.get('text')
    if not isinstance(text, str) or not text.strip():
        return None
    return {'text': text.strip()}


@cv_bp.route('/ai-generate', methods=['POST'])
@require_auth
def ai_generate():
    """AI content generation for CV maker sections"""
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'success': False, 'error': 'Invalid JSON payload'}), 400

        raw_section = data.get('section', '')
        section = raw_section.strip() if isinstance(raw_section, str) else ''
        context = data.get('context', {})

        if not section:
            return jsonify({'success': False, 'error': 'Section is required'}), 400
        if context is None:
            context = {}
        elif not isinstance(context, dict):
            return jsonify({'success': False, 'error': 'Context must be a JSON object'}), 400

        from services.openrouter_cv_service import OpenRouterCVService
        service = OpenRouterCVService()

        prompt = _build_cv_section_prompt(section, context)
        response_text = service._call_openrouter(prompt, max_tokens=1500)
        result = service._parse_json_response(response_text)
        normalized = _normalize_ai_section_response(section, result)

        if normalized is not None:
            return jsonify({'success': True, 'data': normalized})

        return jsonify({'success': False, 'error': 'AI returned an invalid response'}), 500

    except Exception:
        return jsonify({'success': False, 'error': 'Failed to generate AI content'}), 500


def _build_cv_section_prompt(section, ctx):
    """Build a targeted prompt for each CV section"""
    job_title = ctx.get('jobTitle', 'professional')
    name = ctx.get('fullName', '')

    base_instruction = "IMPORTANT: Respond ONLY with valid JSON. No markdown, no code blocks, no extra text."

    if section == 'summary':
        return f"""{base_instruction}
Write a compelling 2-3 sentence professional summary for a CV.
Person: {name}
Job title / target role: {job_title}
Skills: {ctx.get('skills', '')}
Experience context: {ctx.get('experienceContext', '')}

Return JSON: {{"summary": "<the summary text>"}}"""

    if section == 'experience':
        company = ctx.get('company', '')
        role = ctx.get('role', job_title)
        dates = ctx.get('dates', '')
        description = ctx.get('description', '')
        return f"""{base_instruction}
Improve or generate 3-5 achievement-oriented bullet points for this role on a CV.
Role: {role} at {company} ({dates})
Existing description (if any): {description}
Target role context: {job_title}

Return JSON: {{"bullets": ["<bullet 1>", "<bullet 2>", "<bullet 3>"]}}"""

    if section == 'skills':
        return f"""{base_instruction}
Suggest 8-12 relevant skills (mix of technical and soft) for this CV.
Job title / target role: {job_title}
Current skills mentioned: {ctx.get('currentSkills', '')}
Experience context: {ctx.get('experienceContext', '')}

Return JSON: {{"skills": ["<skill 1>", "<skill 2>", ...]}}"""

    if section == 'education':
        degree = ctx.get('degree', '')
        school = ctx.get('school', '')
        return f"""{base_instruction}
Write 1-2 concise bullet points highlighting academic achievements or relevant coursework.
Degree: {degree}
School: {school}
Target role: {job_title}

Return JSON: {{"bullets": ["<bullet 1>", "<bullet 2>"]}}"""

    return f"""{base_instruction}
The user asked for AI help with section "{section}" but no specific handler exists.
Provide a helpful, generic JSON response.
Return JSON: {{"text": "<helpful content>"}}"""