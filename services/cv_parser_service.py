"""
CV Parser Service - Extracts structured data from uploaded CVs
Handles PDF and DOCX files with AI-powered skill extraction via OpenRouter
"""

from pypdf import PdfReader
from pypdf.errors import PdfReadError
import docx
from pathlib import Path
import re
import json
from data.database import get_db_connection
from services.openrouter_cv_service import OpenRouterCVService


class CVParserService:
    """Service for parsing and extracting structured data from CVs using AI"""
    
    def __init__(self):
        self.ai_service = OpenRouterCVService()
        
    def extract_text_from_pdf(self, file_path):
        """Extract text content from PDF file"""
        try:
            text = ""
            with open(file_path, 'rb') as file:
                pdf_reader = PdfReader(file)
                for page in pdf_reader.pages:
                    text += (page.extract_text() or '') + "\n"
            return text.strip()
        except Exception as e:
            raise Exception(f"Error extracting text from PDF: {str(e)}")
    
    def extract_text_from_docx(self, file_path):
        """Extract text content from DOCX file"""
        try:
            doc = docx.Document(file_path)
            text = ""
            for paragraph in doc.paragraphs:
                text += paragraph.text + "\n"
            return text.strip()
        except Exception as e:
            raise Exception(f"Error extracting text from DOCX: {str(e)}")
    
    def extract_text_from_file(self, file_path:str)->str:
        """Extract text from supported file formats"""
        file_extension = Path(file_path).suffix.lower().lstrip('.')
        
        if file_extension == 'pdf':
            return self.extract_text_from_pdf(file_path)
        elif file_extension == 'docx':
            return self.extract_text_from_docx(file_path)
        elif file_extension == 'txt':
            with open(file_path, 'r', encoding='utf-8',errors="replace") as file:
                return file.read().strip()
        elif file_extension == 'doc':
            raise Exception("Legacy .doc files are not supported. Please convert to .docx, .PDF or .txt.")
        else:
            raise Exception(f"Unsupported file format: {file_extension}")

    def _fallback_parse_from_text(self, raw_text):
        """Fallback parser when AI extraction is unavailable."""
        lower_text = raw_text.lower()

        skill_keywords = [
            'python', 'java', 'javascript', 'typescript', 'c++', 'c#', 'go', 'sql',
            'html', 'css', 'react', 'angular', 'vue', 'node.js', 'nodejs', 'flask',
            'django', 'fastapi', 'spring', 'mongodb', 'postgresql', 'mysql', 'redis',
            'aws', 'azure', 'gcp', 'docker', 'kubernetes', 'git', 'linux', 'tensorflow',
            'pytorch', 'pandas', 'numpy', 'scikit-learn', 'spark', 'tableau', 'power bi'
        ]

        found_skills = []
        seen = set()
        for skill in skill_keywords:
            if skill in lower_text and skill not in seen:
                seen.add(skill)
                found_skills.append({
                    'skill_name': skill.replace('nodejs', 'Node.js').upper() if len(skill) <= 3 else skill.title(),
                    'category': 'Technical Skills',
                    'subcategory': 'Technical',
                    'confidence_score': 0.6,
                    'match_count': 1,
                    'weight': 0.6
                })

        years_match = re.search(r'(\d{1,2})\+?\s*(?:years|yrs)', lower_text)
        experience_years = float(years_match.group(1)) if years_match else 0

        if re.search(r'\b(ph\.?d|doctorate)\b', lower_text):
            education_level = 'PhD'
        elif re.search(r'\b(m\.?tech|m\.?s\.?|master|mba)\b', lower_text):
            education_level = 'Masters'
        elif re.search(r'\b(b\.?tech|b\.?e\.?|bachelor)\b', lower_text):
            education_level = 'Bachelors'
        elif re.search(r'\b(diploma)\b', lower_text):
            education_level = 'Diploma'
        else:
            education_level = 'Not Specified'

        return {
            'success': True,
            'extracted_skills': found_skills,
            'experience_years': experience_years,
            'education_level': education_level,
            'certifications': [],
            'projects': [],
            'tools_technologies': [s['skill_name'] for s in found_skills[:15]],
            'skill_count': len(found_skills),
            'text_length': len(raw_text)
        }
    
    def parse_cv(self, file_path, cv_upload_id):
        """Main method to parse CV using OpenRouter AI"""
        try:
            # Extract raw text from file (still uses pypdf/docx for text extraction)
            raw_text = self.extract_text_from_file(file_path)
            
            if not raw_text or len(raw_text.strip()) < 100:
                raise Exception("CV text is too short or empty. Please upload a valid CV.")
            
            # Use OpenRouter AI to extract all structured data
            ai_result = self.ai_service.parse_cv_with_ai(raw_text)
            if not ai_result['success']:
                print(f"⚠ AI parsing failed, using fallback parser: {ai_result.get('error', 'Unknown error')}")
                ai_result = self._fallback_parse_from_text(raw_text)
            
            extracted_skills = ai_result['extracted_skills']
            experience_years = ai_result['experience_years']
            education_level = ai_result['education_level']
            certifications = ai_result['certifications']
            projects = ai_result['projects']
            tools_technologies = ai_result['tools_technologies']
            
            # Store in database
            conn = get_db_connection()
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT INTO parsed_cv_data 
                (cv_upload_id, raw_text, extracted_skills, experience_years, 
                 education_level, certifications, projects, tools_technologies)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                cv_upload_id,
                raw_text,
                json.dumps(extracted_skills),
                experience_years,
                education_level,
                json.dumps(certifications),
                json.dumps(projects),
                json.dumps(tools_technologies)
            ))
            
            conn.commit()
            conn.close()
            
            return {
                'success': True,
                'extracted_skills': extracted_skills,
                'experience_years': experience_years,
                'education_level': education_level,
                'certifications': certifications,
                'projects': projects,
                'tools_technologies': tools_technologies,
                'skill_count': len(extracted_skills),
                'text_length': len(raw_text)
            }
            
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    def get_parsed_cv_data(self, cv_upload_id):
        """Retrieve parsed CV data from database"""
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT * FROM parsed_cv_data 
            WHERE cv_upload_id = ? 
            ORDER BY parsed_at DESC 
            LIMIT 1
        ''', (cv_upload_id,))
        
        result = cursor.fetchone()
        conn.close()
        
        if result:
            return {
                'id': result['id'],
                'cv_upload_id': result['cv_upload_id'],
                'raw_text': result['raw_text'],
                'extracted_skills': json.loads(result['extracted_skills']),
                'experience_years': result['experience_years'],
                'education_level': result['education_level'],
                'certifications': json.loads(result['certifications']),
                'projects': json.loads(result['projects']),
                'tools_technologies': json.loads(result['tools_technologies']),
                'parsed_at': result['parsed_at']
            }
        
        return None