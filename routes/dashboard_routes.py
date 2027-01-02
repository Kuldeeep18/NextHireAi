"""
Dashboard routes for analytics and main user interface
Provides comprehensive analytics and visualizations
"""

from flask import Blueprint, request, jsonify, session, render_template, redirect, url_for
import json
from datetime import datetime
from data.database import get_db_connection
from services.analysis_service import AnalysisService
from services.pure_cv_analysis_service import PureCVAnalysisService
from services.cv_essentials_compliance_service import CVEssentialsComplianceService
from routes.auth_routes import require_auth

dashboard_bp = Blueprint('dashboard', __name__)

@dashboard_bp.route('/')
@require_auth
def main():
    """Main dashboard page"""
    return render_template('dashboard/main.html')

@dashboard_bp.route('/available-roles')
@require_auth
def get_available_roles():
    """Get available job roles for analysis"""
    try:
        pure_analysis_service = PureCVAnalysisService()
        result = pure_analysis_service.get_available_roles()
        return jsonify(result)
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to retrieve available roles: {str(e)}'
        }), 500

@dashboard_bp.route('/analyze-role', methods=['POST'])
@require_auth
def analyze_role():
    """Analyze CV against a specific job role"""
    try:
        data = request.get_json()
        role_name = data.get('role_name')
        
        if not role_name:
            return jsonify({
                'success': False,
                'error': 'Role name is required'
            }), 400
        
        # Get user's active CV
        conn = get_db_connection()
        cursor = conn.cursor()
        
        user_id = session['user_id']
        cursor.execute('''
            SELECT id FROM cv_uploads 
            WHERE user_id = ? AND is_active = 1
            ORDER BY upload_date DESC
            LIMIT 1
        ''', (user_id,))
        
        active_cv = cursor.fetchone()
        conn.close()
        
        if not active_cv:
            return jsonify({
                'success': False,
                'error': 'No active CV found. Please upload a CV first.'
            }), 404
        
        # Perform analysis
        pure_analysis_service = PureCVAnalysisService()
        result = pure_analysis_service.analyze_cv_for_role(active_cv['id'], role_name)
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Analysis failed: {str(e)}'
        }), 500

@dashboard_bp.route('/cv-compliance')
@require_auth
def get_cv_compliance():
    """Get CV essentials compliance score"""
    try:
        # Get user's active CV
        conn = get_db_connection()
        cursor = conn.cursor()
        
        user_id = session['user_id']
        cursor.execute('''
            SELECT id FROM cv_uploads 
            WHERE user_id = ? AND is_active = 1
            ORDER BY upload_date DESC
            LIMIT 1
        ''', (user_id,))
        
        active_cv = cursor.fetchone()
        
        if not active_cv:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'No active CV found. Please upload a CV first.'
            }), 404
        
        # Check if CV has been parsed
        cursor.execute('''
            SELECT COUNT(*) as count FROM parsed_cv_data 
            WHERE cv_upload_id = ?
        ''', (active_cv['id'],))
        
        parsed_count = cursor.fetchone()['count']
        conn.close()
        
        if parsed_count == 0:
            return jsonify({
                'success': False,
                'error': 'CV has not been processed yet. Please wait for processing to complete or re-upload your CV.'
            }), 404
        
        # Perform compliance evaluation
        compliance_service = CVEssentialsComplianceService()
        result = compliance_service.evaluate_cv_compliance(active_cv['id'])
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Compliance evaluation failed: {str(e)}'
        }), 500

@dashboard_bp.route('/role-requirements/<role_name>')
@require_auth
def get_role_requirements(role_name):
    """Get skill requirements for a specific role"""
    try:
        pure_analysis_service = PureCVAnalysisService()
        result = pure_analysis_service.get_role_requirements(role_name)
        return jsonify(result)
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to retrieve role requirements: {str(e)}'
        }), 500

