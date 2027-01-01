"""
CV Essentials Compliance Service - Strict ATS-Style CV Evaluation
Evaluates only what is explicitly present in uploaded CV text
No inference, guessing, or assumptions allowed
"""

import re
import json
from data.database import get_db_connection
from services.openrouter_cv_service import OpenRouterCVService

class CVEssentialsComplianceService:
    """
    Service for evaluating CV compliance with minimum professional standards
    
    Weight Distribution (Total: 100 points max):
    - Contact Information: 15 points (13 core + 2 bonus)
      * Full Name: 4 points
      * Email: 4 points
      * Phone: 3 points
      * Location: 2 points
      * GitHub: +1 bonus
      * LinkedIn: +1 bonus
    - Education: 20 points
    - Skills: 20 points
    - Experience/Projects: 20 points (20 for both, 15 for one, 0 for none)
    - ATS Structure: 20 points
    - Certifications: 5 points (bonus-based)
      * Section Present: 2 points
      * Top Company Certification: 3 points
    
    Total Maximum: 100 points
    Note: Final score is always capped at 100% to ensure compliance with standard percentage scale
    """
    
    def __init__(self):
        # Regex patterns for detection
        self.email_pattern = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b')
        self.phone_pattern = re.compile(r'[\+]?[1-9]?[0-9]{7,15}')
        
        # Section heading patterns
        self.education_patterns = [
            r'\b(education|academic|qualification|degree|university|college)\b',
            r'\b(educational background|academic background)\b'
        ]
        
        self.skills_patterns = [
            r'\b(skills|technical skills|core skills|key skills|competencies)\b',
            r'\b(technologies|programming languages|tools)\b'
        ]
        
        self.experience_patterns = [
            r'\b(experience|work experience|professional experience|employment)\b',
            r'\b(career|work history|job history)\b'
        ]
        
        self.projects_patterns = [
            r'\b(projects|personal projects|academic projects|key projects)\b',
            r'\b(project work|portfolio)\b'
        ]
        
        self.certification_patterns = [
            r'\b(certifications?|certificates?|credentials?|licenses?)\b',
            r'\b(certified|certification)\b'
        ]
        
        # Recognized certification providers
        self.recognized_companies = {
            # Cloud Providers
            'aws', 'amazon web services', 'microsoft', 'azure', 'google cloud', 'gcp', 'google',
            'oracle', 'ibm', 'salesforce', 'sap', 'cisco', 'vmware', 'red hat', 'redhat',
            
            # Tech Companies
            'adobe', 'autodesk', 'apple', 'meta', 'facebook', 'comptia', 'pmi', 'scrum.org',
            'scaled agile', 'safe', 'togaf', 'itil', 'prince2', 'pmp',
            
            # Learning Platforms
            'coursera', 'udacity', 'edx', 'udemy', 'pluralsight', 'linkedin learning',
            'nptel', 'infosys springboard', 'infosys', 'tcs ion', 'tcs', 'wipro',
            'great learning', 'simplilearn', 'upgrad', 'scaler', 'coding ninjas',
            
            # Universities & Institutions
            'stanford', 'mit', 'harvard', 'iit', 'iiit', 'nit', 'bits',
            
            # Professional Bodies
            'ieee', 'acm', 'isaca', 'isc2', 'cisa', 'cissp', 'ceh', 'oscp'
        }
    
    def evaluate_cv_compliance(self, cv_upload_id):
        """
        Evaluate CV compliance using deterministic rubric scoring with AI enrichment
        and automatic rule-based fallback when AI is unavailable.
        """
        try:
            # Get CV data
            cv_data = self._get_cv_data(cv_upload_id)
            if not cv_data:
                return {
                    'success': False,
                    'error': 'CV data not found in database'
                }

            # Check if CV has extracted text
            cv_text = cv_data.get('extracted_text', '')
            if not cv_text:
                return {
                    'success': False,
                    'error': 'CV text not found. The CV may not have been processed yet.'
                }

            if len(cv_text.strip()) < 50:
                return {
                    'success': False,
                    'error': 'CV analysis failed - insufficient or unreadable text content (less than 50 characters)'
                }

            # Compute deterministic rule-based rubric evaluation
            contact_score, contact_details = self._evaluate_contact_info(cv_text, cv_data)
            education_score, education_details = self._evaluate_education_section(cv_text)
            skills_score, skills_details = self._evaluate_skills_section(cv_text, cv_data)
            experience_score, experience_details = self._evaluate_experience_projects(cv_text)
            ats_score, ats_details = self._evaluate_ats_structure(cv_text)
            cert_score, cert_details = self._evaluate_certifications(cv_text, cv_data)

            rule_based_score = int(max(0, min(100, round(
                contact_score
                + education_score
                + skills_score
                + experience_score
                + ats_score
                + cert_score
            ))))

            section_scores = {
                'contact': {'score': contact_score, 'max_score': 15},
                'education': {'score': education_score, 'max_score': 20},
                'skills': {'score': skills_score, 'max_score': 20},
                'experience_projects': {'score': experience_score, 'max_score': 20},
                'ats_structure': {'score': ats_score, 'max_score': 20},
                'certifications': {'score': cert_score, 'max_score': 5},
            }

            checklist = self._generate_section_checklist(
                contact_details,
                education_details,
                skills_details,
                experience_details,
                ats_details,
                cert_details,
            )
            missing_essentials = self._generate_missing_essentials(
                contact_details,
                education_details,
                skills_details,
                experience_details,
                cert_details,
            )
            improvement_tips = self._generate_improvement_tips(missing_essentials)

            rule_based_status = self._get_readiness_status(rule_based_score)
            fallback_ai = self._build_rule_based_fallback_analysis(
                rule_based_score=rule_based_score,
                status=rule_based_status,
                section_scores=section_scores,
                contact=contact_details,
                education=education_details,
                skills=skills_details,
                experience=experience_details,
                ats=ats_details,
                certifications=cert_details,
                checklist=checklist,
                missing_essentials=missing_essentials,
                improvement_tips=improvement_tips,
            )

            rule_based_context = {
                'cv_filename': cv_data.get('original_filename', 'Unknown'),
                'rule_based_score': rule_based_score,
                'section_scores': section_scores,
                'missing_essentials': missing_essentials,
                'improvement_tips': improvement_tips,
                'section_details': {
                    'contact': contact_details,
                    'education': education_details,
                    'skills': skills_details,
                    'experience_projects': experience_details,
                    'ats_structure': ats_details,
                    'certifications': cert_details,
                },
            }

            # AI-based deep compliance analysis enriched with rule-based context
            try:
                ai_service = OpenRouterCVService()
                ai_analysis = ai_service.analyze_cv_compliance(
                    cv_text,
                    rule_based_context,
                )
                if not isinstance(ai_analysis, dict):
                    ai_analysis = {'ai_available': False}
            except Exception:
                ai_analysis = {'ai_available': False}

            raw_ai_score = ai_analysis.get('ats_readiness_score')
            ai_available = bool(ai_analysis.get('ai_available'))
            has_valid_ai_score = (
                isinstance(raw_ai_score, (int, float))
                and not isinstance(raw_ai_score, bool)
            )

            if ai_available and has_valid_ai_score:
                final_score = int(max(0, min(100, round(raw_ai_score))))
                score_source = 'ai'
                merged_ai = dict(ai_analysis)
                if not merged_ai.get('checklist'):
                    merged_ai['checklist'] = checklist
                if not merged_ai.get('critical_gaps') and missing_essentials:
                    merged_ai['critical_gaps'] = list(missing_essentials)
                if not merged_ai.get('recommended_actions') and fallback_ai['recommended_actions']:
                    merged_ai['recommended_actions'] = fallback_ai['recommended_actions']
            else:
                final_score = rule_based_score
                score_source = 'rule_based'
                merged_ai = dict(fallback_ai)
                if ai_available:
                    # Preserve non-empty AI narrative fields even if score was missing
                    merged_ai['ai_available'] = True
                    for key in (
                        'overall_assessment',
                        'full_summary',
                        'strengths',
                        'critical_gaps',
                        'checklist',
                        'section_feedback',
                        'ats_issues',
                        'recommended_actions',
                    ):
                        value = ai_analysis.get(key)
                        if value:
                            merged_ai[key] = value
                else:
                    merged_ai['ai_available'] = False

            status = self._get_readiness_status(final_score)

            return {
                'success': True,
                'compliance': {
                    'final_score': final_score,
                    'rule_based_score': rule_based_score,
                    'score_source': score_source,
                    'status': status,
                    'section_scores': section_scores,
                    'checklist': checklist,
                    'missing_essentials': missing_essentials,
                    'improvement_tips': improvement_tips,
                    'ai_analysis': merged_ai,
                    'analysis_timestamp': cv_data.get('upload_date'),
                    'cv_filename': cv_data.get('original_filename', 'Unknown')
                }
            }

        except Exception as e:
            return {
                'success': False,
                'error': f'CV compliance evaluation failed: {str(e)}'
            }

    @staticmethod
    def _get_readiness_status(score):
        """Map a 0-100 compliance score to a readiness status label."""
        if score < 50:
            return "Needs major improvement"
        if score < 75:
            return "Moderate readiness"
        return "High ATS readiness"

    def _build_rule_based_fallback_analysis(
        self,
        rule_based_score,
        status,
        section_scores,
        contact,
        education,
        skills,
        experience,
        ats,
        certifications,
        checklist,
        missing_essentials,
        improvement_tips,
    ):
        """Format deterministic evaluation output to match the dashboard UI contract."""
        strengths = []
        if contact['core_score'] >= 13:
            strengths.append("Complete core contact information detected (name, email, phone, location).")
        elif contact['core_score'] >= 8:
            strengths.append("Key contact details (such as name/email/phone) are present.")
        if education['section_exists'] and education['degree_name'] and education['institution_name'] and education['year_duration']:
            strengths.append("Education section includes degree, institution, and graduation timeline.")
        if skills['minimum_skills']:
            strengths.append(f"Skills section lists {skills['skills_count']} technical skills.")
        if experience['experience_valid'] and experience['projects_valid']:
            strengths.append("Both work experience and project sections are present with details.")
        elif experience['experience_valid']:
            strengths.append("Work experience section includes role, description, and duration.")
        elif experience['projects_valid']:
            strengths.append("Projects section includes project details and descriptions.")
        if section_scores['ats_structure']['score'] >= 14:
            strengths.append("CV structure is ATS-friendly with clear headings and formatting.")
        if certifications.get('has_top_company_cert'):
            strengths.append("Includes certification from a recognized provider.")

        ats_issues = []
        for dup in ats.get('duplicate_sections', []):
            ats_issues.append(f"Duplicate section detected: {dup}")
        ats_issues.extend(ats.get('flow_issues', []))
        ats_issues.extend(ats.get('format_issues', []))

        high_priority_categories = {'Contact Information', 'Education', 'Skills Section', 'Experience/Projects'}
        low_priority_categories = {'Professional Presence (Optional)', 'Certifications (Bonus)'}
        recommended_actions = []
        for category, tips in improvement_tips.items():
            if category in high_priority_categories:
                priority = 'High'
            elif category in low_priority_categories:
                priority = 'Low'
            else:
                priority = 'Medium'
            for tip in tips:
                recommended_actions.append({
                    'priority': priority,
                    'action': tip,
                    'why': f"Improves {category} compliance.",
                })

        section_feedback = {
            'summary': f"Rule-based compliance score is {rule_based_score}/100 ({status}).",
            'experience': (
                "Work experience details detected."
                if experience['experience_valid']
                else "Add role title, duration, and achievement descriptions under Experience."
            ),
            'skills': (
                f"{skills['skills_count']} skills detected in Skills section."
                if skills['skills_count'] > 0
                else "Add a dedicated Skills section with at least 5 relevant skills."
            ),
            'education': (
                "Education includes degree, institution, and year."
                if education['degree_name'] and education['institution_name'] and education['year_duration']
                else "Include degree name, institution, and graduation year/duration."
            ),
            'projects': (
                "Projects section contains structured project descriptions."
                if experience['projects_valid']
                else "Add academic or personal projects with brief descriptions and technologies."
            ),
            'ats_format': (
                f"ATS structure scored {section_scores['ats_structure']['score']}/20 "
                f"({ats.get('headings_count', 0)} headings, {ats.get('bullets_count', 0)} bullets)."
            ),
        }

        full_summary = (
            f"Deterministic rule-based evaluation scored this CV {rule_based_score}/100 ({status}): "
            f"Contact {section_scores['contact']['score']}/15, "
            f"Education {section_scores['education']['score']}/20, "
            f"Skills {section_scores['skills']['score']}/20, "
            f"Experience/Projects {section_scores['experience_projects']['score']}/20, "
            f"ATS Structure {section_scores['ats_structure']['score']}/20, and "
            f"Certifications {section_scores['certifications']['score']}/5."
        )

        return {
            'ai_available': False,
            'overall_assessment': (
                f"Rule-based compliance score: {rule_based_score}/100 ({status}). "
                "AI analysis was unavailable in this run."
            ),
            'full_summary': full_summary,
            'ats_readiness_score': rule_based_score,
            'strengths': strengths,
            'critical_gaps': list(missing_essentials),
            'checklist': checklist,
            'section_feedback': section_feedback,
            'ats_issues': ats_issues,
            'recommended_actions': recommended_actions,
        }

    def _get_cv_data(self, cv_upload_id):
        """Get CV data with the latest parsed snapshot from database"""
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute('''
            SELECT cu.*, pcd.raw_text as extracted_text, pcd.extracted_skills
            FROM cv_uploads cu
            LEFT JOIN parsed_cv_data pcd ON cu.id = pcd.cv_upload_id
            WHERE cu.id = ?
            ORDER BY pcd.parsed_at DESC, pcd.id DESC
            LIMIT 1
        ''', (cv_upload_id,))

        cv_data = cursor.fetchone()
        conn.close()

        if cv_data:
            return dict(cv_data)
        return None
    
    def _evaluate_contact_info(self, cv_text, cv_data):
        """
        Evaluate contact information using 13 + 1 + 1 model (max 15 points)
        Core Contact: 13 points (Full Name: 4, Email: 4, Phone: 3, Location: 2)
        Professional Presence Bonus: +2 points max (GitHub: +1, LinkedIn: +1)
        """
        details = {
            'core_contact': {
                'full_name': False,
                'email': False,
                'phone': False,
                'location': False
            },
            'professional_presence': {
                'github': False,
                'linkedin': False
            },
            'core_score': 0,
            'bonus_score': 0
        }
        
        # === CORE CONTACT INFORMATION (MAX 13 POINTS) ===
        
        # 1. Full Name (4 points) - At least 2 consecutive capitalized words
        filename = cv_data.get('original_filename', '')
        if filename:
            # Extract name from filename (common pattern)
            name_from_file = re.sub(r'[_\-\.]', ' ', filename.replace('.pdf', '').replace('.docx', ''))
            if len(name_from_file.split()) >= 2:
                details['core_contact']['full_name'] = True
        
        # Also check first few lines for name pattern
        if not details['core_contact']['full_name']:
            lines = cv_text.split('\n')[:5]
            for line in lines:
                line = line.strip()
                # Check for 2+ capitalized words, reasonable length, no digits
                words = line.split()
                if len(words) >= 2 and len(line) < 50 and not any(char.isdigit() for char in line):
                    # Check if words are capitalized
                    capitalized_words = [w for w in words if w and w[0].isupper()]
                    if len(capitalized_words) >= 2:
                        # Exclude lines with contact keywords
                        if not any(keyword in line.lower() for keyword in ['email', 'phone', 'address', 'linkedin', 'github']):
                            details['core_contact']['full_name'] = True
                            break
        
        # 2. Email (4 points) - Valid email regex
        if self.email_pattern.search(cv_text):
            details['core_contact']['email'] = True
        
        # 3. Phone Number (3 points) - 10-15 digits
        phone_patterns = [
            r'[\+]?[1-9]?[0-9]{7,15}',  # Original pattern
            r'[\+]?91[-\s]?[0-9X]{10}',  # India specific with X masking
            r'phone:\s*[\+]?[0-9X\-\s]{10,15}',  # Phone: label
            r'[\+]?[0-9]{1,4}[-\s]?[0-9X\-\s]{8,12}'  # General international
        ]
        
        for pattern in phone_patterns:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['core_contact']['phone'] = True
                break
        
        # 4. Location (2 points) - City, State, or Country text
        location_keywords = [
            r'\b(bangalore|mumbai|delhi|hyderabad|chennai|pune|kolkata|ahmedabad|noida|gurgaon)\b',
            r'\b(india|usa|uk|canada|australia|singapore|germany|france|japan|china)\b',
            r'\b(california|texas|new york|florida|washington|maharashtra|karnataka|tamil nadu)\b',
            r'\b(address|location|based in|residing in|city)\b'
        ]
        
        for pattern in location_keywords:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['core_contact']['location'] = True
                break
        
        # Calculate core contact score
        core_score = 0
        if details['core_contact']['full_name']:
            core_score += 4
        if details['core_contact']['email']:
            core_score += 4
        if details['core_contact']['phone']:
            core_score += 3
        if details['core_contact']['location']:
            core_score += 2
        
        details['core_score'] = core_score
        
        # === PROFESSIONAL PRESENCE BONUS (MAX 2 POINTS) ===
        
        # GitHub Profile (+1 point)
        github_patterns = [
            r'github\.com/[\w\-\.]+',
            r'https?://github\.com/[\w\-\.]+',
            r'\bgithub\s*:\s*[\w\-\.]+',
            r'\bgithub\s*profile\s*:\s*[\w\-\.]+',
            r'github\.io'
        ]
        
        for pattern in github_patterns:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['professional_presence']['github'] = True
                break
        
        # LinkedIn Profile (+1 point)
        linkedin_patterns = [
            r'linkedin\.com/in/[\w\-\.]+',
            r'https?://(?:www\.)?linkedin\.com/in/[\w\-\.]+',
            r'\blinkedin\s*:\s*[\w\-\.]+',
            r'\blinkedin\s*profile\s*:\s*[\w\-\.]+',
            r'linkedin\.com/pub/[\w\-\.]+',
            r'/in/[\w\-\.]+'  # Common LinkedIn URL pattern
        ]
        
        for pattern in linkedin_patterns:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['professional_presence']['linkedin'] = True
                break
        
        # Calculate bonus score
        bonus_score = 0
        if details['professional_presence']['github']:
            bonus_score += 1
        if details['professional_presence']['linkedin']:
            bonus_score += 1
        
        details['bonus_score'] = bonus_score
        
        # === FINAL CONTACT SCORE (MAX 15 POINTS) ===
        # Formula: min(CoreScore + BonusScore, 15)
        final_score = min(core_score + bonus_score, 15)
        
        return final_score, details
    
    def _evaluate_education_section(self, cv_text):
        """Evaluate education section (20% of total score)"""
        details = {
            'section_exists': False,
            'degree_name': False,
            'institution_name': False,
            'year_duration': False
        }
        
        # Check for education section heading
        for pattern in self.education_patterns:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['section_exists'] = True
                break
        
        if details['section_exists']:
            # Check for degree names
            degree_patterns = [
                r'\b(bachelor|master|phd|doctorate|diploma|certificate)\b',
                r'\b(b\.?tech|m\.?tech|b\.?sc|m\.?sc|b\.?com|m\.?com|mba|bba)\b',
                r'\b(engineering|science|arts|commerce|management)\b'
            ]
            
            for pattern in degree_patterns:
                if re.search(pattern, cv_text, re.IGNORECASE):
                    details['degree_name'] = True
                    break
            
            # Check for institution names
            institution_patterns = [
                r'\b(university|college|institute|school)\b',
                r'\b(iit|nit|bits|vit|srm|amrita|manipal)\b'
            ]
            
            for pattern in institution_patterns:
                if re.search(pattern, cv_text, re.IGNORECASE):
                    details['institution_name'] = True
                    break
            
            # Check for years or duration
            year_patterns = [
                r'\b(19|20)\d{2}\b',
                r'\b\d{4}\s*[-–]\s*\d{4}\b',
                r'\b(present|current|ongoing)\b'
            ]
            
            for pattern in year_patterns:
                if re.search(pattern, cv_text, re.IGNORECASE):
                    details['year_duration'] = True
                    break
        
        # Scoring logic: If heading exists but data missing → score = 0
        if details['section_exists']:
            if details['degree_name'] and details['institution_name'] and details['year_duration']:
                score = 20
            else:
                score = 0  # Section exists but incomplete
        else:
            score = 0  # No section found
        
        return score, details
    
    def _evaluate_skills_section(self, cv_text, cv_data):
        """Evaluate skills section (20% of total score)"""
        details = {
            'section_exists': False,
            'skills_listed': False,
            'minimum_skills': False,
            'skills_count': 0,
            'detected_skills': []  # Add list of detected skill names
        }
        
        # Check for skills section heading
        skills_section_match = None
        for pattern in self.skills_patterns:
            match = re.search(pattern, cv_text, re.IGNORECASE)
            if match:
                details['section_exists'] = True
                skills_section_match = match
                break
        
        # Only detect skills from the Skills section, not entire CV
        detected_skills = set()
        if skills_section_match:
            # Extract text after Skills heading until next section
            start_pos = skills_section_match.end()
            
            # Find the next major section heading to limit the skills section
            next_section_patterns = [
                r'\n\s*(?:education|academic|qualification)\s*:?\s*\n',
                r'\n\s*(?:experience|work experience|professional experience|employment)\s*:?\s*\n',
                r'\n\s*(?:projects|personal projects|academic projects)\s*:?\s*\n',
                r'\n\s*(?:certifications?|certificates?|credentials?)\s*:?\s*\n',
                r'\n\s*(?:achievements?|accomplishments?|awards?)\s*:?\s*\n',
                r'\n\s*(?:languages?|interests?|hobbies?)\s*:?\s*\n',
            ]
            
            end_pos = start_pos + 1000  # Default: 1000 chars
            for pattern in next_section_patterns:
                next_match = re.search(pattern, cv_text[start_pos:], re.IGNORECASE)
                if next_match:
                    end_pos = start_pos + next_match.start()
                    break
            
            skills_text = cv_text[start_pos:end_pos]
            
            # Detect skills ONLY in the skills section text
            detected_skills = self._detect_technical_skills(skills_text)
            
            # Store detected skills as a sorted list
            details['detected_skills'] = sorted(list(detected_skills))
            details['skills_count'] = len(details['detected_skills'])
            
            if details['skills_count'] > 0:
                details['skills_listed'] = True
            if details['skills_count'] >= 5:
                details['minimum_skills'] = True
        else:
            # No skills section found
            details['detected_skills'] = []
            details['skills_count'] = 0
        
        # Alternative: Check for comma-separated or bullet-pointed skills in text
        if not details['skills_listed']:
            # Look for patterns like "Python, Java, SQL" or bullet points
            skill_list_patterns = [
                r'[A-Za-z]+(?:\s*[,•·]\s*[A-Za-z]+){4,}',  # Comma-separated list with 5+ items
                r'(?:^|\n)\s*[-•·]\s*[A-Za-z]+(?:\s*\n\s*[-•·]\s*[A-Za-z]+){4,}',  # Bullet list with 5+ items
                r'(?:^|\n)\s*[-•·]\s*[A-Za-z]+[,\s]+[A-Za-z]+',  # Mixed bullet and comma format
            ]
            
            for pattern in skill_list_patterns:
                matches = re.findall(pattern, cv_text, re.MULTILINE)
                if matches:
                    details['skills_listed'] = True
                    # Count skills more accurately
                    all_skills = []
                    for match in matches:
                        # Split by common separators and count
                        skills_in_match = re.findall(r'[A-Za-z][A-Za-z\s]*[A-Za-z]|[A-Za-z]+', match)
                        all_skills.extend(skills_in_match)
                    
                    # Remove duplicates and filter out common words
                    filtered_skills = []
                    common_words = {'and', 'or', 'the', 'with', 'using', 'in', 'on', 'at', 'for', 'to', 'of'}
                    for skill in all_skills:
                        skill_clean = skill.strip().lower()
                        if len(skill_clean) > 2 and skill_clean not in common_words:
                            filtered_skills.append(skill.strip())
                    
                    pattern_skills_count = len(set(filtered_skills))
                    details['skills_count'] = max(details['skills_count'], pattern_skills_count)
                    if details['skills_count'] >= 5:
                        details['minimum_skills'] = True
                    break
            
            # Additional check for line-by-line skills format
            if not details['skills_listed'] and details['section_exists']:
                # Look for skills section and count items after it
                skills_section_match = None
                for pattern in self.skills_patterns:
                    match = re.search(pattern, cv_text, re.IGNORECASE)
                    if match:
                        skills_section_match = match
                        break
                
                if skills_section_match:
                    # Get text after skills section (next 1000 characters for better coverage)
                    start_pos = skills_section_match.end()
                    skills_text = cv_text[start_pos:start_pos + 1000]
                    
                    # Enhanced skill detection in skills section
                    section_skills = self._detect_technical_skills(skills_text)
                    
                    if len(section_skills) >= 5:
                        details['skills_listed'] = True
                        details['skills_count'] = max(details['skills_count'], len(section_skills))
                        details['minimum_skills'] = True
        
        # Calculate score
        if details['section_exists'] and details['skills_listed'] and details['minimum_skills']:
            score = 20
        elif details['section_exists'] and details['skills_listed']:
            score = 10
        elif details['section_exists']:
            score = 5
        else:
            score = 0
        
        return score, details
    
    def _detect_technical_skills(self, text):
        """
        Enhanced technical skill detection for programming languages, frameworks, and tools
        Returns a set of detected technical skills
        """
        detected_skills = set()
        text_lower = text.lower()
        
        # Pre-process text to handle comma-separated skills without spaces
        # Replace commas with spaces to help with word boundary detection
        text_normalized = re.sub(r',', ' ', text_lower)
        
        # Also handle common typos and variations
        text_normalized = re.sub(r'\bkubernates\b', 'kubernetes', text_normalized)  # Common typo
        text_normalized = re.sub(r'\bkubernete\b', 'kubernetes', text_normalized)   # Missing 's'
        
        # Comprehensive list of technical skills to detect
        technical_skills = {
            # Programming Languages
            'python', 'java', 'javascript', 'typescript', 'c++', 'c#', 'c', 'php', 'ruby', 'go', 'rust', 'swift', 'kotlin',
            'scala', 'r', 'matlab', 'perl', 'lua', 'dart', 'objective-c', 'vb.net', 'f#', 'haskell', 'clojure',
            
            # Web Technologies
            'html', 'css', 'html5', 'css3', 'sass', 'scss', 'less', 'bootstrap', 'tailwind', 'bulma',
            'react', 'angular', 'vue', 'vue.js', 'svelte', 'ember', 'backbone', 'jquery', 'redux', 'mobx',
            'next.js', 'nuxt.js', 'gatsby', 'webpack', 'vite', 'parcel', 'rollup',
            
            # Backend Frameworks
            'node.js', 'express', 'fastify', 'koa', 'django', 'flask', 'fastapi', 'spring', 'spring boot',
            'laravel', 'symfony', 'codeigniter', 'rails', 'sinatra', 'asp.net', '.net core', 'gin', 'echo',
            
            # Databases
            'mysql', 'postgresql', 'sqlite', 'mongodb', 'redis', 'cassandra', 'dynamodb', 'elasticsearch',
            'oracle', 'sql server', 'mariadb', 'couchdb', 'neo4j', 'influxdb', 'firebase', 'supabase',
            
            # Cloud & DevOps
            'aws', 'azure', 'gcp', 'google cloud', 'docker', 'kubernetes', 'k8s', 'jenkins', 'gitlab ci', 'github actions',
            'terraform', 'ansible', 'puppet', 'chef', 'vagrant', 'nginx', 'apache', 'linux', 'ubuntu', 'centos',
            
            # Data Science & ML
            'pandas', 'numpy', 'scipy', 'matplotlib', 'seaborn', 'plotly', 'scikit-learn', 'tensorflow', 'pytorch',
            'keras', 'opencv', 'nltk', 'spacy', 'jupyter', 'anaconda', 'tableau', 'power bi', 'excel',
            
            # Mobile Development
            'react native', 'flutter', 'ionic', 'xamarin', 'cordova', 'phonegap', 'android studio', 'xcode',
            
            # Version Control & Tools
            'git', 'gitlab', 'bitbucket', 'svn', 'mercurial', 'jira', 'confluence', 'slack', 'trello',
            'postman', 'insomnia', 'swagger', 'figma', 'sketch', 'adobe xd', 'photoshop', 'illustrator',
            
            # Testing
            'jest', 'mocha', 'chai', 'cypress', 'selenium', 'junit', 'pytest', 'unittest', 'testng', 'cucumber',
            
            # Other Technologies
            'graphql', 'rest api', 'soap', 'microservices', 'serverless', 'blockchain', 'solidity', 'web3',
            'machine learning', 'deep learning', 'computer vision', 'nlp',
            'data analysis', 'data visualization', 'big data', 'hadoop', 'spark', 'kafka', 'rabbitmq',
            
            # Methodologies & Concepts
            'agile', 'scrum', 'kanban', 'devops', 'ci/cd', 'tdd', 'bdd', 'mvc', 'mvp', 'mvvm', 'solid',
            'design patterns', 'microservices', 'api design', 'database design', 'system design',
            
            # Computer Science Fundamentals
            'data structures', 'algorithms', 'operating systems', 'computer networks', 'dbms',
            'object oriented programming', 'oop', 'functional programming', 'data structures and algorithms',
            'dsa', 'competitive programming'
        }
        
        # Additional patterns for compound skills
        compound_patterns = [
            r'\bnode\.?js\b', r'\bvue\.?js\b', r'\breact\.?js\b', r'\bnext\.?js\b', r'\bnuxt\.?js\b',
            r'\bspring\s+boot\b', r'\b\.?net\s+core\b', r'\brest\s+api\b', r'\bgoogle\s+cloud\b',
            r'\bmachine\s+learning\b', r'\bdeep\s+learning\b', r'\bcomputer\s+vision\b',
            r'\bdata\s+analysis\b', r'\bdata\s+visualization\b', r'\bbig\s+data\b',
            r'\bartificial\s+intelligence\b', r'\bnatural\s+language\s+processing\b',
            r'\breact\s+native\b', r'\bandroid\s+studio\b', r'\bvisual\s+studio\b',
            r'\bpower\s+bi\b', r'\badobe\s+xd\b', r'\bdesign\s+patterns\b',
            r'\bapi\s+design\b', r'\bdatabase\s+design\b', r'\bsystem\s+design\b',
            r'\bdata\s+structures\b', r'\bobject\s+oriented\s+programming\b',
            r'\bcomputer\s+networks\b', r'\boperating\s+systems\b',
            r'\bdata\s+structures\s+and\s+algorithms\b', r'\bcompetitive\s+programming\b'
        ]
        
        # Check for compound patterns FIRST (to avoid detecting substrings)
        compound_skills_found = set()
        for pattern in compound_patterns:
            matches = re.findall(pattern, text_normalized)
            for match in matches:
                # Clean up the match and add to skills
                clean_skill = re.sub(r'\s+', ' ', match.strip()).title()
                compound_skills_found.add(clean_skill.lower())
                detected_skills.add(clean_skill)
        
        # Check for individual skills (but skip if part of compound skill already found)
        for skill in technical_skills:
            skill_lower = skill.lower()
            
            # Skip if this skill is part of a compound skill already detected
            is_part_of_compound = False
            for compound in compound_skills_found:
                if skill_lower in compound and skill_lower != compound:
                    is_part_of_compound = True
                    break
            
            if is_part_of_compound:
                continue
            
            # Use word boundaries for exact matches on normalized text
            pattern = r'\b' + re.escape(skill) + r'\b'
            if re.search(pattern, text_normalized):
                detected_skills.add(skill.title())
        
        # Special handling for common abbreviations and variations
        # (but skip if compound version already found)
        abbreviation_map = {
            r'\bjs\b': 'JavaScript',
            r'\bts\b': 'TypeScript', 
            r'\bml\b': 'Machine Learning',
            r'\bdl\b': 'Deep Learning',
            r'\bnlp\b': 'Natural Language Processing',
            r'\bsql\b': 'SQL',
            r'\bnosql\b': 'NoSQL',
            r'\bui\b': 'UI',
            r'\bux\b': 'UX',
            r'\baws\b': 'AWS',
            r'\bgcp\b': 'Google Cloud Platform',
            r'\bk8s\b': 'Kubernetes',
            r'\bci/cd\b': 'CI/CD',
            r'\btdd\b': 'Test Driven Development',
            r'\bbdd\b': 'Behavior Driven Development'
        }
        
        for pattern, skill_name in abbreviation_map.items():
            # Skip if compound version already found
            if skill_name.lower() in compound_skills_found:
                continue
            if re.search(pattern, text_normalized):
                detected_skills.add(skill_name)
        
        return detected_skills
    
    def _evaluate_experience_projects(self, cv_text):
        """Evaluate experience OR projects section (25% of total score)"""
        details = {
            'experience_section': False,
            'projects_section': False,
            'experience_valid': False,
            'projects_valid': False
        }
        
        # Check for experience section
        for pattern in self.experience_patterns:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['experience_section'] = True
                break
        
        # Check for projects section heading (strict check)
        for pattern in self.projects_patterns:
            match = re.search(pattern, cv_text, re.IGNORECASE)
            if match:
                # Verify it's actually a section heading, not just the word "project" in text
                # Check if it's at the start of a line or preceded by newline
                match_start = match.start()
                if match_start == 0 or cv_text[match_start - 1] in ['\n', '\r']:
                    details['projects_section'] = True
                    break
        
        # Validate experience section content
        if details['experience_section']:
            # Look for role titles, descriptions, and durations
            role_patterns = [
                r'\b(intern|developer|engineer|analyst|manager|associate|consultant|specialist|lead|architect)\b',
                r'\b(software|data|web|mobile|backend|frontend|full.?stack)\b'
            ]
            
            description_patterns = [
                r'[•·-]\s*.{20,}',  # Bullet points with 20+ characters
                r'(?:developed|created|built|designed|implemented|worked on|managed|led).{20,}'
            ]
            
            duration_patterns = [
                r'\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b',
                r'\b\d{1,2}\s*(months?|years?)\b',
                r'\b(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}\b',
                r'\b(19|20)\d{2}\s*[-–]\s*(present|current)\b'
            ]
            
            # Enhanced experience detection patterns
            experience_mention_patterns = [
                r'\b\d+\s*years?\s+of\s+experience\b',  # "3 years of experience"
                r'\bexperience\s+of\s+\d+\s*years?\b',  # "experience of 3 years"
                r'\bwith\s+\d+\s*years?\s+experience\b',  # "with 3 years experience"
                r'\b\d+\+?\s*years?\s+in\b',  # "3+ years in"
                r'\bover\s+\d+\s*years?\b',  # "over 3 years"
                r'\bmore\s+than\s+\d+\s*years?\b'  # "more than 3 years"
            ]
            
            # Check for explicit experience mentions
            has_experience_mention = any(re.search(pattern, cv_text, re.IGNORECASE) for pattern in experience_mention_patterns)
            
            # Check if this is a "Professional Summary" with experience details
            summary_indicators = [
                r'professional\s+summary',
                r'career\s+summary', 
                r'summary\s+of\s+qualifications',
                r'profile\s+summary',
                r'career\s+objective'
            ]
            
            is_summary_section = any(re.search(pattern, cv_text, re.IGNORECASE) for pattern in summary_indicators)
            
            # If it's a summary section, it should NOT count as a full Experience section
            # Professional Summary is just an overview, not actual work experience details
            if is_summary_section:
                # Professional Summary alone is NOT sufficient for experience section
                # We need an actual "Experience" or "Work Experience" section with:
                # - Company names
                # - Job titles with dates
                # - Detailed work descriptions
                details['experience_section'] = False
                details['experience_valid'] = False
            else:
                # Regular experience section validation
                has_role = any(re.search(pattern, cv_text, re.IGNORECASE) for pattern in role_patterns)
                has_description = any(re.search(pattern, cv_text, re.IGNORECASE) for pattern in description_patterns)
                has_duration = any(re.search(pattern, cv_text, re.IGNORECASE) for pattern in duration_patterns)
                
                if has_role and (has_description or has_experience_mention) and has_duration:
                    details['experience_valid'] = True
        
        # Validate projects section content
        if details['projects_section']:
            # Extract text after "Projects" heading to validate content
            projects_section_match = None
            for pattern in self.projects_patterns:
                match = re.search(pattern, cv_text, re.IGNORECASE)
                if match:
                    projects_section_match = match
                    break
            
            if projects_section_match:
                # Get text after Projects heading (next 1500 characters)
                start_pos = projects_section_match.end()
                projects_text = cv_text[start_pos:start_pos + 1500]
                
                # Look for project titles and descriptions ONLY in Projects section
                project_patterns = [
                    r'\b(project|application|website|app|platform)\b',
                    r'\b(built|developed|created|designed|implemented)\b'
                ]
                
                has_project_title = any(re.search(pattern, projects_text, re.IGNORECASE) for pattern in project_patterns)
                has_description = any(re.search(pattern, projects_text, re.IGNORECASE) for pattern in description_patterns)
                
                # Require BOTH project title AND description in the Projects section
                if has_project_title and has_description:
                    details['projects_valid'] = True
                else:
                    # Projects section exists but is empty or incomplete
                    details['projects_valid'] = False
            else:
                # Projects section heading not found
                details['projects_section'] = False
                details['projects_valid'] = False
        
        # Calculate score (max 20 points to maintain 100-point total)
        if details['experience_valid'] and details['projects_valid']:
            score = 20  # Both present (capped at 20)
        elif details['experience_valid'] or details['projects_valid']:
            score = 15  # One present
        else:
            score = 0   # None present
        
        return score, details
    
    def _evaluate_ats_structure(self, cv_text):
        """
        Evaluate ATS structure and formatting (20 points total)
        
        5 Independent Structural Checks (4 marks each):
        1. Clear Section Headings (4 marks)
        2. Proper Bullet Usage (4 marks)
        3. No Duplicate Major Sections (4 marks)
        4. Logical Section Flow (4 marks)
        5. ATS-Safe Formatting (4 marks)
        
        Total: 20 marks
        """
        details = {
            'headings_score': 0,
            'bullets_score': 0,
            'no_duplicates_score': 0,
            'logical_flow_score': 0,
            'format_safety_score': 0,
            'headings_count': 0,
            'bullets_count': 0,
            'duplicate_sections': [],
            'flow_issues': []
        }
        
        lines = cv_text.split('\n')
        text_lower = cv_text.lower()
        
        # ===== 1. CLEAR SECTION HEADINGS (4 MARKS) =====
        headings_score, headings_count, detected_headings = self._check_clear_headings(lines)
        details['headings_score'] = headings_score
        details['headings_count'] = headings_count
        details['detected_headings'] = detected_headings
        
        # ===== 2. PROPER BULLET USAGE (4 MARKS) =====
        bullets_score, bullets_count = self._check_bullet_usage(lines)
        details['bullets_score'] = bullets_score
        details['bullets_count'] = bullets_count
        
        # ===== 3. NO DUPLICATE MAJOR SECTIONS (4 MARKS) =====
        duplicates_score, duplicate_sections = self._check_no_duplicates(detected_headings)
        details['no_duplicates_score'] = duplicates_score
        details['duplicate_sections'] = duplicate_sections
        
        # ===== 4. LOGICAL SECTION FLOW (4 MARKS) =====
        flow_score, flow_issues = self._check_logical_flow(cv_text, detected_headings)
        details['logical_flow_score'] = flow_score
        details['flow_issues'] = flow_issues
        
        # ===== 5. ATS-SAFE FORMATTING (4 MARKS) =====
        format_score, format_issues = self._check_ats_safe_formatting(cv_text, lines)
        details['format_safety_score'] = format_score
        details['format_issues'] = format_issues
        
        # Calculate total ATS score (max 20)
        total_score = (
            details['headings_score'] +
            details['bullets_score'] +
            details['no_duplicates_score'] +
            details['logical_flow_score'] +
            details['format_safety_score']
        )
        
        return total_score, details
    
    def _check_clear_headings(self, lines):
        """
        Check for clear section headings (4 marks)
        
        ≥3 valid headings → +4
        2 headings → +2
        <2 headings → 0
        """
        # Common CV section keywords
        section_keywords = [
            'professional summary', 'summary', 'profile', 'objective',
            'skills', 'technical skills', 'core skills', 'key skills', 'competencies',
            'experience', 'work experience', 'professional experience', 'employment',
            'projects', 'personal projects', 'academic projects', 'key projects',
            'education', 'academic', 'qualification', 'educational background',
            'certifications', 'certificates', 'credentials', 'licenses',
            'achievements', 'accomplishments', 'awards',
            'languages', 'interests', 'hobbies'
        ]
        
        detected_headings = []
        seen_headings = set()
        
        for line in lines:
            line_stripped = line.strip()
            
            # Skip empty lines or very long lines (likely not headings)
            if not line_stripped or len(line_stripped) > 60:
                continue
            
            # Check if line matches heading patterns
            is_heading = False
            line_lower = line_stripped.lower()
            
            # Pattern 1: All caps (e.g., "WORK EXPERIENCE")
            if line_stripped.isupper() and len(line_stripped) >= 3:
                is_heading = True
            
            # Pattern 2: Title case with optional colon (e.g., "Work Experience:" or "Skills")
            elif re.match(r'^[A-Z][a-z\s&\-]+:?\s*$', line_stripped):
                is_heading = True
            
            # Pattern 3: Sentence case heading (e.g., "Professional summary")
            elif re.match(r'^[A-Z][a-z]+(?:\s+[A-Za-z]+)*:?\s*$', line_stripped):
                is_heading = True
            
            # Verify it's a known section keyword
            if is_heading:
                # Check if line contains any section keyword
                for keyword in section_keywords:
                    if keyword in line_lower:
                        # Avoid duplicates
                        normalized = line_lower.replace(':', '').strip()
                        if normalized not in seen_headings:
                            detected_headings.append({
                                'text': line_stripped,
                                'normalized': normalized,
                                'position': lines.index(line)
                            })
                            seen_headings.add(normalized)
                        break
        
        heading_count = len(detected_headings)
        
        # Scoring
        if heading_count >= 3:
            score = 4
        elif heading_count == 2:
            score = 2
        else:
            score = 0
        
        return score, heading_count, detected_headings
    
    def _check_bullet_usage(self, lines):
        """
        Check for proper bullet usage (4 marks)
        
        ≥5 bullet points → +4
        3-4 bullets → +2
        <3 bullets → 0
        """
        bullet_patterns = [
            r'^\s*[-•·▪▫]\s+.{10,}',  # Dash or bullet with at least 10 chars content
            r'^\s*\*\s+.{10,}',        # Asterisk with content
            r'^\s*\d+\.\s+.{10,}'      # Numbered list with content
        ]
        
        bullet_count = 0
        
        for line in lines:
            # Check if line matches bullet pattern
            for pattern in bullet_patterns:
                if re.match(pattern, line):
                    # Additional validation: ensure it's not a hyphen inside a sentence
                    # (bullet lines should start with the bullet character)
                    if line.strip()[0] in ['-', '•', '·', '▪', '▫', '*'] or line.strip()[0].isdigit():
                        bullet_count += 1
                        break
        
        # Scoring
        if bullet_count >= 5:
            score = 4
        elif bullet_count >= 3:
            score = 2
        else:
            score = 0
        
        return score, bullet_count
    
    def _check_no_duplicates(self, detected_headings):
        """
        Check for no duplicate major sections (4 marks)
        
        No duplicates → +4
        1 duplicate → +2
        Multiple duplicates → 0
        """
        # Major sections that should not be duplicated
        major_sections = {
            'experience': ['experience', 'work experience', 'professional experience', 'employment'],
            'education': ['education', 'academic', 'qualification', 'educational background'],
            'skills': ['skills', 'technical skills', 'core skills', 'key skills', 'competencies'],
            'projects': ['projects', 'personal projects', 'academic projects', 'key projects'],
            'certifications': ['certifications', 'certificates', 'credentials', 'licenses']
        }
        
        # Track occurrences of each major section
        section_counts = {key: 0 for key in major_sections.keys()}
        
        for heading in detected_headings:
            normalized = heading['normalized']
            
            # Check which major section this heading belongs to
            for section_key, keywords in major_sections.items():
                if any(keyword in normalized for keyword in keywords):
                    section_counts[section_key] += 1
                    break
        
        # Find duplicates
        duplicate_sections = []
        for section_key, count in section_counts.items():
            if count > 1:
                duplicate_sections.append({
                    'section': section_key,
                    'count': count
                })
        
        # Scoring
        duplicate_count = len(duplicate_sections)
        if duplicate_count == 0:
            score = 4
        elif duplicate_count == 1:
            score = 2
        else:
            score = 0
        
        return score, duplicate_sections
    
    def _check_logical_flow(self, cv_text, detected_headings):
        """
        Check for logical section flow (4 marks)
        
        Priority flow based on experience:
        - If experienced (>1 year): Experience > Skills > Education
        - If fresher: Skills/Projects > Education
        
        Correct flow → +4
        Minor inversion → +2
        Major inversion → 0
        """
        flow_issues = []
        
        # Determine if candidate is experienced or fresher
        experience_years = self._estimate_experience_years(cv_text)
        is_experienced = experience_years > 1
        
        # Create position map for sections
        section_positions = {}
        for heading in detected_headings:
            normalized = heading['normalized']
            position = heading['position']
            
            # Map to major section categories
            if any(kw in normalized for kw in ['experience', 'work', 'employment']):
                section_positions['experience'] = position
            elif any(kw in normalized for kw in ['skills', 'technical', 'competencies']):
                section_positions['skills'] = position
            elif any(kw in normalized for kw in ['education', 'academic', 'qualification']):
                section_positions['education'] = position
            elif any(kw in normalized for kw in ['projects', 'portfolio']):
                section_positions['projects'] = position
        
        # Check flow based on candidate type
        if is_experienced:
            # Experienced candidate: Experience > Skills > Education
            
            # Check 1: Experience should come before Education
            if 'experience' in section_positions and 'education' in section_positions:
                if section_positions['experience'] > section_positions['education']:
                    flow_issues.append('Education appears before Experience (experienced candidate)')
            
            # Check 2: Skills should come before Education (if both present)
            if 'skills' in section_positions and 'education' in section_positions:
                if section_positions['skills'] > section_positions['education']:
                    flow_issues.append('Education appears before Skills (experienced candidate)')
        
        else:
            # Fresher candidate: Skills/Projects > Education
            
            # Check 1: Skills should come before Education
            if 'skills' in section_positions and 'education' in section_positions:
                if section_positions['skills'] > section_positions['education']:
                    flow_issues.append('Education appears before Skills (fresher candidate)')
            
            # Check 2: Projects should come before Education (if both present)
            if 'projects' in section_positions and 'education' in section_positions:
                if section_positions['projects'] > section_positions['education']:
                    flow_issues.append('Education appears before Projects (fresher candidate)')
        
        # Scoring
        issue_count = len(flow_issues)
        if issue_count == 0:
            score = 4
        elif issue_count == 1:
            score = 2
        else:
            score = 0
        
        return score, flow_issues
    
    def _estimate_experience_years(self, cv_text):
        """Estimate years of experience from CV text"""
        # Look for explicit experience mentions
        experience_patterns = [
            r'(\d+)\+?\s*years?\s+(?:of\s+)?experience',
            r'experience\s+(?:of\s+)?(\d+)\+?\s*years?',
            r'(\d+)\+?\s*years?\s+in\s+',
            r'over\s+(\d+)\s*years?',
            r'more\s+than\s+(\d+)\s*years?'
        ]
        
        for pattern in experience_patterns:
            match = re.search(pattern, cv_text.lower())
            if match:
                try:
                    years = int(match.group(1))
                    return years
                except (ValueError, IndexError):
                    pass
        
        # Count date ranges (e.g., "2020-2023")
        date_ranges = re.findall(r'(20\d{2})\s*[-–]\s*(20\d{2}|present|current)', cv_text.lower())
        if date_ranges:
            total_years = 0
            for start, end in date_ranges:
                try:
                    start_year = int(start)
                    end_year = 2026 if end in ['present', 'current'] else int(end)
                    total_years += max(0, end_year - start_year)
                except ValueError:
                    pass
            return total_years
        
        return 0  # Default to fresher
    
    def _check_ats_safe_formatting(self, cv_text, lines):
        """
        Check for ATS-safe formatting (4 marks)
        
        Clean structure → +4
        Minor formatting inconsistencies → +2
        Heavy formatting issues → 0
        """
        format_issues = []
        
        # Check 1: Excessive special characters
        special_char_count = len(re.findall(r'[^\w\s\-.,;:()\[\]/@#&]', cv_text))
        total_chars = len(cv_text)
        special_char_ratio = special_char_count / max(total_chars, 1)
        
        if special_char_ratio > 0.05:  # More than 5% special characters
            format_issues.append('Excessive special characters detected')
        
        # Check 2: Multi-column structure detection (basic heuristic)
        # Look for lines with multiple tab characters or excessive spacing
        multi_column_lines = 0
        for line in lines:
            # Count tabs or multiple consecutive spaces
            if '\t' in line or re.search(r'\s{10,}', line):
                multi_column_lines += 1
        
        if multi_column_lines > len(lines) * 0.2:  # More than 20% of lines
            format_issues.append('Possible multi-column structure detected')
        
        # Check 3: Corrupted symbols or encoding issues
        corrupted_patterns = [
            r'â€™',  # Common encoding issue for apostrophe
            r'â€"',  # Common encoding issue for dash
            r'Â',    # Common encoding artifact
            r'�',    # Replacement character
        ]
        
        for pattern in corrupted_patterns:
            if re.search(pattern, cv_text):
                format_issues.append('Text encoding issues detected')
                break
        
        # Check 4: Embedded image-based text (heuristic)
        # Look for very short lines with no context (possible OCR artifacts)
        very_short_lines = sum(1 for line in lines if 0 < len(line.strip()) < 3)
        if very_short_lines > len(lines) * 0.3:  # More than 30% very short lines
            format_issues.append('Possible image-based text or OCR artifacts')
        
        # Check 5: Plain text extraction quality
        # Ensure reasonable text density
        words = cv_text.split()
        if len(words) < 50:
            format_issues.append('Insufficient text content (possible parsing failure)')
        
        # Scoring
        issue_count = len(format_issues)
        if issue_count == 0:
            score = 4
        elif issue_count <= 2:
            score = 2
        else:
            score = 0
        
        return score, format_issues
    
    def _evaluate_certifications(self, cv_text, cv_data):
        """
        Evaluate certifications section (5% of total score - bonus-based)
        
        Scoring breakdown:
        - Section Present: 2 points
        - Top Company Certification: 3 points (AWS, Microsoft, Google, Oracle, IBM, etc.)
        
        Total: 5 points max
        
        Note: Top company certification points only awarded if section is present
        """
        details = {
            'section_present': False,
            'certifications_found': [],
            'section_score': 0,
            'top_company_score': 0,
            'has_top_company_cert': False
        }
        
        # 1. Check for certification section presence (2 points)
        for pattern in self.certification_patterns:
            if re.search(pattern, cv_text, re.IGNORECASE):
                details['section_present'] = True
                details['section_score'] = 2
                break
        
        # If no certification section found, return 0 (no penalty)
        if not details['section_present']:
            return 0, details
        
        # Extract certification text (next 1500 characters after section heading)
        cert_section_match = None
        for pattern in self.certification_patterns:
            match = re.search(pattern, cv_text, re.IGNORECASE)
            if match:
                cert_section_match = match
                break
        
        if not cert_section_match:
            return details['section_score'], details
        
        start_pos = cert_section_match.end()
        cert_text = cv_text[start_pos:start_pos + 1500]
        
        # Extract individual certifications
        certifications = self._extract_certifications(cert_text)
        details['certifications_found'] = certifications
        
        if not certifications:
            return details['section_score'], details
        
        # 2. Check if any certification is from a top company (3 points)
        for cert in certifications:
            cert_provider_lower = cert['provider'].lower()
            
            # Check if certification is from a top company
            if self._is_top_company_certification(cert_provider_lower):
                details['has_top_company_cert'] = True
                details['top_company_score'] = 3
                break  # Only need one top company cert for full points
        
        # Calculate total certification score
        total_score = details['section_score'] + details['top_company_score']
        
        return min(5, total_score), details
    
    def _extract_certifications(self, cert_text):
        """Extract certification names and providers from certification section"""
        certifications = []
        
        # Common certification patterns
        cert_patterns = [
            # Pattern: "Certification Name - Provider"
            r'([A-Z][A-Za-z\s&\-\.]+(?:Certification|Certificate|Certified)?)\s*[-–—]\s*([A-Za-z\s&\-\.]+)',
            # Pattern: "Certification Name (Provider)"
            r'([A-Z][A-Za-z\s&\-\.]+(?:Certification|Certificate|Certified)?)\s*\(([A-Za-z\s&\-\.]+)\)',
            # Pattern: "Certification Name by Provider"
            r'([A-Z][A-Za-z\s&\-\.]+(?:Certification|Certificate|Certified)?)\s+by\s+([A-Za-z\s&\-\.]+)',
            # Pattern: "Certification Name from Provider"
            r'([A-Z][A-Za-z\s&\-\.]+(?:Certification|Certificate|Certified)?)\s+from\s+([A-Za-z\s&\-\.]+)',
        ]
        
        for pattern in cert_patterns:
            matches = re.findall(pattern, cert_text, re.IGNORECASE)
            for match in matches:
                cert_name = match[0].strip()
                provider = match[1].strip() if len(match) > 1 else 'Unknown'
                
                # Filter out very short or invalid entries
                if len(cert_name) > 5 and len(cert_name) < 100:
                    certifications.append({
                        'name': cert_name,
                        'provider': provider
                    })
        
        # If no structured certifications found, look for lines with certification keywords
        if not certifications:
            lines = cert_text.split('\n')
            for line in lines:
                line = line.strip()
                if len(line) > 10 and len(line) < 150:
                    # Check if line contains certification-related keywords
                    if any(keyword in line.lower() for keyword in ['certified', 'certification', 'certificate', 'credential']):
                        certifications.append({
                            'name': line,
                            'provider': 'Unknown'
                        })
        
        return certifications[:10]  # Return max 10 certifications
    
    def _calculate_cert_relevance(self, cert_name, user_skills):
        """
        Calculate certification relevance to user's skills/job role
        Returns: 2 (highly relevant), 1 (partially relevant), 0 (unrelated)
        """
        # Technology domains and their keywords
        tech_domains = {
            'cloud': ['aws', 'azure', 'gcp', 'cloud', 'devops', 'kubernetes', 'docker'],
            'data': ['data', 'analytics', 'sql', 'python', 'machine learning', 'ai', 'tableau', 'power bi'],
            'web': ['web', 'javascript', 'react', 'angular', 'vue', 'node', 'frontend', 'backend'],
            'security': ['security', 'cissp', 'ceh', 'cybersecurity', 'penetration', 'ethical hacking'],
            'project': ['pmp', 'scrum', 'agile', 'project management', 'prince2'],
            'database': ['database', 'sql', 'oracle', 'mongodb', 'postgresql', 'mysql'],
            'programming': ['java', 'python', 'c++', 'programming', 'software development'],
            'mobile': ['android', 'ios', 'mobile', 'flutter', 'react native'],
            'design': ['ux', 'ui', 'design', 'figma', 'adobe', 'photoshop']
        }
        
        # Check if certification matches user's skill domain
        cert_domains = set()
        for domain, keywords in tech_domains.items():
            if any(keyword in cert_name for keyword in keywords):
                cert_domains.add(domain)
        
        # Check if user has skills in those domains
        user_domains = set()
        for domain, keywords in tech_domains.items():
            if any(keyword in skill for skill in user_skills for keyword in keywords):
                user_domains.add(domain)
        
        # Calculate relevance
        if not cert_domains:
            # Generic certification, check for direct skill match
            if any(skill in cert_name for skill in user_skills):
                return 2  # Highly relevant
            return 0  # Unrelated
        
        # Check domain overlap
        overlap = cert_domains.intersection(user_domains)
        if len(overlap) >= 2:
            return 2  # Highly relevant (multiple domain matches)
        elif len(overlap) == 1:
            return 2  # Highly relevant (one domain match)
        elif cert_domains and user_domains:
            return 1  # Partially relevant (different but related domains)
        else:
            return 0  # Unrelated
    
    def _calculate_cert_recognition(self, provider):
        """
        Calculate certification recognition level
        Returns: 2 (top company), 1 (learning platform), 0 (unrecognized)
        """
        provider_lower = provider.lower()
        
        # Top companies (2 points)
        top_companies = [
            'aws', 'amazon', 'microsoft', 'azure', 'google', 'gcp', 'oracle', 'ibm',
            'salesforce', 'cisco', 'vmware', 'red hat', 'adobe', 'sap', 'apple', 'meta'
        ]
        
        for company in top_companies:
            if company in provider_lower:
                return 2
        
        # Learning platforms (1 point)
        learning_platforms = [
            'coursera', 'udacity', 'edx', 'nptel', 'infosys', 'springboard',
            'tcs', 'wipro', 'great learning', 'simplilearn', 'upgrad', 'scaler',
            'linkedin learning', 'pluralsight', 'udemy'
        ]
        
        for platform in learning_platforms:
            if platform in provider_lower:
                return 1
        
        # Professional bodies (2 points)
        professional_bodies = [
            'ieee', 'acm', 'pmi', 'scrum.org', 'comptia', 'isaca', 'isc2',
            'prince2', 'togaf', 'itil', 'safe', 'scaled agile'
        ]
        
        for body in professional_bodies:
            if body in provider_lower:
                return 2
        
        return 0  # Unrecognized
    
    def _is_top_company_certification(self, provider):
        """
        Check if certification is from a top company
        Returns: True if from top company, False otherwise
        
        Top companies include:
        - Cloud providers: AWS, Microsoft, Google, Azure, Oracle, IBM
        - Tech giants: Salesforce, Cisco, VMware, Red Hat, Adobe, SAP, Apple, Meta
        - Professional bodies: IEEE, ACM, PMI, CompTIA, ISACA, ISC2
        - Premier institutions: IIT, NPTEL (IIT), Stanford, MIT, Harvard
        """
        provider_lower = provider.lower()
        
        # Top companies and institutions
        top_companies = [
            # Cloud Providers & Tech Giants
            'aws', 'amazon', 'microsoft', 'azure', 'google', 'gcp', 'google cloud',
            'oracle', 'ibm', 'salesforce', 'cisco', 'vmware', 'red hat', 'redhat',
            'adobe', 'sap', 'apple', 'meta', 'facebook',
            
            # Professional Bodies
            'ieee', 'acm', 'pmi', 'comptia', 'isaca', 'isc2', 'cissp', 'cisa',
            'scrum.org', 'scaled agile', 'safe', 'prince2', 'togaf', 'itil',
            
            # Premier Educational Institutions
            'iit', 'nptel', 'stanford', 'mit', 'harvard', 'iiit', 'nit'
        ]
        
        for company in top_companies:
            if company in provider_lower:
                return True
        
        return False
    
    def _generate_section_checklist(self, contact, education, skills, experience, ats, certifications):
        """Generate binary checklist of detected vs missing elements"""
        checklist = []
        
        # Contact Information - Core Contact (13 points) + Professional Presence (2 points)
        checklist.append({
            'category': 'Core Contact Information',
            'items': [
                {'name': 'Full Name (4 pts)', 'detected': contact['core_contact']['full_name']},
                {'name': 'Email (4 pts)', 'detected': contact['core_contact']['email']},
                {'name': 'Phone Number (3 pts)', 'detected': contact['core_contact']['phone']},
                {'name': 'Location (2 pts)', 'detected': contact['core_contact']['location']}
            ]
        })
        
        # Professional Presence (Optional Bonus)
        checklist.append({
            'category': 'Professional Presence (Optional)',
            'items': [
                {'name': 'GitHub Profile (+1 pt)', 'detected': contact['professional_presence']['github']},
                {'name': 'LinkedIn Profile (+1 pt)', 'detected': contact['professional_presence']['linkedin']}
            ]
        })
        
        # Education
        checklist.append({
            'category': 'Education',
            'items': [
                {'name': 'Education Section', 'detected': education['section_exists']},
                {'name': 'Degree Name', 'detected': education['degree_name']},
                {'name': 'Institution', 'detected': education['institution_name']},
                {'name': 'Year/Duration', 'detected': education['year_duration']}
            ]
        })
        
        # Skills
        skills_text = f"Skills ({skills['skills_count']} detected)" if skills['skills_count'] > 0 else "Skills"
        checklist.append({
            'category': 'Skills',
            'items': [
                {'name': skills_text, 'detected': skills['minimum_skills']}
            ]
        })
        
        # Experience/Projects
        checklist.append({
            'category': 'Experience/Projects',
            'items': [
                {'name': 'Experience', 'detected': experience['experience_valid']},
                {'name': 'Projects', 'detected': experience['projects_valid']}
            ]
        })
        
        # Certifications (Bonus)
        cert_items = [
            {'name': 'Certification Section (+2 pts)', 'detected': certifications['section_present']}
        ]
        
        if certifications['section_present'] and certifications['certifications_found']:
            cert_items.append({
                'name': 'Top Company Certification (+3 pts)',
                'detected': certifications.get('has_top_company_cert', False)
            })
        
        checklist.append({
            'category': 'Certifications (Bonus)',
            'items': cert_items
        })
        
        return checklist
    
    def _generate_missing_essentials(self, contact, education, skills, experience, certifications):
        """Generate list of missing essential elements"""
        missing = []
        
        # Core Contact Information (mandatory)
        if not contact['core_contact']['full_name']:
            missing.append("Full name not clearly detected")
        if not contact['core_contact']['email']:
            missing.append("Email address not detected")
        if not contact['core_contact']['phone']:
            missing.append("Phone number not detected")
        if not contact['core_contact']['location']:
            missing.append("Location/address not detected")
        
        # Professional Presence (optional - only mention if completely missing)
        if not contact['professional_presence']['github'] and not contact['professional_presence']['linkedin']:
            missing.append("Professional profiles missing - consider adding GitHub or LinkedIn")
        
        # Education
        if not education['section_exists']:
            missing.append("Education section missing")
        elif not (education['degree_name'] and education['institution_name'] and education['year_duration']):
            missing.append("Education details incomplete (degree, institution, or year missing)")
        
        # Skills
        if not skills['section_exists']:
            missing.append("Skills section missing")
        elif not skills['minimum_skills']:
            missing.append(f"Insufficient skills detected (found {skills['skills_count']}, minimum 5 required)")
        
        # Experience/Projects - Enhanced to provide specific guidance
        if not experience['experience_valid'] and not experience['projects_valid']:
            missing.append("Experience or projects section missing")
        elif experience['experience_valid'] and not experience['projects_valid']:
            # Has experience but no projects - suggest adding projects
            missing.append("Projects section missing - consider adding academic or personal projects")
        elif not experience['experience_valid'] and experience['projects_valid']:
            # Has projects but no experience - suggest adding experience if applicable
            missing.append("Work experience section missing - add if you have professional experience")
        
        # Certifications (optional bonus - only mention if completely missing or no top company cert)
        if not certifications['section_present']:
            missing.append("Certifications section missing (optional +5 bonus points)")
        elif certifications['section_present'] and not certifications.get('has_top_company_cert', False):
            missing.append("Add certifications from top companies (AWS, Microsoft, Google, IIT/NPTEL, etc.) for +3 bonus points")
        
        return missing
    
    def _generate_improvement_tips(self, missing_essentials):
        """Generate actionable improvement tips for missing elements"""
        tips = {}
        
        for missing in missing_essentials:
            if "phone number" in missing.lower():
                tips["Contact Information"] = tips.get("Contact Information", []) + [
                    "Add a phone number in this format: +91 98765 43210"
                ]
            
            if "email" in missing.lower():
                tips["Contact Information"] = tips.get("Contact Information", []) + [
                    "Add a professional email address: yourname@email.com"
                ]
            
            if "location" in missing.lower() or "address" in missing.lower():
                tips["Contact Information"] = tips.get("Contact Information", []) + [
                    "Add your location: City, State or City, Country",
                    "Example: Mumbai, Maharashtra or Bangalore, India"
                ]
            
            if "full name" in missing.lower():
                tips["Contact Information"] = tips.get("Contact Information", []) + [
                    "Ensure your full name is clearly visible at the top of your CV"
                ]
            
            if "professional profiles missing" in missing.lower():
                tips["Professional Presence (Optional)"] = tips.get("Professional Presence (Optional)", []) + [
                    "Consider adding professional profiles for bonus points (+2 max)",
                    "GitHub: https://github.com/yourusername (showcases your code)",
                    "LinkedIn: https://linkedin.com/in/yourprofile (professional networking)",
                    "These are optional but can boost your contact score to 15/15"
                ]
            
            if "education section" in missing.lower():
                tips["Education"] = tips.get("Education", []) + [
                    "Add an 'Education' section with degree, institute, and year",
                    "Example: B.Tech in Computer Science, XYZ University (2021–2025)"
                ]
            
            if "education details" in missing.lower() or "education year" in missing.lower():
                tips["Education"] = tips.get("Education", []) + [
                    "Complete education details: mention degree, institute, and year",
                    "Example: B.Tech in Computer Science, XYZ University (2021–2025)"
                ]
            
            if "skills section" in missing.lower():
                tips["Skills Section"] = tips.get("Skills Section", []) + [
                    "Add a 'Skills' section using bullet or comma-separated list",
                    "Example: Python, SQL, Machine Learning, Git, Docker"
                ]
            
            if "insufficient skills" in missing.lower():
                tips["Skills Section"] = tips.get("Skills Section", []) + [
                    "Add more skills to reach minimum of 5 skills",
                    "Include programming languages, tools, and technologies you know"
                ]
            
            if "experience or projects" in missing.lower():
                tips["Experience/Projects"] = tips.get("Experience/Projects", []) + [
                    "Add either 'Experience' or 'Projects' section",
                    "Include role/project title, description (20+ characters), and duration"
                ]
            
            # Specific guidance for missing projects
            if "projects section missing" in missing.lower():
                tips["Projects Section"] = tips.get("Projects Section", []) + [
                    "Add a 'Projects' section to showcase your technical work",
                    "Include project title, brief description, technologies used, and duration",
                    "Example: Database Management System - Built using Java, MySQL (2 months)",
                    "Mention key features, your role, and technologies implemented",
                    "Include academic projects, personal projects, or open-source contributions"
                ]
            
            # Specific guidance for missing work experience
            if "work experience section missing" in missing.lower():
                tips["Work Experience"] = tips.get("Work Experience", []) + [
                    "Add a 'Work Experience' or 'Professional Experience' section if applicable",
                    "Include job title, company name, duration, and key responsibilities",
                    "Example: Software Developer Intern, ABC Company (Jun 2023 - Aug 2023)",
                    "Use bullet points to describe your achievements and contributions"
                ]
            
            if "certifications section missing" in missing.lower():
                tips["Certifications (Bonus)"] = tips.get("Certifications (Bonus)", []) + [
                    "Add a 'Certifications' section for bonus points (+5 max)",
                    "Include certification name, provider, and year",
                    "Example: AWS Certified Solutions Architect - Amazon Web Services (2023)",
                    "Relevant certifications from recognized providers earn maximum points",
                    "Top providers: AWS, Microsoft, Google, Oracle, Coursera, NPTEL, etc."
                ]
            
            if "certifications present but not relevant" in missing.lower():
                tips["Certifications (Bonus)"] = tips.get("Certifications (Bonus)", []) + [
                    "Consider adding certifications relevant to your skills and target role",
                    "Certifications should align with your technical skills (e.g., AWS for cloud skills)",
                    "Relevant certifications from recognized providers earn maximum bonus points"
                ]
        
        return tips