"""
OpenRouter AI CV Analysis Service
Uses OpenRouter API to analyze CVs with AI,
replacing traditional regex/library-based parsing with intelligent extraction.
"""

import json
import math
import os
import re
import time
import requests
from dotenv import load_dotenv

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_APP_REFERER = "http://localhost:5000"
OPENROUTER_APP_TITLE = "NextHire AI"

load_dotenv()


def _get_openrouter_api_key():
    """Fetch OpenRouter API key from environment variables."""
    return (
        os.environ.get('OPENROUTER_API_KEY')
        or os.environ.get('OPEN_ROUTER_API_KEY')
        or os.environ.get('OPENROUTER_KEY')
    )


def _get_openrouter_backup_api_key():
    """Fetch backup OpenRouter API key from environment variables."""
    return (
        os.environ.get('OPENROUTER_API_KEY_BACKUP')
        or os.environ.get('OPENROUTER_BACKUP_API_KEY')
    )


def _get_gemini_api_key():
    """Fetch Gemini API key from environment variables."""
    return os.environ.get('GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY_BACKUP')


def _get_github_models_token():
    """Fetch GitHub Models token from environment variables."""
    return (
        os.environ.get('GITHUB_MODELS_TOKEN')
        or os.environ.get('GITHUB_API_KEY')
        or os.environ.get('GITHUB_TOKEN')
    )