@dashboard_bp.route('/analytics')
@require_auth
def get_dashboard_analytics():
    """Get comprehensive dashboard analytics"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        user_id = session['user_id']
        
        # Get user's active CV info
        cursor.execute('''
            SELECT cu.id, cu.original_filename, cu.upload_date,
                   pcd.experience_years, pcd.education_level,
                   json_array_length(pcd.extracted_skills) as skill_count
            FROM cv_uploads cu
            LEFT JOIN parsed_cv_data pcd ON cu.id = pcd.cv_upload_id
            WHERE cu.user_id = ? AND cu.is_active = 1
            ORDER BY cu.upload_date DESC
            LIMIT 1
        ''', (user_id,))
        
        active_cv = cursor.fetchone()
        
        # Get analysis statistics
        cursor.execute('''
            SELECT COUNT(*) as total_analyses,
                   AVG(overall_match_percentage) as avg_match,
                   MAX(overall_match_percentage) as best_match,
                   MIN(overall_match_percentage) as worst_match
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            WHERE cu.user_id = ?
        ''', (user_id,))
        
        analysis_stats = cursor.fetchone()
        
        # Get recent analyses
        cursor.execute('''
            SELECT car.*, jr.role_name, c.company_name, cu.original_filename
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            JOIN job_roles jr ON car.job_role_id = jr.id
            LEFT JOIN companies c ON car.company_id = c.id
            WHERE cu.user_id = ?
            ORDER BY car.analysis_date DESC
            LIMIT 5
        ''', (user_id,))
        
        recent_analyses = cursor.fetchall()
        
        # Get skill category breakdown from active CV
        skill_categories = {}
        if active_cv:
            cursor.execute('''
                SELECT extracted_skills FROM parsed_cv_data 
                WHERE cv_upload_id = ?
                ORDER BY parsed_at DESC
                LIMIT 1
            ''', (active_cv['id'],))
            
            cv_data = cursor.fetchone()
            if cv_data and cv_data['extracted_skills']:
                skills = json.loads(cv_data['extracted_skills'])
                for skill in skills:
                    category = skill.get('category', 'Other')
                    if category not in skill_categories:
                        skill_categories[category] = {
                            'count': 0,
                            'avg_confidence': 0,
                            'skills': []
                        }
                    skill_categories[category]['count'] += 1
                    skill_categories[category]['skills'].append({
                        'name': skill['skill_name'],
                        'confidence': skill['confidence_score']
                    })
                
                # Calculate average confidence per category
                for category_data in skill_categories.values():
                    if category_data['skills']:
                        category_data['avg_confidence'] = round(
                            sum(s['confidence'] for s in category_data['skills']) / len(category_data['skills']), 2
                        )
        
        # Get job role performance
        cursor.execute('''
            SELECT jr.role_name, jr.role_category,
                   AVG(car.overall_match_percentage) as avg_match,
                   COUNT(*) as analysis_count
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            JOIN job_roles jr ON car.job_role_id = jr.id
            WHERE cu.user_id = ?
            GROUP BY jr.id
            ORDER BY avg_match DESC
            LIMIT 10
        ''', (user_id,))
        
        role_performance = cursor.fetchall()
        
        # Get monthly analysis trend
        cursor.execute('''
            SELECT DATE(car.analysis_date) as analysis_date,
                   COUNT(*) as daily_count,
                   AVG(car.overall_match_percentage) as daily_avg_match
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            WHERE cu.user_id = ? AND car.analysis_date >= date('now', '-30 days')
            GROUP BY DATE(car.analysis_date)
            ORDER BY analysis_date
        ''', (user_id,))
        
        analysis_trend = cursor.fetchall()
        
        conn.close()
        
        # Prepare analytics data
        analytics = {
            'active_cv': {
                'id': active_cv['id'] if active_cv else None,
                'filename': active_cv['original_filename'] if active_cv else None,
                'upload_date': active_cv['upload_date'] if active_cv else None,
                'experience_years': active_cv['experience_years'] if active_cv else 0,
                'education_level': active_cv['education_level'] if active_cv else 'Not Specified',
                'skill_count': active_cv['skill_count'] if active_cv else 0
            },
            'analysis_summary': {
                'total_analyses': analysis_stats['total_analyses'] or 0,
                'average_match': round(analysis_stats['avg_match'] or 0, 2),
                'best_match': round(analysis_stats['best_match'] or 0, 2),
                'worst_match': round(analysis_stats['worst_match'] or 0, 2),
                'improvement_potential': round((analysis_stats['best_match'] or 0) - (analysis_stats['avg_match'] or 0), 2)
            },
            'recent_analyses': [
                {
                    'id': analysis['id'],
                    'job_role': analysis['role_name'],
                    'company': analysis['company_name'],
                    'overall_match': analysis['overall_match_percentage'],
                    'skill_match': analysis['skill_match_percentage'],
                    'ats_score': analysis['ats_compatibility_score'],
                    'analysis_date': analysis['analysis_date']
                }
                for analysis in recent_analyses
            ],
            'skill_categories': skill_categories,
            'role_performance': [
                {
                    'role_name': role['role_name'],
                    'role_category': role['role_category'],
                    'average_match': round(role['avg_match'], 2),
                    'analysis_count': role['analysis_count']
                }
                for role in role_performance
            ],
            'analysis_trend': [
                {
                    'date': trend['analysis_date'],
                    'count': trend['daily_count'],
                    'average_match': round(trend['daily_avg_match'], 2)
                }
                for trend in analysis_trend
            ]
        }
        
        return jsonify({
            'success': True,
            'analytics': analytics
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to retrieve analytics: {str(e)}'
        }), 500

@dashboard_bp.route('/skill-insights-data')
@require_auth
def get_skill_insights():
    """Get detailed skill insights and recommendations"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        user_id = session['user_id']
        
        # Get user's active CV skills
        cursor.execute('''
            SELECT pcd.extracted_skills
            FROM parsed_cv_data pcd
            JOIN cv_uploads cu ON pcd.cv_upload_id = cu.id
            WHERE cu.user_id = ? AND cu.is_active = 1
            ORDER BY pcd.parsed_at DESC
            LIMIT 1
        ''', (user_id,))
        
        cv_data = cursor.fetchone()
        
        if not cv_data or not cv_data['extracted_skills']:
            return jsonify({
                'success': False,
                'error': 'No active CV found or no skills extracted'
            }), 404
        
        user_skills = json.loads(cv_data['extracted_skills'])
        
        # Get skill demand analysis (based on job role requirements)
        cursor.execute('''
            SELECT st.skill_name, st.category, st.subcategory,
                   COUNT(jrs.job_role_id) as demand_count,
                   AVG(jrs.importance_weight) as avg_importance
            FROM skills_taxonomy st
            JOIN job_role_skills jrs ON st.id = jrs.skill_id
            GROUP BY st.id
            ORDER BY demand_count DESC, avg_importance DESC
        ''', ())
        
        skill_demand = cursor.fetchall()
        
        # Analyze user's skill portfolio
        user_skill_names = {skill['skill_name'].lower() for skill in user_skills}
        
        skill_insights = {
            'user_skills': user_skills,
            'skill_analysis': {
                'total_skills': len(user_skills),
                'high_confidence_skills': len([s for s in user_skills if s['confidence_score'] > 0.8]),
                'medium_confidence_skills': len([s for s in user_skills if 0.5 <= s['confidence_score'] <= 0.8]),
                'low_confidence_skills': len([s for s in user_skills if s['confidence_score'] < 0.5])
            },
            'market_alignment': [],
            'skill_gaps': [],
            'trending_skills': []
        }
        
        # Analyze market alignment
        for skill_row in skill_demand[:20]:  # Top 20 in-demand skills
            skill_name = skill_row['skill_name']
            has_skill = skill_name.lower() in user_skill_names
            
            skill_insights['market_alignment'].append({
                'skill_name': skill_name,
                'category': skill_row['category'],
                'demand_score': skill_row['demand_count'],
                'importance_score': round(skill_row['avg_importance'], 2),
                'user_has_skill': has_skill,
                'recommendation': 'Maintain proficiency' if has_skill else 'Consider learning'
            })
        
        # Identify skill gaps (high-demand skills user doesn't have)
        for skill_row in skill_demand[:15]:
            skill_name = skill_row['skill_name']
            if skill_name.lower() not in user_skill_names:
                skill_insights['skill_gaps'].append({
                    'skill_name': skill_name,
                    'category': skill_row['category'],
                    'demand_score': skill_row['demand_count'],
                    'learning_priority': 'High' if skill_row['demand_count'] > 5 else 'Medium',
                    'estimated_learning_time': '4-8 weeks'  # Simplified estimate
                })
        
        # Get trending skills (skills with high weights in taxonomy)
        cursor.execute('''
            SELECT skill_name, category, weight
            FROM skills_taxonomy
            WHERE weight >= 0.9
            ORDER BY weight DESC
            LIMIT 10
        ''', ())
        
        trending_skills = cursor.fetchall()
        
        for skill_row in trending_skills:
            skill_name = skill_row['skill_name']
            has_skill = skill_name.lower() in user_skill_names
            
            skill_insights['trending_skills'].append({
                'skill_name': skill_name,
                'category': skill_row['category'],
                'trend_score': skill_row['weight'],
                'user_has_skill': has_skill,
                'status': 'Already proficient' if has_skill else 'Opportunity to learn'
            })
        
        conn.close()
        
        return jsonify({
            'success': True,
            'skill_insights': skill_insights
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to retrieve skill insights: {str(e)}'
        }), 500

