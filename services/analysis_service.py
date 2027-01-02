"""
Analysis Service - Core business logic for CV analysis and matching
Calculates job readiness, skill gaps, and ATS compatibility scores
"""

import json
import re
from data.database import get_db_connection

class AnalysisService:
    """Service for performing CV analysis against job roles and companies"""
    
    def __init__(self):
        pass
    
    def analyze_cv_for_job_role(self, cv_upload_id, job_role_id, company_id=None):
        """
        Perform comprehensive CV analysis for a specific job role
        Returns detailed analysis with explainable calculations
        """
        try:
            # Get parsed CV data
            cv_data = self._get_cv_data(cv_upload_id)
            if not cv_data:
                raise Exception("CV data not found")
            
            # Get job role requirements
            job_role_data = self._get_job_role_data(job_role_id)
            if not job_role_data:
                raise Exception("Job role not found")
            
            # Get company preferences if specified
            company_data = None
            if company_id:
                company_data = self._get_company_data(company_id, job_role_id)
            
            # Perform skill matching analysis
            skill_analysis = self._analyze_skills_match(cv_data, job_role_data, company_data)
            
            # Calculate experience match
            experience_analysis = self._analyze_experience_match(cv_data, job_role_data)
            
            # Calculate ATS compatibility score
            ats_score = self._calculate_ats_score(cv_data, job_role_data, skill_analysis)
            
            # Calculate overall match percentage
            overall_match = self._calculate_overall_match(skill_analysis, experience_analysis, ats_score)
            
            # Store analysis results
            analysis_id = self._store_analysis_results(
                cv_upload_id, job_role_id, company_id, 
                overall_match, skill_analysis, experience_analysis, ats_score
            )
            
            return {
                'success': True,
                'analysis_id': analysis_id,
                'overall_match_percentage': overall_match,
                'skill_analysis': skill_analysis,
                'experience_analysis': experience_analysis,
                'ats_compatibility_score': ats_score,
                'job_role': job_role_data,
                'company': company_data,
                'cv_summary': {
                    'total_skills': len(cv_data['extracted_skills']),
                    'experience_years': cv_data['experience_years'],
                    'education_level': cv_data['education_level']
                }
            }
            
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    @staticmethod
    def _load_json_list(value):
        """Safely load a JSON list, defaulting to an empty list."""
        if not value:
            return []

        try:
            data = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return []

        return data if isinstance(data, list) else []

    def _get_cv_data(self, cv_upload_id):
        """Retrieve parsed CV data."""
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute('''
            SELECT pcd.*, cu.original_filename
            FROM parsed_cv_data pcd
            JOIN cv_uploads cu ON pcd.cv_upload_id = cu.id
            WHERE pcd.cv_upload_id = ?
            ORDER BY pcd.parsed_at DESC
            LIMIT 1
        ''', (cv_upload_id,))

        result = cursor.fetchone()
        conn.close()

        if result:
            return {
                'id': result['id'],
                'cv_upload_id': result['cv_upload_id'],
                'filename': result['original_filename'],
                'raw_text': result['raw_text'] or '',
                'extracted_skills': self._load_json_list(result['extracted_skills']),
                'experience_years': result['experience_years'],
                'education_level': result['education_level'],
                'certifications': self._load_json_list(result['certifications']),
                'projects': self._load_json_list(result['projects']),
                'tools_technologies': self._load_json_list(result['tools_technologies'])
            }

        return None
    def _get_job_role_data(self, job_role_id):
        """Retrieve job role data with required skills"""
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get job role basic info
        cursor.execute('''
            SELECT * FROM job_roles WHERE id = ?
        ''', (job_role_id,))
        
        job_role = cursor.fetchone()
        if not job_role:
            conn.close()
            return None
        
        # Get required skills for this role
        cursor.execute('''
            SELECT jrs.*, st.skill_name, st.category, st.subcategory
            FROM job_role_skills jrs
            JOIN skills_taxonomy st ON jrs.skill_id = st.id
            WHERE jrs.job_role_id = ?
            ORDER BY jrs.importance_weight DESC
        ''', (job_role_id,))
        
        required_skills = cursor.fetchall()
        conn.close()
        
        return {
            'id': job_role['id'],
            'role_name': job_role['role_name'],
            'role_category': job_role['role_category'],
            'experience_level': job_role['experience_level'],
            'description': job_role['description'],
            'required_skills': [dict(skill) for skill in required_skills]
        }
    
    def _get_company_data(self, company_id, job_role_id):
        """Retrieve company data with skill preferences"""
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get company basic info
        cursor.execute('''
            SELECT * FROM companies WHERE id = ?
        ''', (company_id,))
        
        company = cursor.fetchone()
        if not company:
            conn.close()
            return None
        
        # Get company skill preferences for this role
        cursor.execute('''
            SELECT csp.*, st.skill_name, st.category, st.subcategory
            FROM company_skill_preferences csp
            JOIN skills_taxonomy st ON csp.skill_id = st.id
            WHERE csp.company_id = ? AND csp.job_role_id = ?
            ORDER BY csp.preference_weight DESC
        ''', (company_id, job_role_id))
        
        skill_preferences = cursor.fetchall()
        conn.close()
        
        return {
            'id': company['id'],
            'company_name': company['company_name'],
            'industry': company['industry'],
            'company_size': company['company_size'],
            'tech_stack_focus': json.loads(company['tech_stack_focus']),
            'skill_preferences': [dict(pref) for pref in skill_preferences]
        }
    
    def _analyze_skills_match(self, cv_data, job_role_data, company_data=None):
        """Analyze skill matching with more realistic and industry-standard calculations"""
        cv_skills = cv_data['extracted_skills']
        required_skills = job_role_data['required_skills']
        
        # Create skill lookup for CV skills
        cv_skill_lookup = {skill['skill_name'].lower(): skill for skill in cv_skills}
        
        matched_skills = []
        missing_skills = []
        partial_skills = []
        
        total_required_weight = sum(skill['importance_weight'] for skill in required_skills)
        matched_weight = 0
        
        # More realistic skill matching
        for required_skill in required_skills:
            skill_name = required_skill['skill_name']
            importance_weight = required_skill['importance_weight']
            is_mandatory = required_skill['is_mandatory']
            
            # Check for exact match
            if skill_name.lower() in cv_skill_lookup:
                cv_skill = cv_skill_lookup[skill_name.lower()]
                match_strength = cv_skill['confidence_score']
                
                matched_skills.append({
                    'skill_name': skill_name,
                    'category': required_skill['category'],
                    'importance_weight': importance_weight,
                    'cv_confidence': cv_skill['confidence_score'],
                    'match_strength': match_strength,
                    'is_mandatory': is_mandatory
                })
                
                matched_weight += importance_weight * match_strength
                
            else:
                # Check for partial matches (similar skills in same category)
                partial_match = self._find_partial_skill_match(
                    skill_name, required_skill['category'], cv_skills
                )
                
                if partial_match:
                    partial_skills.append({
                        'required_skill': skill_name,
                        'cv_skill': partial_match['skill_name'],
                        'category': required_skill['category'],
                        'importance_weight': importance_weight,
                        'partial_match_score': partial_match['confidence_score'] * 0.6,  # Increased from 0.5
                        'is_mandatory': is_mandatory
                    })
                    
                    matched_weight += importance_weight * (partial_match['confidence_score'] * 0.6)
                else:
                    missing_skills.append({
                        'skill_name': skill_name,
                        'category': required_skill['category'],
                        'importance_weight': importance_weight,
                        'is_mandatory': is_mandatory,
                        'proficiency_required': required_skill['proficiency_required']
                    })
        
        # Calculate skill match percentage with more realistic approach
        if total_required_weight > 0:
            base_skill_percentage = (matched_weight / total_required_weight * 100)
        else:
            base_skill_percentage = 0
        
        # Bonus for having extra relevant skills not in requirements
        extra_skills_bonus = min(10, len(cv_skills) * 0.5)  # Up to 10% bonus
        
        # Penalty reduction for missing non-mandatory skills
        non_mandatory_missing = [s for s in missing_skills if not s['is_mandatory']]
        mandatory_missing = [s for s in missing_skills if s['is_mandatory']]
        
        # Harsh penalty only for missing mandatory skills
        mandatory_penalty = len(mandatory_missing) * 15  # 15% penalty per mandatory skill
        non_mandatory_penalty = len(non_mandatory_missing) * 3  # Only 3% penalty per non-mandatory
        
        # Calculate final skill percentage
        skill_match_percentage = base_skill_percentage + extra_skills_bonus - mandatory_penalty - non_mandatory_penalty
        
        # Apply company preferences if available
        company_adjustment = 0
        if company_data and company_data['skill_preferences']:
            company_adjustment = self._calculate_company_skill_adjustment(
                cv_skills, company_data['skill_preferences']
            )
        
        final_skill_percentage = max(0, min(100, skill_match_percentage + company_adjustment))
        
        # If someone has ANY matched skills, minimum should be 15%
        if len(matched_skills) > 0 and final_skill_percentage < 15:
            final_skill_percentage = 15
        
        return {
            'skill_match_percentage': round(final_skill_percentage, 2),
            'base_match_percentage': round(base_skill_percentage, 2),
            'company_adjustment': round(company_adjustment, 2),
            'extra_skills_bonus': round(extra_skills_bonus, 2),
            'matched_skills': matched_skills,
            'missing_skills': missing_skills,
            'partial_skills': partial_skills,
            'total_required_skills': len(required_skills),
            'matched_count': len(matched_skills),
            'missing_count': len(missing_skills),
            'partial_count': len(partial_skills),
            'mandatory_skills_met': self._check_mandatory_skills(matched_skills, required_skills)
        }
    
    def _find_partial_skill_match(self, required_skill, category, cv_skills):
        """Find partial matches for skills in the same category"""
        for cv_skill in cv_skills:
            if (cv_skill['category'].lower() == category.lower() and 
                cv_skill['confidence_score'] > 0.3):
                # Simple similarity check
                if self._calculate_skill_similarity(required_skill, cv_skill['skill_name']) > 0.6:
                    return cv_skill
        return None
    
    def _calculate_skill_similarity(self, skill1, skill2):
        """Calculate similarity between two skill names"""
        # Simple Jaccard similarity for now
        set1 = set(skill1.lower().split())
        set2 = set(skill2.lower().split())
        
        intersection = len(set1.intersection(set2))
        union = len(set1.union(set2))
        
        return intersection / union if union > 0 else 0
    
    def _calculate_company_skill_adjustment(self, cv_skills, company_preferences):
        """Calculate adjustment based on company skill preferences"""
        cv_skill_lookup = {skill['skill_name'].lower(): skill for skill in cv_skills}
        
        bonus_points = 0
        total_preference_weight = sum(pref['preference_weight'] for pref in company_preferences)
        
        for preference in company_preferences:
            skill_name = preference['skill_name']
            preference_weight = preference['preference_weight']
            
            if skill_name.lower() in cv_skill_lookup:
                cv_skill = cv_skill_lookup[skill_name.lower()]
                bonus_points += preference_weight * cv_skill['confidence_score'] * 5  # Max 5% bonus per skill
        
        return min(15, bonus_points)  # Cap at 15% bonus
    
    def _check_mandatory_skills(self, matched_skills, required_skills):
        """Check if all mandatory skills are met"""
        mandatory_skills = [skill for skill in required_skills if skill['is_mandatory']]
        matched_skill_names = {skill['skill_name'].lower() for skill in matched_skills}
        
        for mandatory_skill in mandatory_skills:
            if mandatory_skill['skill_name'].lower() not in matched_skill_names:
                return False
        
        return True
    
    def _analyze_experience_match(self, cv_data, job_role_data):
        """Analyze experience level match with more realistic scoring"""
        cv_experience = cv_data['experience_years']
        required_level = job_role_data['experience_level']
        
        # Define experience ranges with more realistic expectations
        experience_ranges = {
            'Junior': (0, 3),      # 0-3 years (more flexible)
            'Mid': (2, 6),         # 2-6 years (overlap with Junior)
            'Senior': (4, 10),     # 4-10 years (overlap with Mid)
            'Lead': (6, 15),       # 6-15 years (overlap with Senior)
            'Principal': (8, 20)   # 8+ years
        }
        
        required_range = experience_ranges.get(required_level, (0, 3))
        min_exp, max_exp = required_range
        
        if min_exp <= cv_experience <= max_exp:
            # Perfect fit - but give some variation based on position within range
            if cv_experience == 0 and min_exp == 0:
                experience_percentage = 85  # Entry level gets 85%
            else:
                # Scale within the range (90-100%)
                range_position = (cv_experience - min_exp) / (max_exp - min_exp) if max_exp > min_exp else 1
                experience_percentage = 90 + (range_position * 10)
            status = 'Excellent fit'
            
        elif cv_experience < min_exp:
            # Under-experienced - but not as harsh
            gap = min_exp - cv_experience
            if gap <= 1:
                experience_percentage = 75  # Only 1 year short = 75%
            elif gap <= 2:
                experience_percentage = 60  # 2 years short = 60%
            else:
                experience_percentage = max(30, 80 - (gap * 15))  # Minimum 30%
            status = 'Slightly under-experienced'
            
        else:
            # Over-experienced - much less penalty
            excess = cv_experience - max_exp
            if excess <= 2:
                experience_percentage = 95  # Slight over-qualification is good
            elif excess <= 5:
                experience_percentage = 85  # Still very good
            else:
                experience_percentage = max(70, 90 - (excess * 3))  # Minimum 70%
            status = 'Highly experienced'
        
        return {
            'experience_match_percentage': round(experience_percentage, 2),
            'cv_experience_years': cv_experience,
            'required_level': required_level,
            'required_range': f"{min_exp}-{max_exp} years",
            'status': status,
            'gap_years': max(0, min_exp - cv_experience) if cv_experience < min_exp else 0
        }
    
    def _calculate_ats_score(self, cv_data, job_role_data, skill_analysis):
        """Calculate ATS (Applicant Tracking System) compatibility score with realistic expectations"""
        score_components = {}
        
        # 1. Keyword density (35% weight) - reduced from 40%
        keyword_score = self._calculate_keyword_density_score(cv_data, job_role_data)
        score_components['keyword_density'] = keyword_score
        
        # 2. Skill relevance (40% weight) - increased from 35%
        skill_relevance_score = skill_analysis['skill_match_percentage']
        score_components['skill_relevance'] = skill_relevance_score
        
        # 3. Format compatibility (15% weight) - same
        format_score = self._calculate_format_score(cv_data)
        score_components['format_compatibility'] = format_score
        
        # 4. Content structure (10% weight) - same
        structure_score = self._calculate_structure_score(cv_data)
        score_components['content_structure'] = structure_score
        
        # Calculate weighted ATS score
        ats_score = (
            keyword_score * 0.35 +
            skill_relevance_score * 0.40 +
            format_score * 0.15 +
            structure_score * 0.10
        )
        
        # More realistic ATS scoring - if you have relevant skills, you should pass basic ATS
        if skill_relevance_score > 30:
            ats_score = max(ats_score, 40)  # Minimum 40% if you have some relevant skills
        
        if skill_relevance_score > 60:
            ats_score = max(ats_score, 60)  # Minimum 60% if you have good skill match
        
        return {
            'ats_compatibility_score': round(min(100, ats_score), 2),
            'score_components': score_components,
            'recommendations': self._generate_ats_recommendations(score_components)
        }
    
    def _calculate_keyword_density_score(self, cv_data, job_role_data):
        """Calculate keyword density score for ATS with more realistic expectations"""
        cv_text = cv_data.get('raw_text', '').lower()
        required_skills = job_role_data['required_skills']
        
        if not cv_text or not required_skills:
            return 0
        
        total_keywords = len(required_skills)
        found_keywords = 0
        weighted_found = 0
        total_weight = 0
        
        for skill in required_skills:
            skill_name = skill['skill_name'].lower()
            importance_weight = skill['importance_weight']
            total_weight += importance_weight
            
            # Check for skill name and common variations
            skill_variations = [
                skill_name,
                skill_name.replace(' ', ''),
                skill_name.replace('.', ''),
                skill_name.replace('-', ' ')
            ]
            
            found = False
            for variation in skill_variations:
                if variation in cv_text:
                    found = True
                    break
            
            if found:
                found_keywords += 1
                weighted_found += importance_weight
        
        # Calculate both simple and weighted ratios
        simple_ratio = (found_keywords / total_keywords * 100) if total_keywords > 0 else 0
        weighted_ratio = (weighted_found / total_weight * 100) if total_weight > 0 else 0
        
        # Use the better of the two ratios, but cap it reasonably
        keyword_score = max(simple_ratio, weighted_ratio)
        
        # More realistic expectations - if you have 50% of keywords, that's pretty good
        if keyword_score >= 50:
            keyword_score = min(100, keyword_score * 1.2)  # Boost good scores
        elif keyword_score >= 30:
            keyword_score = min(100, keyword_score * 1.1)  # Slight boost for decent scores
        
        return keyword_score
    
    def _calculate_format_score(self, cv_data):
        """Calculate format compatibility score with more realistic expectations"""
        # Basic format scoring based on text structure
        text = cv_data.get('raw_text', '')
        
        score = 60  # More generous base score
        
        # Check for common CV sections
        sections = ['experience', 'education', 'skills', 'projects']
        sections_found = 0
        for section in sections:
            if section in text.lower():
                sections_found += 1
                score += 8  # 8 points per section found
        
        # Check for proper formatting indicators
        if len(text) > 300:  # Adequate length (reduced from 500)
            score += 8
        if len(text.split('\n')) > 5:  # Multiple lines/sections (reduced from 10)
            score += 7
        
        # Bonus for having contact information patterns
        if re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', text):
            score += 5  # Email found
        
        if re.search(r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', text):
            score += 5  # Phone number found
        
        return min(100, score)
    
    def _calculate_structure_score(self, cv_data):
        """Calculate content structure score with more realistic expectations"""
        score = 50  # More generous base score
        
        # Check for extracted data quality
        if cv_data['extracted_skills'] and len(cv_data['extracted_skills']) > 0:
            score += 20  # Good skill extraction
            if len(cv_data['extracted_skills']) > 5:
                score += 10  # Many skills found
        
        if cv_data['experience_years'] > 0:
            score += 15  # Experience detected
        
        if cv_data['education_level'] != 'Not Specified':
            score += 10  # Education found
        
        if cv_data['projects'] and len(cv_data['projects']) > 0:
            score += 5  # Projects mentioned
        
        return min(100, score)
    
    def _generate_ats_recommendations(self, score_components):
        """Generate ATS improvement recommendations"""
        recommendations = []
        
        if score_components['keyword_density'] < 60:
            recommendations.append("Include more job-relevant keywords in your CV")
        
        if score_components['skill_relevance'] < 70:
            recommendations.append("Highlight skills that match the job requirements")
        
        if score_components['format_compatibility'] < 80:
            recommendations.append("Improve CV formatting and structure")
        
        if score_components['content_structure'] < 80:
            recommendations.append("Add more detailed project and experience descriptions")
        
        return recommendations
    
    def _calculate_overall_match(self, skill_analysis, experience_analysis, ats_score):
        """Calculate overall job match percentage with realistic weighting"""
        
        # More realistic weighting - skills are most important
        skill_weight = 0.60  # Increased from 0.50
        experience_weight = 0.25  # Reduced from 0.30
        ats_weight = 0.15  # Reduced from 0.20
        
        skill_score = skill_analysis['skill_match_percentage']
        experience_score = experience_analysis['experience_match_percentage']
        ats_score_value = ats_score['ats_compatibility_score']
        
        # Apply minimum thresholds to avoid unrealistically low scores
        # If someone has ANY relevant skills, they should get at least 20% overall
        base_score = max(20, skill_score * 0.4) if skill_score > 0 else 0
        
        # Calculate weighted score
        weighted_score = (
            skill_score * skill_weight +
            experience_score * experience_weight +
            ats_score_value * ats_weight
        )
        
        # Ensure overall score is never lower than the highest component score
        # This makes logical sense - if you're 80% skill match, overall can't be 20%
        max_component = max(skill_score, experience_score, ats_score_value)
        
        # Final score is the higher of weighted calculation or 70% of max component
        final_score = max(weighted_score, max_component * 0.7, base_score)
        
        # Cap at 100%
        return round(min(100, final_score), 2)
    
    def _store_analysis_results(self, cv_upload_id, job_role_id, company_id, 
                               overall_match, skill_analysis, experience_analysis, ats_score):
        """Store analysis results in database"""
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO cv_analysis_results 
            (cv_upload_id, job_role_id, company_id, overall_match_percentage,
             skill_match_percentage, experience_match_percentage, ats_compatibility_score,
             matched_skills, missing_skills, partial_skills)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            cv_upload_id, job_role_id, company_id, overall_match,
            skill_analysis['skill_match_percentage'],
            experience_analysis['experience_match_percentage'],
            ats_score['ats_compatibility_score'],
            json.dumps(skill_analysis['matched_skills']),
            json.dumps(skill_analysis['missing_skills']),
            json.dumps(skill_analysis['partial_skills'])
        ))
        
        analysis_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        return analysis_id
    
    def get_user_cv_analyses(self, user_id, limit=10):
        """Get recent CV analyses for a user"""
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT car.*, jr.role_name, c.company_name, cu.original_filename
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            JOIN job_roles jr ON car.job_role_id = jr.id
            LEFT JOIN companies c ON car.company_id = c.id
            WHERE cu.user_id = ?
            ORDER BY car.analysis_date DESC
            LIMIT ?
        ''', (user_id, limit))
        
        results = cursor.fetchall()
        conn.close()
        
        return [dict(result) for result in results]