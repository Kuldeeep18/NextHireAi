"""
Job Market Service - Live market data integration
Fetches real-time job market data from Adzuna API with smart fallback
"""

import os
import time
import threading
import requests
import random
from datetime import datetime
from dotenv import load_dotenv


load_dotenv()


class JobMarketService:
    """Service for fetching live job market data"""

    ADZUNA_BASE_URL = "https://api.adzuna.com/v1/api/jobs"
    _cache = {}
    _cache_lock = threading.Lock()

    def __init__(self):
        self.adzuna_app_id = os.environ.get('ADZUNA_APP_ID', '')
        self.adzuna_app_key = os.environ.get('ADZUNA_APP_KEY', '')
        self._cache_ttl = 3600  # 1 hour

    @classmethod
    def clear_cache(cls):
        with cls._cache_lock:
            cls._cache.clear()

    def _get_cache(self, key):
        with self._cache_lock:
            entry = self._cache.get(key)
            if entry is not None:
                if time.time() - entry['timestamp'] < self._cache_ttl:
                    return entry['data']
                self._cache.pop(key, None)
        return None

    def _set_cache(self, key, data):
        with self._cache_lock:
            self._cache[key] = {'data': data, 'timestamp': time.time()}

    def get_live_market_data(self, role, country='in'):
        """Get live market data for a role. Uses Adzuna API if configured, otherwise smart fallback."""
        cache_key = f"market_{role}_{country}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        if self.adzuna_app_id and self.adzuna_app_key:
            try:
                data = self._fetch_adzuna_data(role, country)
                self._set_cache(cache_key, data)
                return data
            except Exception as e:
                print(f"Adzuna API error: {e}, falling back to built-in data")

        data = self._generate_smart_market_data(role, country)
        self._set_cache(cache_key, data)
        return data

    def _fetch_adzuna_data(self, role, country):
        """Fetch real data from Adzuna API"""
        base_url = f"{self.ADZUNA_BASE_URL}/{country}/search/1"

        params = {
            'app_id': self.adzuna_app_id,
            'app_key': self.adzuna_app_key,
            'what': role,
            'results_per_page': 50,
            'content-type': 'application/json'
        }

        response = requests.get(base_url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        results = data.get('results', [])
        total_count = data.get('count', 0)

        salaries = []
        companies = {}
        locations = {}

        for job in results:
            salary_min = job.get('salary_min', 0)
            salary_max = job.get('salary_max', 0)
            if salary_min and salary_min > 0:
                salaries.append(salary_min)
            if salary_max and salary_max > 0:
                salaries.append(salary_max)

            company = job.get('company', {}).get('display_name', '')
            if company:
                companies[company] = companies.get(company, 0) + 1

            loc = job.get('location', {})
            loc_parts = loc.get('area', [])
            # Pick the most specific city-level name, skipping country/state
            loc_name = self._extract_city_name(loc_parts, loc.get('display_name', ''))
            if loc_name:
                locations[loc_name] = locations.get(loc_name, 0) + 1

        avg_salary = sum(salaries) / len(salaries) if salaries else 0
        min_salary = min(salaries) if salaries else 0
        max_salary = max(salaries) if salaries else 0

        top_companies = sorted(companies.items(), key=lambda x: x[1], reverse=True)[:10]
        # Consolidate similar location names and filter generics
        locations = self._consolidate_locations(locations)
        top_locations = sorted(locations.items(), key=lambda x: x[1], reverse=True)[:8]

        if total_count > 1000:
            demand = 'Very High'
        elif total_count > 500:
            demand = 'High'
        elif total_count > 100:
            demand = 'Moderate'
        else:
            demand = 'Low'

        now = datetime.now()
        month = now.month
        if month in [1, 2, 3, 9, 10]:
            seasonal = 'Peak Hiring'
            growth = random.randint(20, 35)
        elif month in [6, 7, 12]:
            seasonal = 'Slow Period'
            growth = random.randint(5, 15)
        else:
            seasonal = 'Moderate'
            growth = random.randint(10, 25)

        # Determine currency based on country
        currency_map = {'in': 'INR', 'us': 'USD', 'gb': 'GBP', 'au': 'AUD', 'ca': 'CAD'}
        currency = currency_map.get(country, 'USD')

        # If Adzuna returned no salary data, blend with built-in intelligence
        fallback = self._generate_smart_market_data(role, country)
        if avg_salary == 0:
            salary_data = fallback['salary']
            histogram = fallback.get('salary_histogram', [])
        else:
            salary_data = {
                'average': round(avg_salary),
                'min': round(min_salary),
                'max': round(max_salary),
                'currency': currency
            }
            histogram = self._build_histogram_from_salaries(salaries)

        # Use built-in hot skills since Adzuna doesn't return skill tags
        hot_skills = fallback.get('hot_skills', [])

        return {
            'source': 'adzuna_live',
            'last_updated': now.isoformat(),
            'role': role,
            'job_count': total_count,
            'demand_level': demand,
            'growth_rate': growth,
            'salary': salary_data,
            'salary_histogram': histogram,
            'top_companies': [{'name': c[0], 'openings': c[1]} for c in top_companies],
            'top_locations': [{'name': l[0], 'count': l[1]} for l in top_locations],
            'hot_skills': hot_skills,
            'demand_trend': {
                'direction': 'up' if growth > 15 else 'stable',
                'percentage': growth,
                'period': 'year-over-year',
                'seasonal_status': seasonal
            }
        }

    # Country/state-level names to skip when extracting city
    _GENERIC_LOCATIONS = {
        'india', 'united states', 'united kingdom', 'australia', 'canada',
        'germany', 'france', 'singapore', 'us', 'uk', 'usa',
        'karnataka', 'telangana', 'maharashtra', 'tamil nadu', 'delhi',
        'west bengal', 'gujarat', 'rajasthan', 'uttar pradesh', 'haryana',
        'kerala', 'andhra pradesh', 'madhya pradesh', 'punjab', 'bihar',
    }

    # Normalize common Adzuna sub-locality names to their parent city
    _LOCATION_ALIASES = {
        'richmond town': 'Bangalore',
        'koramangala': 'Bangalore',
        'whitefield': 'Bangalore',
        'electronic city': 'Bangalore',
        'marathahalli': 'Bangalore',
        'indiranagar': 'Bangalore',
        'hsr layout': 'Bangalore',
        'sarjapur': 'Bangalore',
        'madhapur': 'Hyderabad',
        'hitec city': 'Hyderabad',
        'gachibowli': 'Hyderabad',
        'kondapur': 'Hyderabad',
        'banjara hills': 'Hyderabad',
        'andheri': 'Mumbai',
        'bandra': 'Mumbai',
        'lower parel': 'Mumbai',
        'powai': 'Mumbai',
        'goregaon': 'Mumbai',
        'malad': 'Mumbai',
        'navi mumbai': 'Mumbai',
        'thane': 'Mumbai',
        'gurugram': 'Gurgaon',
        'gurgaon': 'Gurgaon',
        'noida': 'Delhi NCR',
        'new delhi': 'Delhi NCR',
        'delhi': 'Delhi NCR',
        'greater noida': 'Delhi NCR',
        'faridabad': 'Delhi NCR',
        'ghaziabad': 'Delhi NCR',
        'hinjewadi': 'Pune',
        'kharadi': 'Pune',
        'wakad': 'Pune',
        'viman nagar': 'Pune',
        'sholinganallur': 'Chennai',
        'perungudi': 'Chennai',
        'omr': 'Chennai',
        'guindy': 'Chennai',
        'thiruvanmiyur': 'Chennai',
    }

    def _extract_city_name(self, area_parts, display_name):
        """Extract the best city-level name from Adzuna's hierarchical area list"""
        # Try from most specific (last) to least specific, skip generics
        for part in reversed(area_parts):
            lower = part.strip().lower()
            # Check alias map first
            if lower in self._LOCATION_ALIASES:
                return self._LOCATION_ALIASES[lower]
            # Skip country/state level
            if lower in self._GENERIC_LOCATIONS:
                continue
            return part.strip()

        # Fallback to display_name if all area parts were generic
        if display_name:
            lower = display_name.strip().lower()
            if lower in self._LOCATION_ALIASES:
                return self._LOCATION_ALIASES[lower]
            if lower not in self._GENERIC_LOCATIONS:
                return display_name.strip()
        return ''

    def _consolidate_locations(self, locations):
        """Merge sub-localities into parent cities and remove generics"""
        consolidated = {}
        for name, count in locations.items():
            lower = name.strip().lower()
            # Skip generic country/state entries that slipped through
            if lower in self._GENERIC_LOCATIONS:
                continue
            # Handle "City, State" or "Locality, Country" patterns
            if ',' in lower:
                parts = [p.strip() for p in lower.split(',')]
                # Try first part as city
                if parts[0] in self._LOCATION_ALIASES:
                    canonical = self._LOCATION_ALIASES[parts[0]]
                elif parts[0] not in self._GENERIC_LOCATIONS:
                    canonical = parts[0].title()
                else:
                    continue  # e.g. "Karnataka, India" — skip entirely
            else:
                # Check alias
                canonical = self._LOCATION_ALIASES.get(lower, name.strip())
            consolidated[canonical] = consolidated.get(canonical, 0) + count
        return consolidated

    def _build_histogram_from_salaries(self, salaries):
        """Build salary histogram from raw salary values"""
        if not salaries:
            return []

        min_s = min(salaries)
        max_s = max(salaries)
        if min_s == max_s:
            return [{'range': f"₹{int(min_s / 100000)}L", 'min': min_s, 'max': max_s, 'percentage': 100}]

        num_bins = 8
        step = (max_s - min_s) / num_bins
        bins = [0] * num_bins

        for s in salaries:
            idx = min(int((s - min_s) / step), num_bins - 1)
            bins[idx] += 1

        total = len(salaries)
        return [
            {
                'range': f"₹{int((min_s + step * i) / 100000)}L - ₹{int((min_s + step * (i + 1)) / 100000)}L",
                'min': round(min_s + step * i),
                'max': round(min_s + step * (i + 1)),
                'percentage': round(bins[i] / total * 100, 1) if total > 0 else 0
            }
            for i in range(num_bins)
        ]

    def _generate_smart_market_data(self, role, country):
        """Generate market data from built-in intelligence when no API key is configured"""

        market_intel = {
            'Data Scientist': {
                'base_inr': 1200000, 'max_inr': 4500000,
                'base_usd': 95000, 'max_usd': 180000,
                'demand': 'Very High', 'growth': 35, 'jobs': 15400,
                'companies': ['Google', 'Amazon', 'Microsoft', 'Meta', 'Netflix',
                              'Flipkart', 'Swiggy', 'Zomato', 'Paytm', 'PhonePe'],
                'skills': ['Python', 'TensorFlow', 'PyTorch', 'SQL', 'Spark', 'GenAI', 'LLMs', 'MLOps'],
                'cities': ['Bangalore', 'Hyderabad', 'Mumbai', 'Pune', 'Delhi NCR', 'Chennai']
            },
            'Software Engineer': {
                'base_inr': 800000, 'max_inr': 5000000,
                'base_usd': 80000, 'max_usd': 200000,
                'demand': 'Very High', 'growth': 25, 'jobs': 47200,
                'companies': ['Google', 'Microsoft', 'Amazon', 'Apple', 'Meta',
                              'Atlassian', 'Adobe', 'Uber', 'Goldman Sachs', 'Morgan Stanley'],
                'skills': ['DSA', 'System Design', 'React', 'Node.js', 'AWS', 'Docker', 'Kubernetes', 'TypeScript'],
                'cities': ['Bangalore', 'Hyderabad', 'Pune', 'Delhi NCR', 'Mumbai', 'Chennai']
            },
            'Product Manager': {
                'base_inr': 1500000, 'max_inr': 5500000,
                'base_usd': 100000, 'max_usd': 220000,
                'demand': 'High', 'growth': 20, 'jobs': 8300,
                'companies': ['Google', 'Amazon', 'Microsoft', 'Flipkart', 'Razorpay',
                              'CRED', 'PhonePe', 'Groww', 'Zerodha', 'Meesho'],
                'skills': ['SQL', 'Data Analytics', 'A/B Testing', 'User Research', 'Agile', 'Roadmap Planning', 'Stakeholder Mgmt', 'Metrics'],
                'cities': ['Bangalore', 'Mumbai', 'Delhi NCR', 'Hyderabad', 'Pune', 'Gurgaon']
            },
            'DevOps Engineer': {
                'base_inr': 900000, 'max_inr': 4000000,
                'base_usd': 85000, 'max_usd': 175000,
                'demand': 'Very High', 'growth': 30, 'jobs': 12800,
                'companies': ['AWS', 'Google Cloud', 'Microsoft Azure', 'Red Hat', 'HashiCorp',
                              'Atlassian', 'GitLab', 'CircleCI', 'Infosys', 'TCS'],
                'skills': ['Kubernetes', 'Docker', 'Terraform', 'CI/CD', 'AWS', 'Linux', 'Ansible', 'Prometheus'],
                'cities': ['Bangalore', 'Hyderabad', 'Pune', 'Delhi NCR', 'Mumbai', 'Chennai']
            },
            'Machine Learning Engineer': {
                'base_inr': 1400000, 'max_inr': 5000000,
                'base_usd': 110000, 'max_usd': 250000,
                'demand': 'Very High', 'growth': 40, 'jobs': 10500,
                'companies': ['Google DeepMind', 'OpenAI', 'Meta AI', 'Amazon', 'NVIDIA',
                              'Microsoft', 'Apple', 'Tesla', 'Hugging Face', 'Anthropic'],
                'skills': ['PyTorch', 'TensorFlow', 'LLMs', 'GenAI', 'MLOps', 'Transformers', 'RAG', 'Fine-tuning'],
                'cities': ['Bangalore', 'Hyderabad', 'San Francisco', 'Seattle', 'New York', 'London']
            },
            'Frontend Developer': {
                'base_inr': 600000, 'max_inr': 3500000,
                'base_usd': 70000, 'max_usd': 160000,
                'demand': 'High', 'growth': 18, 'jobs': 26100,
                'companies': ['Google', 'Meta', 'Airbnb', 'Vercel', 'Shopify',
                              'Stripe', 'Netflix', 'Figma', 'Canva', 'Atlassian'],
                'skills': ['React', 'Next.js', 'TypeScript', 'Tailwind CSS', 'Vue.js', 'Performance', 'Web Components', 'Testing'],
                'cities': ['Bangalore', 'Mumbai', 'Delhi NCR', 'Hyderabad', 'Pune', 'Remote']
            },
            'Backend Developer': {
                'base_inr': 700000, 'max_inr': 4000000,
                'base_usd': 75000, 'max_usd': 180000,
                'demand': 'Very High', 'growth': 22, 'jobs': 31400,
                'companies': ['Google', 'Amazon', 'Microsoft', 'Uber', 'Stripe',
                              'Goldman Sachs', 'Razorpay', 'Flipkart', 'Zomato', 'Dream11'],
                'skills': ['Node.js', 'Python', 'Java', 'Go', 'PostgreSQL', 'Redis', 'Microservices', 'GraphQL'],
                'cities': ['Bangalore', 'Hyderabad', 'Pune', 'Delhi NCR', 'Mumbai', 'Chennai']
            },
            'Full Stack Developer': {
                'base_inr': 700000, 'max_inr': 4200000,
                'base_usd': 80000, 'max_usd': 190000,
                'demand': 'Very High', 'growth': 24, 'jobs': 36700,
                'companies': ['Google', 'Microsoft', 'Amazon', 'Atlassian', 'Stripe',
                              'Shopify', 'Razorpay', 'Swiggy', 'CRED', 'BrowserStack'],
                'skills': ['React', 'Node.js', 'TypeScript', 'PostgreSQL', 'Docker', 'AWS', 'Next.js', 'MongoDB'],
                'cities': ['Bangalore', 'Mumbai', 'Hyderabad', 'Pune', 'Delhi NCR', 'Chennai']
            },
            'Cloud Architect': {
                'base_inr': 1800000, 'max_inr': 6000000,
                'base_usd': 120000, 'max_usd': 250000,
                'demand': 'High', 'growth': 28, 'jobs': 6200,
                'companies': ['AWS', 'Google Cloud', 'Microsoft Azure', 'IBM', 'Oracle',
                              'Accenture', 'Deloitte', 'Infosys', 'Wipro', 'HCL'],
                'skills': ['AWS', 'Azure', 'GCP', 'Terraform', 'Kubernetes', 'Serverless', 'Cost Optimization', 'Multi-cloud'],
                'cities': ['Bangalore', 'Hyderabad', 'Pune', 'Delhi NCR', 'Mumbai', 'Chennai']
            },
            'Data Engineer': {
                'base_inr': 1000000, 'max_inr': 4200000,
                'base_usd': 90000, 'max_usd': 185000,
                'demand': 'Very High', 'growth': 32, 'jobs': 13800,
                'companies': ['Google', 'Amazon', 'Databricks', 'Snowflake', 'Microsoft',
                              'Netflix', 'Uber', 'Airbnb', 'Flipkart', 'Walmart'],
                'skills': ['Spark', 'Python', 'SQL', 'Airflow', 'Kafka', 'dbt', 'Snowflake', 'Data Modeling'],
                'cities': ['Bangalore', 'Hyderabad', 'Pune', 'Delhi NCR', 'Mumbai', 'Chennai']
            },
            'Cyber Security Analyst': {
                'base_inr': 800000, 'max_inr': 3500000,
                'base_usd': 75000, 'max_usd': 160000,
                'demand': 'High', 'growth': 33, 'jobs': 9200,
                'companies': ['CrowdStrike', 'Palo Alto Networks', 'Cisco', 'IBM Security', 'Microsoft',
                              'Google', 'Deloitte', 'EY', 'KPMG', 'Wipro'],
                'skills': ['SIEM', 'Penetration Testing', 'Cloud Security', 'Network Security', 'IAM', 'SOC', 'Threat Intel', 'Compliance'],
                'cities': ['Bangalore', 'Hyderabad', 'Pune', 'Delhi NCR', 'Mumbai', 'Chennai']
            },
            'UI/UX Designer': {
                'base_inr': 600000, 'max_inr': 3000000,
                'base_usd': 65000, 'max_usd': 140000,
                'demand': 'High', 'growth': 19, 'jobs': 7500,
                'companies': ['Google', 'Apple', 'Meta', 'Figma', 'Adobe',
                              'Canva', 'Razorpay', 'CRED', 'Swiggy', 'Flipkart'],
                'skills': ['Figma', 'User Research', 'Prototyping', 'Design Systems', 'Accessibility', 'Interaction Design', 'Usability Testing', 'Wireframing'],
                'cities': ['Bangalore', 'Mumbai', 'Delhi NCR', 'Hyderabad', 'Pune', 'Remote']
            }
        }

        # Find best matching role
        role_data = None
        role_lower = role.lower()
        for key, val in market_intel.items():
            if key.lower() == role_lower:
                role_data = val
                break

        if not role_data:
            for key, val in market_intel.items():
                key_words = key.lower().split()
                if any(word in role_lower for word in key_words if len(word) > 3):
                    role_data = val
                    break

        if not role_data:
            role_data = market_intel['Software Engineer']

        now = datetime.now()
        # Time-based variance for realistic "live" feel (local RNG avoids mutating global state)
        day_seed = now.year * 1000 + now.timetuple().tm_yday
        day_rng = random.Random(day_seed)
        variance = 1 + day_rng.uniform(-0.05, 0.05)

        base_inr = role_data['base_inr']
        max_inr = role_data['max_inr']
        avg_inr = (base_inr + max_inr) / 2

        # Seasonal hiring factor
        month = now.month
        if month in [1, 2, 3, 9, 10]:
            seasonal = 'Peak Hiring'
            seasonal_factor = 1.12
        elif month in [6, 7, 12]:
            seasonal = 'Slow Period'
            seasonal_factor = 0.88
        else:
            seasonal = 'Moderate'
            seasonal_factor = 1.0

        job_count = int(role_data['jobs'] * seasonal_factor * variance)

        # Generate openings per company with a local deterministic RNG
        role_rng = random.Random(day_seed + hash(role))
        company_openings = [role_rng.randint(8, 65) for _ in role_data['companies']]

        return {
            'source': 'market_intelligence',
            'last_updated': now.isoformat(),
            'role': role,
            'job_count': job_count,
            'demand_level': role_data['demand'],
            'growth_rate': role_data['growth'],
            'salary': {
                'average': round(avg_inr * variance),
                'min': round(base_inr * variance),
                'max': round(max_inr * variance),
                'currency': 'INR',
                'average_usd': round((role_data['base_usd'] + role_data['max_usd']) / 2 * variance),
                'min_usd': round(role_data['base_usd'] * variance),
                'max_usd': round(role_data['max_usd'] * variance)
            },
            'salary_histogram': self._generate_salary_distribution(base_inr, max_inr, variance),
            'top_companies': [
                {'name': c, 'openings': o}
                for c, o in zip(role_data['companies'], company_openings)
            ],
            'top_locations': [
                {'name': city, 'count': int(job_count * w)}
                for city, w in zip(
                    role_data['cities'],
                    [0.35, 0.20, 0.15, 0.12, 0.10, 0.08][:len(role_data['cities'])]
                )
            ],
            'hot_skills': role_data['skills'],
            'demand_trend': {
                'direction': 'up' if role_data['growth'] > 15 else 'stable',
                'percentage': role_data['growth'],
                'period': 'year-over-year',
                'seasonal_status': seasonal
            }
        }

    def _generate_salary_distribution(self, base, max_sal, variance):
        """Generate bell-curve salary distribution histogram"""
        step = (max_sal - base) / 8
        weights = [0.04, 0.08, 0.16, 0.26, 0.24, 0.13, 0.06, 0.03]

        return [
            {
                'range': f"₹{int((base + step * i) / 100000)}L - ₹{int((base + step * (i + 1)) / 100000)}L",
                'min': round((base + step * i) * variance),
                'max': round((base + step * (i + 1)) * variance),
                'percentage': round(w * 100, 1)
            }
            for i, w in enumerate(weights)
        ]

    def get_active_jobs(self, title, location='United States', offset=0, limit=10):
        """Fetch active job listings from RapidAPI Active Jobs DB endpoint."""
        title = (title or '').strip()
        location = (location or 'United States').strip()
        offset = max(0, int(offset or 0))
        limit = max(1, min(25, int(limit or 10)))

        cache_key = f"active_jobs_{title}_{location}_{offset}_{limit}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        rapidapi_key = os.environ.get('RAPIDAPI_KEY', '')
        rapidapi_key_backup = os.environ.get('RAPIDAPI_KEY_BACKUP', '')
        rapidapi_host = os.environ.get('RAPIDAPI_HOST', 'active-jobs-db.p.rapidapi.com')
        base_url = os.environ.get(
            'RAPIDAPI_ACTIVE_JOBS_URL',
            f"https://{rapidapi_host}/active-ats-1h"
        )

        if not rapidapi_key and not rapidapi_key_backup:
            fallback_data = self._fetch_active_jobs_from_adzuna(
                title=title, location=location, offset=offset, limit=limit
            )
            if fallback_data:
                self._set_cache(cache_key, fallback_data)
                return fallback_data
            return {
                'source': 'rapidapi_active_jobs',
                'query': {'title': title, 'location': location, 'offset': offset, 'limit': limit},
                'total_results': 0,
                'jobs': [],
                'error': 'RapidAPI key is not configured'
            }

        keys_to_try = []
        for candidate in [rapidapi_key, rapidapi_key_backup]:
            if not candidate:
                continue
            keys_to_try.append(candidate)
            # Some copied keys accidentally include one extra leading character.
            if candidate.startswith('cc'):
                keys_to_try.append(candidate[1:])

        # Deduplicate while preserving order
        deduped = []
        seen = set()
        for k in keys_to_try:
            if k in seen:
                continue
            deduped.append(k)
            seen.add(k)

        params = {
            'offset': offset,
            'title_filter': f'"{title}"' if title else '',
            'location_filter': f'"{location}"',
            'description_type': 'text'
        }

        payload = None
        last_error = None
        for key in deduped:
            headers = {
                'x-rapidapi-key': key,
                'x-rapidapi-host': rapidapi_host,
                'Content-Type': 'application/json'
            }
            try:
                response = requests.get(base_url, headers=headers, params=params, timeout=20)
                response.raise_for_status()
                payload = response.json()
                break
            except requests.exceptions.HTTPError as e:
                last_error = str(e)
                status = getattr(e.response, 'status_code', None)
                if status in (401, 403, 429) or (status is not None and status >= 500):
                    continue
                break
            except Exception as e:
                last_error = str(e)
                break

        if payload is None:
            fallback_data = self._fetch_active_jobs_from_adzuna(
                title=title, location=location, offset=offset, limit=limit
            )
            if fallback_data:
                self._set_cache(cache_key, fallback_data)
                return fallback_data
            return {
                'source': 'rapidapi_active_jobs',
                'query': {'title': title, 'location': location, 'offset': offset, 'limit': limit},
                'total_results': 0,
                'jobs': [],
                'error': f'RapidAPI request failed: {last_error}'
            }

        raw_items = []
        if isinstance(payload, list):
            raw_items = payload
        elif isinstance(payload, dict):
            for key in ('jobs', 'data', 'results', 'items'):
                if isinstance(payload.get(key), list):
                    raw_items = payload.get(key)
                    break

        jobs = []
        for item in raw_items[:limit]:
            if not isinstance(item, dict):
                continue

            title_val = item.get('title') or item.get('job_title') or item.get('name') or 'Untitled Role'
            company_val = item.get('company') or item.get('company_name') or item.get('organization') or 'Unknown Company'
            location_val = item.get('location') or item.get('city') or item.get('country') or 'Location not specified'
            posted_val = item.get('date_posted') or item.get('posted_at') or item.get('created_at') or ''
            source_val = item.get('source') or item.get('site') or 'RapidAPI'

            apply_url = ''
            for key in ('url', 'job_url', 'job_link', 'apply_url', 'link'):
                if item.get(key):
                    apply_url = item.get(key)
                    break

            snippet = item.get('description') or item.get('snippet') or item.get('job_description') or ''
            if snippet and len(snippet) > 260:
                snippet = snippet[:257] + '...'

            jobs.append({
                'title': str(title_val),
                'company': str(company_val),
                'location': str(location_val),
                'posted': str(posted_val),
                'source': str(source_val),
                'apply_url': str(apply_url),
                'snippet': str(snippet)
            })

        result = {
            'source': 'rapidapi_active_jobs',
            'query': {'title': title, 'location': location, 'offset': offset, 'limit': limit},
            'total_results': len(raw_items),
            'jobs': jobs
        }
        self._set_cache(cache_key, result)
        return result

    def _fetch_active_jobs_from_adzuna(self, title, location, offset, limit):
        """Fallback active jobs source from Adzuna when RapidAPI is unavailable."""
        if not self.adzuna_app_id or not self.adzuna_app_key:
            return None

        try:
            country = 'in'
            loc_lower = (location or '').lower()
            if 'united states' in loc_lower or loc_lower in ('us', 'usa'):
                country = 'us'
            elif 'united kingdom' in loc_lower or loc_lower in ('uk', 'gb'):
                country = 'gb'

            page = max(1, (offset // max(1, limit)) + 1)
            url = f"{self.ADZUNA_BASE_URL}/{country}/search/{page}"
            params = {
                'app_id': self.adzuna_app_id,
                'app_key': self.adzuna_app_key,
                'what': title,
                'where': location,
                'results_per_page': limit,
                'content-type': 'application/json'
            }
            response = requests.get(url, params=params, timeout=15)
            response.raise_for_status()
            payload = response.json()

            results = payload.get('results', [])
            jobs = []
            for item in results:
                company = item.get('company', {}).get('display_name', 'Unknown Company')
                location_obj = item.get('location', {})
                location_name = location_obj.get('display_name', location or 'Location not specified')
                jobs.append({
                    'title': str(item.get('title', 'Untitled Role')),
                    'company': str(company),
                    'location': str(location_name),
                    'posted': str(item.get('created', 'Recently')),
                    'source': 'Adzuna',
                    'apply_url': str(item.get('redirect_url', '')),
                    'snippet': str(item.get('description', '')[:260] + '...' if item.get('description') and len(item.get('description')) > 260 else item.get('description', ''))
                })

            return {
                'source': 'adzuna_active_jobs_fallback',
                'query': {'title': title, 'location': location, 'offset': offset, 'limit': limit},
                'total_results': int(payload.get('count', len(jobs))),
                'jobs': jobs
            }
        except Exception:
            return None