CAREER_LEVEL_THRESHOLDS = (
    ('Junior', 0),
    ('Mid', 2),
    ('Senior', 5),
    ('Lead', 8),
    ('Principal', 10),
)


def _classify_career_level(experience_years):
    """Classify current/next career level and years remaining using one threshold policy."""
    try:
        years = float(experience_years or 0)
    except (TypeError, ValueError):
        years = 0.0
    years = max(0.0, years)

    current_idx = 0
    for idx, (_, min_years) in enumerate(CAREER_LEVEL_THRESHOLDS):
        if years >= min_years:
            current_idx = idx

    current_level, _ = CAREER_LEVEL_THRESHOLDS[current_idx]
    if current_idx + 1 < len(CAREER_LEVEL_THRESHOLDS):
        next_level, next_min_years = CAREER_LEVEL_THRESHOLDS[current_idx + 1]
        remaining = max(0.0, next_min_years - years)
        years_required = int(remaining) if remaining.is_integer() else round(remaining, 1)
    else:
        next_level = None
        years_required = 0

    return current_level, next_level, years_required


def _extract_normalized_user_skills(raw_extracted_skills):
    """Extract lowercase normalized skill names from parsed_cv_data JSON."""
    if not raw_extracted_skills:
        return [], set()
    try:
        parsed = json.loads(raw_extracted_skills)
    except (TypeError, ValueError):
        return [], set()
    if not isinstance(parsed, list):
        return [], set()

    raw_items = []
    normalized = set()
    for entry in parsed:
        if isinstance(entry, dict):
            name = entry.get('skill_name')
        elif isinstance(entry, str):
            name = entry
        else:
            name = None
        if isinstance(name, str) and name.strip():
            cleaned = name.strip()
            raw_items.append(cleaned)
            normalized.add(cleaned.lower())
    return raw_items, normalized


