# NextHire AI (SkillMatrix)

AI-powered CV intelligence platform built with Flask. The app helps users upload and parse resumes, compare role fit, analyze skill gaps, track hiring readiness, explore market trends, and practice interviews with AI support.

## What This Project Does

- User authentication with:
  - Email/password login and registration
  - Google OAuth login
  - OTP-based password reset
- CV workflow:
  - Upload PDF/DOCX resumes
  - Parse CV content into structured skills/experience data
  - Store versioned CV uploads per user
- Role and company analysis:
  - Match CV against target job roles
  - Compare fit across multiple roles
  - Company preference-aware scoring
  - Skill gap and ATS optimization insights
- Hiring intelligence:
  - Hiring readiness score and improvement recommendations
  - Career growth analytics and salary/location insights
  - Live market and active jobs integrations (with API-key fallbacks)
- Interview prep:
  - AI-generated interview prep kits
  - Live interview simulation (Q&A, feedback, report)
  - Optional voice transcription for spoken answers
- Roadmaps:
  - Curated roadmap links by domain (Frontend, Backend, DevOps, ML, etc.)

## Tech Stack

- Backend: Flask 3, Flask-Session
- Database: SQLite
- CV parsing: PyPDF2, python-docx
- AI providers: OpenRouter (primary), optional GitHub Models and Gemini fallback
- Data libraries: pandas, numpy, nltk
- HTTP integrations: requests
- Auth/security: bcrypt, OAuth 2.0 (Google)

## Project Structure

```text
SkillMatrix/
├─ app.py                     # Flask app factory and blueprint registration
├─ init_db.py                 # DB seeding for role-skills and company preferences
├─ requirements.txt
├─ .env.example
├─ data/
│  ├─ database.py             # Schema + base seed (skills/roles/companies)
│  └─ tech_salaries.csv
├─ routes/
│  ├─ auth_routes.py
│  ├─ cv_routes.py
│  ├─ analysis_routes.py
│  ├─ dashboard_routes.py
│  ├─ interview_prep_routes.py
│  └─ roadmap_routes.py
├─ services/
│  ├─ cv_parser_service.py
│  ├─ openrouter_cv_service.py
│  ├─ analysis_service.py
│  ├─ hiring_readiness_service.py
│  ├─ job_market_service.py
│  ├─ interview_agent_service.py
│  └─ ...
├─ templates/                 # Jinja templates
├─ static/                    # CSS/JS/images
└─ uploads/                   # User CV uploads
```

## Prerequisites

- Python 3.10+
- pip
- Internet access for external APIs (OAuth, AI, job-market providers)

## Quick Start

1. Create and activate a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Install dependencies.

```powershell
pip install -r requirements.txt
```

3. Configure environment variables.

```powershell
copy .env.example .env
```

4. Initialize and seed the database.

```powershell
python init_db.py
```

5. Start the app.

```powershell
python app.py
```

6. Open the app in browser.

```text
http://localhost:5000
```

## Run with Docker

Works the same on Windows, macOS and Linux. You need Docker with Docker Compose 2.24 or newer.

```bash
docker compose up --build
```

Then open `http://localhost:5000`. The database is created and seeded on startup, and the app reloads when you change the code.

- Default settings come from `.env.example`. To use your own API keys, copy it to `.env` and edit the values. Run `docker compose up` again to apply them.
- If port 5000 is already in use (on macOS, AirPlay Receiver often uses it), choose another one with `APP_PORT=5001` in a `.env` file.
- Rebuild with `docker compose up --build` after changing `requirements.txt`.
- Stop the app with `Ctrl+C`, then remove the container with `docker compose down`.

To build and run the image without Compose:

```bash
docker build -t nexthire-ai .
docker run --rm -p 127.0.0.1:5000:5000 --env-file .env.example nexthire-ai
```

## Environment Variables

Set these in `.env`.

### Core app

- `SECRET_KEY` (required for secure sessions)
- `FLASK_ENV` (optional, e.g. `development`)

### Google OAuth

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REDIRECT_URI`
- `GOOGLE_REDIRECT_URI_FALLBACK` (useful for local dev)

### AI providers

Primary:
- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL`

Optional failover:
- `OPENROUTER_API_KEY_BACKUP`
- `OPENROUTER_FALLBACK_MODEL`
- `OPENROUTER_BACKUP_MODEL`
- `GITHUB_MODELS_TOKEN`
- `GITHUB_MODELS_MODEL`
- `GITHUB_MODELS_URL`
- `GEMINI_API_KEY`
- `GEMINI_API_KEY_BACKUP`
- `GEMINI_FALLBACK_MODEL`