class OpenRouterCVService:
    """Service for AI-powered CV parsing and analysis using OpenRouter"""

    def __init__(self):
        self.api_key = _get_openrouter_api_key()
        self.backup_api_key = _get_openrouter_backup_api_key()
        self.gemini_api_key = _get_gemini_api_key()
        self.gemini_model = os.environ.get('GEMINI_FALLBACK_MODEL', 'gemini-2.0-flash-lite')
        self.github_models_token = _get_github_models_token()
        self.github_models_url = os.environ.get('GITHUB_MODELS_URL', 'https://models.github.ai/inference/chat/completions')
        self.github_models_model = os.environ.get('GITHUB_MODELS_MODEL', 'deepseek-r1')
        self.api_url = os.environ.get('OPENROUTER_API_URL', OPENROUTER_API_URL)
        self.model = os.environ.get('OPENROUTER_MODEL', 'deepseek/deepseek-r1:free')
        self.fallback_model = os.environ.get('OPENROUTER_FALLBACK_MODEL', 'meta-llama/llama-3-8b-instruct')
        self.backup_model = os.environ.get('OPENROUTER_BACKUP_MODEL', 'meta-llama/llama-3-8b-instruct')
        self.referer = os.environ.get('OPENROUTER_APP_REFERER', OPENROUTER_APP_REFERER)
        self.app_title = os.environ.get('OPENROUTER_APP_TITLE', OPENROUTER_APP_TITLE)

    def _request_with_github_models(self, prompt, max_tokens=4000):
        """Execute GitHub Models request and return plain text response."""
        if not self.github_models_token:
            raise Exception('GitHub Models token not configured')

        headers = {
            'Authorization': f'Bearer {self.github_models_token}',
            'Content-Type': 'application/json'
        }
        payload = {
            'model': self.github_models_model,
            'messages': [
                {
                    'role': 'system',
                    'content': 'You are an expert CV/Resume analyst. Always respond with valid JSON only, no markdown, no code blocks, no extra text.'
                },
                {
                    'role': 'user',
                    'content': prompt
                }
            ],
            'temperature': 0.1,
            'max_tokens': max_tokens
        }

        response = requests.post(self.github_models_url, headers=headers, json=payload, timeout=120)
        if not response.ok:
            raise Exception(f"GitHub Models request failed ({response.status_code}): {response.text}")

        data = response.json()
        choices = data.get('choices', [])
        if not choices:
            raise Exception('GitHub Models returned no choices')

        message = choices[0].get('message', {})
        content = message.get('content')
        if not content:
            raise Exception('GitHub Models returned empty content')

        return str(content).strip()

    def _request_with_credentials(self, api_key, model, prompt, max_tokens=4000):
        """Execute a single OpenRouter request with retries for rate limits."""
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": self.referer,
            "X-OpenRouter-Title": self.app_title,
        }
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are an expert CV/Resume analyst. Always respond with valid JSON only, no markdown, no code blocks, no extra text."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "plugins": [
                {"id": "response-healing"}
            ],
        }

        max_retries = 2
        last_error = None
        for attempt in range(max_retries):
            response = requests.post(
                self.api_url,
                headers=headers,
                json=payload,
                timeout=120
            )
            if response.status_code == 429:
                last_error = f"OpenRouter rate limited (429) for model {model}"
                if attempt < max_retries - 1:
                    wait_time = 2 ** (attempt + 1)
                    print(f"Rate limited for model {model}, retrying in {wait_time}s (attempt {attempt + 1}/{max_retries})")
                    time.sleep(wait_time)
                continue

            if not response.ok:
                try:
                    error_payload = response.json()
                    error_message = error_payload.get("error", {}).get("message") or response.text
                except ValueError:
                    error_message = response.text
                last_error = f"OpenRouter request failed ({response.status_code}) for model {model}: {error_message}"
                raise Exception(last_error)

            data = response.json()
            if "choices" in data and len(data["choices"]) > 0:
                return data["choices"][0]["message"]["content"].strip()
            last_error = f"No response choices from OpenRouter for model {model}"

        raise Exception(last_error or f"Rate limited after retries for model {model}")

    def _expand_model_candidates(self, model_name):
        """Generate model name variants for provider compatibility."""
        candidates = []
        if model_name:
            candidates.append(model_name)
            if ':free' in model_name:
                candidates.append(model_name.replace(':free', ''))
        # Preserve order while deduplicating.
        return list(dict.fromkeys(candidates))

    def _request_with_gemini(self, prompt, max_tokens=4000):
        """Execute Gemini fallback request and return plain text response."""
        if not self.gemini_api_key:
            raise Exception('Gemini API key not configured for fallback')

        gemini_url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.gemini_api_key}"
        generation_config = {
            'temperature': 0.1,
            'responseMimeType': 'application/json'
        }
        if isinstance(max_tokens, int) and not isinstance(max_tokens, bool) and max_tokens > 0:
            generation_config['maxOutputTokens'] = max_tokens

        payload = {
            'contents': [
                {
                    'parts': [
                        {'text': prompt}
                    ]
                }
            ],
            'generationConfig': generation_config
        }

        response = requests.post(gemini_url, json=payload, timeout=120)
        if not response.ok:
            raise Exception(f"Gemini fallback failed ({response.status_code}): {response.text}")

        data = response.json()
        candidates = data.get('candidates', [])
        if not candidates:
            raise Exception('Gemini fallback returned no candidates')

        parts = candidates[0].get('content', {}).get('parts', [])
        if not parts or 'text' not in parts[0]:
            raise Exception('Gemini fallback returned no text payload')

        return parts[0]['text'].strip()

    def _call_openrouter(self, prompt, max_tokens=4000):
        """Make AI request with OpenRouter-first sequence, then GitHub Models and Gemini."""
        errors = []

        # 1) OpenRouter primary key (best/fastest configured path)
        if self.api_key:
            primary_candidates = []
            primary_candidates.extend(self._expand_model_candidates(self.model))
            if self.fallback_model and self.fallback_model != self.model:
                primary_candidates.extend(self._expand_model_candidates(self.fallback_model))

            for model_candidate in list(dict.fromkeys(primary_candidates)):
                try:
                    print(f"OpenRouter attempt strategy=primary, model={model_candidate}")
                    return self._request_with_credentials(self.api_key, model_candidate, prompt, max_tokens=max_tokens)
                except Exception as e:
                    errors.append(f"primary:{str(e)}")
                    print(f"OpenRouter failover step failed (primary): {str(e)}")

        # 2) OpenRouter backup key (prefer meta-llama model for reliability)
        if self.backup_api_key:
            backup_candidates = []
            backup_candidates.extend(self._expand_model_candidates(self.backup_model))
            if self.model and self.model != self.backup_model:
                backup_candidates.extend(self._expand_model_candidates(self.model))

            for model_candidate in list(dict.fromkeys(backup_candidates)):
                try:
                    print(f"OpenRouter attempt strategy=backup, model={model_candidate}")
                    return self._request_with_credentials(self.backup_api_key, model_candidate, prompt, max_tokens=max_tokens)
                except Exception as e:
                    errors.append(f"backup:{str(e)}")
                    print(f"OpenRouter failover step failed (backup): {str(e)}")

        # 3) GitHub Models
        if self.github_models_token:
            try:
                print(f"Trying GitHub Models provider, model={self.github_models_model}")
                return self._request_with_github_models(prompt, max_tokens=max_tokens)
            except Exception as github_error:
                errors.append(f"github-models:{str(github_error)}")
                print(f"GitHub Models step failed: {str(github_error)}")

        # 4) Gemini
        if self.gemini_api_key:
            try:
                print(f"Trying Gemini fallback model={self.gemini_model}")
                return self._request_with_gemini(prompt, max_tokens=max_tokens)
            except Exception as gemini_error:
                errors.append(f"gemini-fallback:{str(gemini_error)}")

        # 5) Local fallback is handled by calling methods (e.g. analyze_cv -> _fallback_analysis).
        raise Exception("All AI provider strategies failed: " + " | ".join(errors))

    def _parse_json_response(self, response_text):
        """Parse JSON from AI response, handling various formats"""
        if not response_text:
            return None

        cleaned_text = response_text.strip()

        # Try direct JSON parsing
        try:
            return json.loads(cleaned_text)
        except json.JSONDecodeError:
            pass

        # Try extracting from markdown code blocks
        try:
            json_match = re.search(r'```(?:json)?\s*\n?(.*?)\n?\s*```', cleaned_text, re.DOTALL)
            if json_match:
                return json.loads(json_match.group(1).strip())
        except (json.JSONDecodeError, AttributeError):
            pass

        # Try common cleanup for slightly malformed JSON
        try:
            normalized = cleaned_text
            normalized = re.sub(r'^```(?:json)?\s*', '', normalized)
            normalized = re.sub(r'\s*```$', '', normalized)
            normalized = normalized.replace('“', '"').replace('”', '"').replace("‘", "'").replace("’", "'")
            normalized = re.sub(r',\s*([}\]])', r'\1', normalized)
            return json.loads(normalized.strip())
        except json.JSONDecodeError:
            pass

        # Try finding JSON object in the response
        try:
            start = cleaned_text.index('{')
            end = cleaned_text.rindex('}') + 1
            snippet = cleaned_text[start:end]
            snippet = re.sub(r',\s*([}\]])', r'\1', snippet)
            return json.loads(snippet)
        except (ValueError, json.JSONDecodeError):
            pass

        print(f"⚠ Failed to parse OpenRouter JSON response: {cleaned_text[:500]}")
        return None

    _MAX_EXPERIENCE_YEARS = 50.0
    _MAX_MATCH_COUNT = 10000

    _EDUCATION_LEVELS = {
        'phd': 'PhD',
        'masters': 'Masters',
        'bachelors': 'Bachelors',
        'diploma': 'Diploma',
        'high school': 'High School',
        'not specified': 'Not Specified',
    }

    @staticmethod
    def _coerce_bounded_float(value, default, min_val=None, max_val=None):
        """Safely convert a value to a finite bounded float, rejecting booleans and overflows."""
        if isinstance(value, bool) or value is None:
            return default
        try:
            num = float(str(value).strip()) if isinstance(value, str) else float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(num):
            return default
        if min_val is not None:
            num = max(min_val, num)
        if max_val is not None:
            num = min(max_val, num)
        return num

    @classmethod
    def _coerce_bounded_int(cls, value, default, min_val=None, max_val=None):
        """Safely convert a value to a bounded int, rejecting booleans."""
        num = cls._coerce_bounded_float(value, None, min_val=min_val, max_val=max_val)
        if num is None:
            return default
        result = int(round(num))
        if min_val is not None:
            result = max(int(min_val), result)
        if max_val is not None:
            result = min(int(max_val), result)
        return result

    @staticmethod
    def _normalize_string_list(value, limit=None):
        """Convert an untrusted LLM list field into a clean list of non-empty strings."""
        if not isinstance(value, list):
            return []
        items = []
        for entry in value:
            if isinstance(entry, bool) or entry is None:
                continue
            if isinstance(entry, (str, int, float)):
                cleaned = str(entry).strip()
                if cleaned:
                    items.append(cleaned)
            if limit is not None and len(items) >= limit:
                break
        return items

    @classmethod
    def _normalize_extracted_skills(cls, raw_skills):
        """Normalize LLM extracted_skills entries into consistent dicts."""
        if not isinstance(raw_skills, list):
            return []

        normalized = []
        for item in raw_skills:
            if isinstance(item, str):
                skill_name = item.strip()
                if not skill_name:
                    continue
                normalized.append({
                    "skill_name": skill_name,
                    "category": "Technical Skills",
                    "subcategory": "Technical",
                    "confidence_score": 0.7,
                    "match_count": 1,
                    "weight": 0.7,
                })
                continue

            if not isinstance(item, dict):
                continue

            raw_name = item.get("skill_name")
            if raw_name is None:
                raw_name = item.get("name")
            if not isinstance(raw_name, str):
                continue
            skill_name = raw_name.strip()
            if not skill_name:
                continue

            category = item.get("category")
            if not isinstance(category, str) or not category.strip():
                category = "Technical Skills"
            else:
                category = category.strip()

            subcategory = item.get("subcategory")
            if not isinstance(subcategory, str) or not subcategory.strip():
                subcategory = "Technical"
            else:
                subcategory = subcategory.strip()

            confidence = cls._coerce_bounded_float(
                item.get("confidence_score"), default=0.7, min_val=0.0, max_val=1.0
            )
            match_count = cls._coerce_bounded_int(
                item.get("match_count"),
                default=1,
                min_val=1,
                max_val=cls._MAX_MATCH_COUNT,
            )
            weight = cls._coerce_bounded_float(
                item.get("weight"), default=0.7, min_val=0.5, max_val=1.0
            )

            normalized.append({
                "skill_name": skill_name,
                "category": category,
                "subcategory": subcategory,
                "confidence_score": round(confidence, 2),
                "match_count": match_count,
                "weight": round(weight, 2),
            })

        return normalized

    @classmethod
    def _normalize_education_level(cls, value):
        """Normalize education_level against canonical values."""
        if not isinstance(value, str):
            return "Not Specified"
        cleaned = value.strip()
        if not cleaned:
            return "Not Specified"
        return cls._EDUCATION_LEVELS.get(cleaned.lower(), "Not Specified")

    def parse_cv_with_ai(self, raw_text):
        """
        Use AI to extract all structured data from CV text.
        Replaces regex/NLTK/taxonomy-based parsing entirely.
        Returns structured parsed data similar to CVParserService.parse_cv() output.
        """
        prompt = f"""Analyze the following CV/Resume text and extract structured information.

IMPORTANT: Respond ONLY with valid JSON. No markdown, no code blocks, no extra text.

CV TEXT:
---
{raw_text[:10000]}
---

Extract and return a JSON object with EXACTLY this structure:
{{
    "extracted_skills": [
        {{
            "skill_name": "<skill name>",
            "category": "<one of: Programming Languages, Web Technologies, Backend Frameworks, Databases, Cloud & DevOps, Data Science & ML, Mobile Development, Version Control & Tools, Testing, Methodologies & Concepts, Technical Skills>",
            "subcategory": "Technical",
            "confidence_score": <float 0.0-1.0 based on how clearly mentioned>,
            "match_count": <int, estimated mentions>,
            "weight": <float 0.5-1.0 based on importance>
        }}
    ],
    "experience_years": <number or 0 if not found>,
    "education_level": "<one of: PhD, Masters, Bachelors, Diploma, High School, Not Specified>",
    "certifications": ["<certification 1>", "<certification 2>"],
    "projects": ["<brief project description 1>", "<brief project description 2>"],
    "tools_technologies": ["<tool 1>", "<tool 2>"]
}}

Rules:
- Extract ALL technical skills mentioned (programming languages, frameworks, databases, tools, cloud services, methodologies etc.)
- Be thorough - include every skill you can identify from the text
- Set confidence_score higher (0.8-1.0) for skills with clear context/evidence, lower (0.5-0.7) for briefly mentioned ones
- For experience_years, extract the total years of professional experience
- For education, identify the highest level achieved
- Extract real certifications mentioned (AWS, Google, Microsoft, etc.)
- Extract project names/descriptions mentioned
- List all tools and technologies mentioned"""

        try:
            response_text = self._call_openrouter(prompt)
            parsed = self._parse_json_response(response_text)

            if isinstance(parsed, dict) and "extracted_skills" in parsed:
                extracted_skills = self._normalize_extracted_skills(parsed.get("extracted_skills"))
                exp_val = self._coerce_bounded_float(
                    parsed.get("experience_years"),
                    default=0.0,
                    min_val=0.0,
                    max_val=self._MAX_EXPERIENCE_YEARS,
                )
                experience_years = int(exp_val) if exp_val.is_integer() else round(exp_val, 2)
                education_level = self._normalize_education_level(parsed.get("education_level"))
                certifications = self._normalize_string_list(parsed.get("certifications"))
                projects = self._normalize_string_list(parsed.get("projects"), limit=10)
                tools_technologies = self._normalize_string_list(parsed.get("tools_technologies"))

                print("✓ OpenRouter AI CV parsing completed successfully")
                return {
                    "success": True,
                    "extracted_skills": extracted_skills,
                    "experience_years": experience_years,
                    "education_level": education_level,
                    "certifications": certifications,
                    "projects": projects,
                    "tools_technologies": tools_technologies,
                    "skill_count": len(extracted_skills),
                    "text_length": len(raw_text)
                }
            else:
                print("⚠ OpenRouter returned unparseable response for CV parsing")
                return {"success": False, "error": "AI returned invalid response"}

        except Exception as e:
            print(f"⚠ OpenRouter CV parsing failed: {str(e)}")
            return {"success": False, "error": str(e)}

    def analyze_cv(self, raw_text):
        """
        AI-powered CV quality analysis and verification.
        Replaces GeminiCVService.analyze_cv().
        Returns structured analysis with quality score, summary, skills, etc.
        """
        prompt = f"""You are an expert CV/Resume analyst and career advisor. Analyze the following CV text and provide a comprehensive verification report.

IMPORTANT: Respond ONLY with valid JSON, no markdown formatting, no code blocks, no extra text.

CV TEXT:
---
{raw_text[:8000]}
---

Provide your analysis as a JSON object with EXACTLY this structure:
{{
    "quality_score": <number 0-100 representing overall CV quality>,
    "professional_summary": "<2-3 sentence AI-generated professional summary of the candidate>",
    "full_summary": "<5-8 sentence detailed summary covering profile, strengths, weak areas, and immediate improvements>",
    "experience_level": "<one of: Entry Level, Junior, Mid-Level, Senior, Lead, Executive>",
    "estimated_experience_years": <number>,
    "verified_skills": [
        {{
            "skill_name": "<skill>",
            "proficiency": "<Beginner|Intermediate|Advanced|Expert>",
            "evidence": "<brief evidence found in CV>"
        }}
    ],
    "strengths": [
        "<strength 1>",
        "<strength 2>",
        "<strength 3>"
    ],
    "improvement_suggestions": [
        {{
            "area": "<area to improve>",
            "suggestion": "<specific actionable recommendation>",
            "priority": "<High|Medium|Low>"
        }}
    ],
    "ats_tips": [
        "<ATS optimization tip 1>",
        "<ATS optimization tip 2>",
        "<ATS optimization tip 3>"
    ],
    "checklist": [
        {{
            "category": "<section name>",
            "items": [
                {{"name": "<item>", "detected": <true|false>, "note": "<short note>"}}
            ]
        }}
    ],
    "is_valid_cv": <true if this appears to be a genuine CV/resume, false otherwise>,
    "verification_notes": "<brief notes on the CV's authenticity and completeness>"
}}

Be thorough but concise. Focus on actionable insights. Limit verified_skills to the top 15 most relevant skills found. Provide 3-5 improvement suggestions."""

        try:
            response_text = self._call_openrouter(prompt)
            analysis = self._parse_json_response(response_text)

            if analysis:
                analysis["ai_available"] = True
                print("✓ OpenRouter AI CV analysis completed successfully")
                return analysis
            else:
                print("⚠ OpenRouter returned unparseable analysis response, using fallback")
                return self._fallback_analysis()

        except Exception as e:
            print(f"⚠ OpenRouter AI analysis failed: {str(e)}")
            return self._fallback_analysis()

    def _fallback_analysis(self):
        """Return a fallback response when OpenRouter is unavailable"""
        return {
            "quality_score": None,
            "professional_summary": "AI analysis is temporarily unavailable. Your CV has been uploaded and parsed successfully using our standard analysis.",
            "full_summary": "AI summary is unavailable right now. Upload succeeded and parsing completed. Please retry for full AI narrative insights.",
            "experience_level": None,
            "estimated_experience_years": None,
            "verified_skills": [],
            "strengths": [],
            "improvement_suggestions": [],
            "ats_tips": [],
            "checklist": [],
            "is_valid_cv": True,
            "verification_notes": "AI verification was skipped. Standard parsing completed successfully.",
            "ai_available": False
        }

    def analyze_cv_compliance(self, raw_text, rule_based_context=None):
        """AI-powered deep CV compliance analysis for dashboard compliance checks."""
        context_json = json.dumps(rule_based_context or {}, ensure_ascii=True)
        prompt = f"""You are an expert ATS and hiring compliance reviewer.

Analyze the CV text and provide a strict, practical compliance report.
If rule-based context is provided, use it to complement your review.

IMPORTANT: Respond ONLY with valid JSON. No markdown. No extra text.

CV TEXT:
---
{raw_text[:10000]}
---

RULE-BASED CONTEXT:
---
{context_json[:4000]}
---

Return JSON with EXACTLY this structure:
{{
  "ai_available": true,
  "overall_assessment": "<1-2 sentence overall assessment>",
    "full_summary": "<5-8 sentence detailed compliance summary with practical interpretation>",
  "ats_readiness_score": <number 0-100>,
  "strengths": ["<strength 1>", "<strength 2>", "<strength 3>"],
  "critical_gaps": ["<gap 1>", "<gap 2>", "<gap 3>"],
    "checklist": [
        {{
            "category": "<section name>",
            "items": [
                {{"name": "<criterion>", "detected": <true|false>, "note": "<short note>"}}
            ]
        }}
    ],
  "section_feedback": {{
    "summary": "<feedback>",
    "experience": "<feedback>",
    "skills": "<feedback>",
    "education": "<feedback>",
    "projects": "<feedback>",
    "ats_format": "<feedback>"
  }},
  "ats_issues": ["<issue 1>", "<issue 2>", "<issue 3>"],
  "recommended_actions": [
    {{"priority": "High", "action": "<action>", "why": "<reason>"}},
    {{"priority": "Medium", "action": "<action>", "why": "<reason>"}},
    {{"priority": "Low", "action": "<action>", "why": "<reason>"}}
  ]
}}

Constraints:
- Keep output concise and actionable.
- If evidence is weak, explicitly mention uncertainty.
- recommended_actions must be specific and practical.
"""

        try:
            response_text = self._call_openrouter(prompt, max_tokens=2500)
            analysis = self._parse_json_response(response_text)

            if analysis and isinstance(analysis, dict):
                analysis['ai_available'] = bool(analysis.get('ai_available', True))
                if 'recommended_actions' not in analysis or not isinstance(analysis['recommended_actions'], list):
                    analysis['recommended_actions'] = []
                return analysis

            return self._fallback_compliance_analysis()

        except Exception as e:
            print(f"Warning: OpenRouter compliance analysis failed: {str(e)}")
            return self._fallback_compliance_analysis()

    def _fallback_compliance_analysis(self):
        """Fallback compliance response when OpenRouter is unavailable."""
        return {
            "ai_available": False,
            "overall_assessment": "AI compliance analysis is currently unavailable. Rule-based compliance scoring is shown.",
            "full_summary": "AI compliance summary is unavailable in this run.",
            "ats_readiness_score": None,
            "strengths": [],
            "critical_gaps": [],
            "checklist": [],
            "section_feedback": {
                "summary": "",
                "experience": "",
                "skills": "",
                "education": "",
                "projects": "",
                "ats_format": ""
            },
            "ats_issues": [],
            "recommended_actions": []
        }