def _parse_skill_synonyms(raw_synonyms):
    """Safely parse a taxonomy synonyms JSON array into lowercase strings."""
    if not raw_synonyms:
        return set()
    try:
        parsed = json.loads(raw_synonyms)
    except (TypeError, ValueError):
        return set()
    if not isinstance(parsed, list):
        return set()
    return {item.strip().lower() for item in parsed if isinstance(item, str) and item.strip()}


def _evaluate_role_readiness(role_row, requirements, user_skill_set, is_next_level=False, years_to_readiness=None):
    """Compute a read-only, explainable readiness estimate from role taxonomy requirements."""
    base = {
        'role_id': role_row['id'],
        'role_name': role_row['role_name'],
        'role_category': role_row['role_category'],
        'required_skills_count': len(requirements),
    }
    if is_next_level:
        base['years_to_readiness'] = years_to_readiness

    if not requirements:
        return {
            **base,
            'readiness_available': False,
            'estimated_readiness': None,
            'skill_coverage_percentage': None,
            'matched_skills': [],
            'missing_skills': [],
            'matched_skills_count': 0,
            'missing_skills_count': 0,
            'mandatory_skills_total': 0,
            'mandatory_skills_met': 0,
            'recommendation': 'Readiness unavailable: no role skill requirements configured',
            'explanation': (
                'Role-specific readiness cannot be estimated because no skill '
                'requirements are defined for this role.'
            ),
        }

    total_weight = 0.0
    matched_weight = 0.0
    matched_skills = []
    missing_skills = []
    mandatory_total = 0
    mandatory_met = 0
    mandatory_missing = []

    for req in requirements:
        skill_name = req['skill_name']
        try:
            weight = float(req['importance_weight'])
        except (TypeError, ValueError):
            weight = 1.0
        if weight <= 0:
            weight = 1.0

        is_mandatory = bool(req['is_mandatory'])
        candidates = {skill_name.strip().lower()} | _parse_skill_synonyms(req['synonyms'])
        is_matched = bool(user_skill_set & candidates)

        total_weight += weight
        if is_mandatory:
            mandatory_total += 1

        if is_matched:
            matched_weight += weight
            matched_skills.append(skill_name)
            if is_mandatory:
                mandatory_met += 1
        else:
            missing_skills.append(skill_name)
            if is_mandatory:
                mandatory_missing.append(skill_name)

    coverage = round((matched_weight / total_weight) * 100, 1) if total_weight > 0 else 0.0
    readiness_score = int(round(coverage))

    if readiness_score >= 80 and not mandatory_missing:
        recommendation = (
            'Strong skill foundation for next level'
            if is_next_level
            else 'Strong skill alignment — ready to apply'
        )
    elif mandatory_missing:
        recommendation = f"Missing mandatory skills: {', '.join(mandatory_missing[:3])}"
    elif missing_skills:
        top_missing = ', '.join(missing_skills[:3])
        recommendation = (
            f'Focus on next-level skills: {top_missing}'
            if is_next_level
            else f'Build missing role skills: {top_missing}'
        )
    else:
        recommendation = 'Good alignment with configured role requirements'

    explanation = (
        f'Matched {len(matched_skills)}/{len(requirements)} required skills '
        f'({coverage}% weighted coverage) from role requirements.'
    )
    if mandatory_total > 0:
        explanation += f' Mandatory skills met: {mandatory_met}/{mandatory_total}.'

    return {
        **base,
        'readiness_available': True,
        'estimated_readiness': readiness_score,
        'skill_coverage_percentage': coverage,
        'matched_skills': matched_skills,
        'missing_skills': missing_skills,
        'matched_skills_count': len(matched_skills),
        'missing_skills_count': len(missing_skills),
        'mandatory_skills_total': mandatory_total,
        'mandatory_skills_met': mandatory_met,
        'recommendation': recommendation,
        'explanation': explanation,
    }