### Jobs and market APIs (optional)

- `ADZUNA_APP_ID`
- `ADZUNA_APP_KEY`
- `RAPIDAPI_KEY`
- `RAPIDAPI_KEY_BACKUP`
- `RAPIDAPI_HOST`
- `RAPIDAPI_ACTIVE_JOBS_URL`

### Interview voice transcription (optional)

- `DEEPGRAM_API_KEY`

### OTP emails (required only for real email delivery)

- `EMAIL_ADDRESS`
- `EMAIL_APP_PASSWORD`

## Registered Blueprints and Main Routes

Base route prefixes registered in the app:

- `/auth`
- `/cv`
- `/analysis`
- `/dashboard`
- `/interview-prep`
- `/roadmap`

Representative endpoints:

- Auth:
  - `GET/POST /auth/register`
  - `GET/POST /auth/login`
  - `GET /auth/google/login`
  - `GET /auth/google/callback`
  - `GET/POST /auth/forgot-password`
  - `GET/POST /auth/verify-otp`
  - `GET/POST /auth/reset-password`
- CV:
  - `GET/POST /cv/upload`
  - `GET /cv/list`
  - `GET /cv/active`
  - `GET /cv/details/<cv_id>`
  - `POST /cv/reparse/<cv_id>`
- Analysis:
  - `GET /analysis/job-roles`
  - `GET /analysis/companies`
  - `POST /analysis/analyze`
  - `POST /analysis/compare-roles`
  - `GET /analysis/skill-gap/<analysis_id>`
  - `GET /analysis/api/hiring-readiness`
  - `GET /analysis/api/live-market-data`
  - `GET /analysis/api/active-jobs`
- Dashboard:
  - `GET /dashboard/`
  - `POST /dashboard/analyze-role`
  - `GET /dashboard/analytics`
  - `GET /dashboard/cv-compliance`
- Interview prep:
  - `GET /interview-prep/`
  - `POST /interview-prep/generate`
  - `POST /interview-prep/live/start`
  - `POST /interview-prep/live/answer`
  - `POST /interview-prep/live/finish`
  - `POST /interview-prep/live/transcribe`
- Roadmaps:
  - `GET /roadmap/`
  - `GET /roadmap/<roadmap_id>`

## Database

Database file: `skillmatrix.db`

Schema is created in `data/database.py` and includes tables for:

- users
- cv_uploads
- parsed_cv_data
- skills_taxonomy
- job_roles
- job_role_skills
- companies
- company_skill_preferences
- cv_analysis_results

Initial seed data includes:

- Skills taxonomy across programming/web/backend/database/cloud/ML categories
- Job roles and baseline role descriptions
- Company records

`init_db.py` adds richer mappings:

- Role-to-skill requirement weights
- Company-to-role skill preference weights

## Running in Production

Use Gunicorn (already listed in requirements) on Linux/macOS deployments:

```powershell
gunicorn app:app --bind 0.0.0.0:5000
```

For Windows production hosting, run behind a platform-managed WSGI setup (for example IIS/Azure/App Service) or deploy via Linux container/VM for Gunicorn compatibility.

Important production notes:

- Replace default `SECRET_KEY` with a strong random key.
- Set secure cookie behavior for HTTPS deployments (`SESSION_COOKIE_SECURE=True`).
- Keep API keys in deployment secrets, not in source control.

## Troubleshooting

### 1) Google OAuth state/session issues

- Ensure one stable `SECRET_KEY` is configured.
- Keep callback URLs aligned with Google Cloud credentials.
- For local testing, verify `GOOGLE_REDIRECT_URI_FALLBACK=http://localhost:5000/auth/google/callback`.
- There is a helper script to validate session persistence:

```powershell
python test_session.py
```

### 2) CV upload or parsing fails

- Supported extensions are PDF and DOCX.
- Max upload size is 16 MB.
- If AI provider is unavailable, parser falls back to local extraction logic.

### 3) OTP email not sending

- Configure `EMAIL_ADDRESS` and `EMAIL_APP_PASSWORD`.
- For Gmail, use an App Password (not your regular account password).

### 4) AI endpoints failing

- Set at least one provider key (`OPENROUTER_API_KEY` recommended).
- Optionally configure fallback providers (GitHub Models / Gemini).

## Notes

- Some files in the repository are implementation logs and fix summaries. They are useful for project history but are not required to run the app.
- `routes/company_match_routes.py` exists in the repository but is not currently registered in `app.py`.

## License

No license file is currently defined in this repository. Add one if you plan to distribute or open source this project.