def _load_role_requirements_map(cursor, role_ids):
    """Fetch job_role_skills + skills_taxonomy metadata keyed by job_role_id."""
    if not role_ids:
        return {}
    placeholders = ','.join('?' for _ in role_ids)
    cursor.execute(
        f'''
        SELECT jrs.job_role_id, jrs.importance_weight, jrs.is_mandatory,
               st.skill_name, st.synonyms
        FROM job_role_skills jrs
        JOIN skills_taxonomy st ON jrs.skill_id = st.id
        WHERE jrs.job_role_id IN ({placeholders})
        ORDER BY jrs.importance_weight DESC, st.skill_name ASC
        ''',
        tuple(role_ids),
    )
    req_map = {role_id: [] for role_id in role_ids}
    for row in cursor.fetchall():
        req_map.setdefault(row['job_role_id'], []).append(row)
    return req_map


def _sort_role_readiness(entries):
    """Sort available roles by readiness descending, then unavailable roles alphabetically."""
    return sorted(
        entries,
        key=lambda item: (
            0 if item['readiness_available'] else 1,
            -(item['estimated_readiness'] or 0),
            item['role_name'],
        ),
    )


@dashboard_bp.route('/career-progression-data')
@require_auth
def get_career_progression():
    """Get read-only career progression analysis and role-specific readiness estimates."""
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        user_id = session['user_id']

        # Get user's latest parsed profile for their active CV (owner-scoped, read-only)
        cursor.execute('''
            SELECT pcd.experience_years, pcd.education_level, pcd.extracted_skills
            FROM parsed_cv_data pcd
            JOIN cv_uploads cu ON pcd.cv_upload_id = cu.id
            WHERE cu.user_id = ? AND cu.is_active = 1
            ORDER BY pcd.parsed_at DESC, pcd.id DESC
            LIMIT 1
        ''', (user_id,))

        user_profile = cursor.fetchone()

        if not user_profile:
            return jsonify({
                'success': False,
                'error': 'No active CV found'
            }), 404

        raw_years = user_profile['experience_years']
        try:
            experience_years = max(0.0, float(raw_years)) if raw_years is not None else 0.0
        except (TypeError, ValueError):
            experience_years = 0.0
        if experience_years.is_integer():
            experience_years = int(experience_years)

        user_skill_names, user_skill_set = _extract_normalized_user_skills(
            user_profile['extracted_skills']
        )

        # Determine career levels using one consistent threshold policy
        current_level, next_level, years_required = _classify_career_level(experience_years)

        # Get role rows for current level
        cursor.execute('''
            SELECT jr.*
            FROM job_roles jr
            WHERE jr.experience_level = ?
            ORDER BY jr.role_name
        ''', (current_level,))
        current_level_roles = cursor.fetchall()

        # Get role rows for next level (if any)
        next_level_roles = []
        if next_level is not None:
            cursor.execute('''
                SELECT jr.*
                FROM job_roles jr
                WHERE jr.experience_level = ?
                ORDER BY jr.role_name
            ''', (next_level,))
            next_level_roles = cursor.fetchall()

        all_role_ids = [r['id'] for r in current_level_roles] + [r['id'] for r in next_level_roles]
        req_map = _load_role_requirements_map(cursor, all_role_ids)

        current_role_readiness = _sort_role_readiness([
            _evaluate_role_readiness(
                role,
                req_map.get(role['id'], []),
                user_skill_set,
                is_next_level=False,
            )
            for role in current_level_roles
        ])

        next_role_readiness = _sort_role_readiness([
            _evaluate_role_readiness(
                role,
                req_map.get(role['id'], []),
                user_skill_set,
                is_next_level=True,
                years_to_readiness=years_required,
            )
            for role in next_level_roles
        ])

        available_next = [r for r in next_role_readiness if r['readiness_available']]
        skill_gap_estimate = (
            min(r['missing_skills_count'] for r in available_next)
            if available_next
            else None
        )

        # Build grounded recommendations from missing required skills when available
        recommendations = []
        top_missing = []
        for entry in current_role_readiness + next_role_readiness:
            if entry['readiness_available']:
                for skill in entry['missing_skills']:
                    if skill not in top_missing:
                        top_missing.append(skill)
        if top_missing:
            recommendations.append(
                f"Prioritize missing role requirements: {', '.join(top_missing[:5])}"
            )
        if next_level is not None and not available_next:
            recommendations.append(
                f"Role requirements are not yet configured for {next_level} roles; readiness cannot be estimated."
            )
        elif not current_role_readiness or not any(r['readiness_available'] for r in current_role_readiness):
            recommendations.append(
                f"Role requirements are not yet configured for {current_level} roles; readiness cannot be estimated."
            )
        recommendations.extend([
            'Focus on building expertise in your strongest skill areas',
            'Gain experience with leadership and mentoring if targeting senior or lead roles',
            'Consider obtaining relevant certifications and building portfolio projects',
        ])

        progression_plan = {
            'current_status': {
                'level': current_level,
                'experience_years': experience_years,
                'skill_count': len(user_skill_names),
                'education_level': user_profile['education_level'],
            },
            'next_level': {
                'level': next_level,
                'years_required': years_required,
                'skill_gap_estimate': skill_gap_estimate,
            },
            'level_thresholds': {
                level: min_years for level, min_years in CAREER_LEVEL_THRESHOLDS
            },
            'current_level_opportunities': current_role_readiness,
            'next_level_targets': next_role_readiness,
            'development_recommendations': recommendations,
        }

        return jsonify({
            'success': True,
            'career_progression': progression_plan
        })

    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to retrieve career progression: {str(e)}'
        }), 500
    finally:
        if conn is not None:
            conn.close()

@dashboard_bp.route('/skill-insights')
@require_auth
def skill_insights():
    """Skill insights page"""
    return render_template('dashboard/skill_insights.html')

@dashboard_bp.route('/career-progression-page')
@require_auth
def career_progression_page():
    """Career progression page"""
    return render_template('dashboard/career_progression.html')

@dashboard_bp.route('/export-data')
@require_auth
def export_user_data():
    """Export user's CV analysis data"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        user_id = session['user_id']
        
        # Get all user's CV uploads
        cursor.execute('''
            SELECT cu.*, pcd.extracted_skills, pcd.experience_years, pcd.education_level
            FROM cv_uploads cu
            LEFT JOIN parsed_cv_data pcd ON cu.id = pcd.cv_upload_id
            WHERE cu.user_id = ?
            ORDER BY cu.upload_date DESC
        ''', (user_id,))
        
        cvs = cursor.fetchall()
        
        # Get all analyses
        cursor.execute('''
            SELECT car.*, jr.role_name, c.company_name
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            JOIN job_roles jr ON car.job_role_id = jr.id
            LEFT JOIN companies c ON car.company_id = c.id
            WHERE cu.user_id = ?
            ORDER BY car.analysis_date DESC
        ''', (user_id,))
        
        analyses = cursor.fetchall()
        
        conn.close()
        
        # Prepare export data
        export_data = {
            'export_date': datetime.now().isoformat(),
            'user_id': user_id,
            'cvs': [
                {
                    'id': cv['id'],
                    'filename': cv['original_filename'],
                    'upload_date': cv['upload_date'],
                    'is_active': bool(cv['is_active']),
                    'experience_years': cv['experience_years'],
                    'education_level': cv['education_level'],
                    'skills': json.loads(cv['extracted_skills']) if cv['extracted_skills'] else []
                }
                for cv in cvs
            ],
            'analyses': [
                {
                    'id': analysis['id'],
                    'job_role': analysis['role_name'],
                    'company': analysis['company_name'],
                    'overall_match': analysis['overall_match_percentage'],
                    'skill_match': analysis['skill_match_percentage'],
                    'experience_match': analysis['experience_match_percentage'],
                    'ats_score': analysis['ats_compatibility_score'],
                    'analysis_date': analysis['analysis_date']
                }
                for analysis in analyses
            ]
        }
        
        return jsonify({
            'success': True,
            'export_data': export_data
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to export data: {str(e)}'
        }), 500