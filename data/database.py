"""
Database initialization and schema management
SQLite database with proper normalization and indexing
"""

import sqlite3
import os

DATABASE_PATH = 'skillmatrix.db'

def get_db_connection():
    """Get database connection with proper configuration"""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row  # Enable dict-like access
    conn.execute('PRAGMA foreign_keys = ON')  # Enable foreign key constraints
    return conn

def _migrate_users_table(cursor):
    """Idempotently align legacy users table columns with auth routes."""
    cursor.execute('PRAGMA table_info(users)')
    columns = {row[1] for row in cursor.fetchall()}

    if 'auth_provider' not in columns:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN auth_provider VARCHAR(20) DEFAULT 'local'"
        )
        if 'provider' in columns:
            cursor.execute(
                "UPDATE users SET auth_provider = COALESCE(NULLIF(provider, ''), 'local')"
            )

    if 'google_id' not in columns:
        cursor.execute('ALTER TABLE users ADD COLUMN google_id VARCHAR(255)')

    if 'profile_pic' not in columns:
        cursor.execute('ALTER TABLE users ADD COLUMN profile_pic VARCHAR(500)')
        if 'profile_picture' in columns:
            cursor.execute(
                'UPDATE users SET profile_pic = profile_picture '
                'WHERE profile_picture IS NOT NULL'
            )

def init_db():
    """Initialize database with all required tables and seed data"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username VARCHAR(50) UNIQUE NOT NULL,
            email VARCHAR(100) UNIQUE NOT NULL,
            password_hash VARCHAR(255),
            auth_provider VARCHAR(20) DEFAULT 'local',
            google_id VARCHAR(255),
            profile_pic VARCHAR(500),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    _migrate_users_table(cursor)

    # Password reset OTP table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS password_reset_otp (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email VARCHAR(100) NOT NULL,
            otp_hash VARCHAR(255) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL,
            attempt_count INTEGER DEFAULT 0,
            is_used BOOLEAN DEFAULT 0,
            resend_count INTEGER DEFAULT 0,
            last_resend_at TIMESTAMP
        )
    ''')
    
    # CV uploads table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cv_uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            filename VARCHAR(255) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            file_path VARCHAR(500) NOT NULL,
            upload_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT 1,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
    ''')
    
    # Parsed CV data table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS parsed_cv_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cv_upload_id INTEGER NOT NULL,
            raw_text TEXT NOT NULL,
            extracted_skills TEXT NOT NULL,  -- JSON array
            experience_years INTEGER DEFAULT 0,
            education_level VARCHAR(50),
            certifications TEXT,  -- JSON array
            projects TEXT,  -- JSON array
            tools_technologies TEXT,  -- JSON array
            parsed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (cv_upload_id) REFERENCES cv_uploads (id) ON DELETE CASCADE
        )
    ''')
    
    # Skills taxonomy table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS skills_taxonomy (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill_name VARCHAR(100) NOT NULL,
            category VARCHAR(50) NOT NULL,
            subcategory VARCHAR(50),
            synonyms TEXT,  -- JSON array of alternative names
            weight DECIMAL(3,2) DEFAULT 1.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Job roles table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS job_roles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role_name VARCHAR(100) NOT NULL,
            role_category VARCHAR(50) NOT NULL,
            experience_level VARCHAR(20) NOT NULL,  -- Junior, Mid, Senior
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Job role required skills table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS job_role_skills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_role_id INTEGER NOT NULL,
            skill_id INTEGER NOT NULL,
            importance_weight DECIMAL(3,2) NOT NULL,  -- 0.1 to 1.0
            proficiency_required VARCHAR(20) DEFAULT 'Intermediate',
            is_mandatory BOOLEAN DEFAULT 0,
            FOREIGN KEY (job_role_id) REFERENCES job_roles (id) ON DELETE CASCADE,
            FOREIGN KEY (skill_id) REFERENCES skills_taxonomy (id) ON DELETE CASCADE,
            UNIQUE(job_role_id, skill_id)
        )
    ''')
    
    # Companies table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name VARCHAR(100) NOT NULL,
            industry VARCHAR(50) NOT NULL,
            company_size VARCHAR(20),
            tech_stack_focus TEXT,  -- JSON array
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Company skill preferences table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS company_skill_preferences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL,
            job_role_id INTEGER NOT NULL,
            skill_id INTEGER NOT NULL,
            preference_weight DECIMAL(3,2) NOT NULL,
            priority_level VARCHAR(20) DEFAULT 'Medium',
            FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE,
            FOREIGN KEY (job_role_id) REFERENCES job_roles (id) ON DELETE CASCADE,
            FOREIGN KEY (skill_id) REFERENCES skills_taxonomy (id) ON DELETE CASCADE,
            UNIQUE(company_id, job_role_id, skill_id)
        )
    ''')
    
    # CV analysis results table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cv_analysis_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cv_upload_id INTEGER NOT NULL,
            job_role_id INTEGER NOT NULL,
            company_id INTEGER,
            overall_match_percentage DECIMAL(5,2) NOT NULL,
            skill_match_percentage DECIMAL(5,2) NOT NULL,
            experience_match_percentage DECIMAL(5,2) NOT NULL,
            ats_compatibility_score DECIMAL(5,2) NOT NULL,
            matched_skills TEXT,  -- JSON array
            missing_skills TEXT,  -- JSON array
            partial_skills TEXT,  -- JSON array
            analysis_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (cv_upload_id) REFERENCES cv_uploads (id) ON DELETE CASCADE,
            FOREIGN KEY (job_role_id) REFERENCES job_roles (id) ON DELETE CASCADE,
            FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE SET NULL
        )
    ''')

    # Live interview sessions table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS interview_sessions (
            session_id VARCHAR(32) PRIMARY KEY NOT NULL,
            user_id INTEGER NOT NULL,
            state TEXT NOT NULL,  -- JSON object
            version INTEGER NOT NULL DEFAULT 1,  -- goes up with every answer and at the end
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
    ''')

    
    # Create indexes for better performance
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_password_reset_otp_email ON password_reset_otp(email)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_cv_uploads_user_id ON cv_uploads(user_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_parsed_cv_data_cv_upload_id ON parsed_cv_data(cv_upload_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_skills_taxonomy_name ON skills_taxonomy(skill_name)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_job_role_skills_role_id ON job_role_skills(job_role_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_cv_analysis_results_cv_id ON cv_analysis_results(cv_upload_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_interview_sessions_user_id ON interview_sessions(user_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_interview_sessions_updated_at ON interview_sessions(updated_at)')
    
    conn.commit()
    
    # Seed initial data
    seed_initial_data(cursor)
    conn.commit()
    conn.close()

def seed_initial_data(cursor):
    """Seed database with initial skills taxonomy and job roles"""
    
    # Check if data already exists
    cursor.execute('SELECT COUNT(*) FROM skills_taxonomy')
    if cursor.fetchone()[0] > 0:
        return  # Data already seeded
    
    # Programming Languages
    programming_skills = [
        ('Python', 'Programming', 'Backend', '["python3", "py"]', 1.0),
        ('JavaScript', 'Programming', 'Frontend', '["js", "javascript", "node.js", "nodejs"]', 1.0),
        ('Java', 'Programming', 'Backend', '["java8", "java11", "java17"]', 1.0),
        ('C++', 'Programming', 'Systems', '["cpp", "c plus plus"]', 0.9),
        ('C#', 'Programming', 'Backend', '["csharp", "c sharp", ".net"]', 0.9),
        ('TypeScript', 'Programming', 'Frontend', '["ts", "typescript"]', 0.9),
        ('Go', 'Programming', 'Backend', '["golang", "go lang"]', 0.8),
        ('Rust', 'Programming', 'Systems', '["rust lang"]', 0.8),
        ('PHP', 'Programming', 'Backend', '["php7", "php8"]', 0.8),
        ('Ruby', 'Programming', 'Backend', '["ruby on rails", "rails"]', 0.7),
    ]
    
    # Web Technologies
    web_skills = [
        ('React', 'Frontend', 'Framework', '["reactjs", "react.js"]', 1.0),
        ('Angular', 'Frontend', 'Framework', '["angularjs", "angular2+"]', 0.9),
        ('Vue.js', 'Frontend', 'Framework', '["vuejs", "vue"]', 0.9),
        ('HTML5', 'Frontend', 'Markup', '["html", "html5"]', 1.0),
        ('CSS3', 'Frontend', 'Styling', '["css", "css3"]', 1.0),
        ('Bootstrap', 'Frontend', 'Framework', '["bootstrap4", "bootstrap5"]', 0.8),
        ('Tailwind CSS', 'Frontend', 'Framework', '["tailwind", "tailwindcss"]', 0.8),
        ('SASS', 'Frontend', 'Preprocessing', '["scss", "sass"]', 0.7),
        ('jQuery', 'Frontend', 'Library', '["jquery"]', 0.6),
        ('Node.js', 'Backend', 'Runtime', '["nodejs", "node"]', 1.0),
    ]
    
    # Backend Technologies
    backend_skills = [
        ('Flask', 'Backend', 'Framework', '["flask python"]', 0.9),
        ('Django', 'Backend', 'Framework', '["django python"]', 0.9),
        ('Express.js', 'Backend', 'Framework', '["express", "expressjs"]', 0.9),
        ('Spring Boot', 'Backend', 'Framework', '["spring", "spring framework"]', 0.9),
        ('ASP.NET', 'Backend', 'Framework', '["asp.net core", "dotnet"]', 0.9),
        ('FastAPI', 'Backend', 'Framework', '["fast api"]', 0.8),
        ('Laravel', 'Backend', 'Framework', '["laravel php"]', 0.8),
        ('Ruby on Rails', 'Backend', 'Framework', '["rails", "ror"]', 0.8),
    ]
    
    # Database Technologies
    database_skills = [
        ('MySQL', 'Database', 'Relational', '["mysql server"]', 1.0),
        ('PostgreSQL', 'Database', 'Relational', '["postgres", "postgresql"]', 1.0),
        ('MongoDB', 'Database', 'NoSQL', '["mongo db"]', 0.9),
        ('SQLite', 'Database', 'Relational', '["sqlite3"]', 0.8),
        ('Redis', 'Database', 'Cache', '["redis cache"]', 0.8),
        ('Oracle', 'Database', 'Relational', '["oracle db"]', 0.9),
        ('SQL Server', 'Database', 'Relational', '["mssql", "microsoft sql"]', 0.9),
        ('Elasticsearch', 'Database', 'Search', '["elastic search"]', 0.8),
    ]
    
    # Cloud & DevOps
    cloud_skills = [
        ('AWS', 'Cloud', 'Platform', '["amazon web services", "aws cloud"]', 1.0),
        ('Azure', 'Cloud', 'Platform', '["microsoft azure", "azure cloud"]', 1.0),
        ('Google Cloud', 'Cloud', 'Platform', '["gcp", "google cloud platform"]', 0.9),
        ('Docker', 'DevOps', 'Containerization', '["docker containers"]', 1.0),
        ('Kubernetes', 'DevOps', 'Orchestration', '["k8s", "kubernetes cluster"]', 0.9),
        ('Jenkins', 'DevOps', 'CI/CD', '["jenkins pipeline"]', 0.8),
        ('Git', 'DevOps', 'Version Control', '["github", "gitlab", "bitbucket"]', 1.0),
        ('Terraform', 'DevOps', 'Infrastructure', '["terraform iac"]', 0.8),
    ]
    
    # Data Science & ML
    data_skills = [
        ('Machine Learning', 'Data Science', 'ML', '["ml", "machine learning"]', 1.0),
        ('Deep Learning', 'Data Science', 'ML', '["dl", "neural networks"]', 0.9),
        ('TensorFlow', 'Data Science', 'Framework', '["tensorflow"]', 0.9),
        ('PyTorch', 'Data Science', 'Framework', '["pytorch"]', 0.9),
        ('Pandas', 'Data Science', 'Library', '["pandas python"]', 0.9),
        ('NumPy', 'Data Science', 'Library', '["numpy python"]', 0.9),
        ('Scikit-learn', 'Data Science', 'Library', '["sklearn", "scikit learn"]', 0.8),
        ('Power BI', 'Data Science', 'Visualization', '["powerbi", "power bi"]', 0.8),
        ('Tableau', 'Data Science', 'Visualization', '["tableau desktop"]', 0.8),
    ]
    
    # Combine all skills
    all_skills = programming_skills + web_skills + backend_skills + database_skills + cloud_skills + data_skills
    
    # Insert skills
    for skill_name, category, subcategory, synonyms, weight in all_skills:
        cursor.execute('''
            INSERT INTO skills_taxonomy (skill_name, category, subcategory, synonyms, weight)
            VALUES (?, ?, ?, ?, ?)
        ''', (skill_name, category, subcategory, synonyms, weight))
    
    # Insert job roles
    job_roles = [
        ('Full Stack Developer', 'Software Development', 'Mid', 'Develops both frontend and backend applications'),
        ('Frontend Developer', 'Software Development', 'Junior', 'Specializes in user interface development'),
        ('Backend Developer', 'Software Development', 'Mid', 'Focuses on server-side application logic'),
        ('Data Scientist', 'Data Science', 'Mid', 'Analyzes data to extract business insights'),
        ('Machine Learning Engineer', 'Data Science', 'Senior', 'Builds and deploys ML models'),
        ('DevOps Engineer', 'Infrastructure', 'Mid', 'Manages deployment and infrastructure'),
        ('Cloud Architect', 'Infrastructure', 'Senior', 'Designs cloud-based solutions'),
        ('Software Engineer', 'Software Development', 'Mid', 'General software development role'),
    ]
    
    for role_name, category, level, description in job_roles:
        cursor.execute('''
            INSERT INTO job_roles (role_name, role_category, experience_level, description)
            VALUES (?, ?, ?, ?)
        ''', (role_name, category, level, description))
    
    # Insert companies
    companies = [
        ('Google', 'Technology', 'Large', '["Python", "Go", "JavaScript", "Machine Learning"]'),
        ('Microsoft', 'Technology', 'Large', '["C#", "Azure", "TypeScript", ".NET"]'),
        ('Amazon', 'Technology', 'Large', '["AWS", "Java", "Python", "Scala"]'),
        ('Meta', 'Technology', 'Large', '["React", "Python", "PHP", "JavaScript"]'),
        ('Netflix', 'Technology', 'Large', '["Java", "Python", "React", "AWS"]'),
        ('Spotify', 'Technology', 'Large', '["Java", "Python", "React", "Google Cloud"]'),
        ('Uber', 'Technology', 'Large', '["Go", "Python", "React", "Kubernetes"]'),
        ('Airbnb', 'Technology', 'Large', '["Ruby", "JavaScript", "React", "AWS"]'),
        ('Salesforce', 'Technology', 'Large', '["Java", "JavaScript", "Apex", "Lightning"]'),
        ('Adobe', 'Technology', 'Large', '["JavaScript", "Java", "C++", "Creative Cloud"]'),
        ('Oracle', 'Technology', 'Large', '["Java", "SQL", "PL/SQL", "Cloud"]'),
        ('IBM', 'Technology', 'Large', '["Java", "Python", "Watson", "Cloud"]'),
        ('Accenture', 'Consulting', 'Large', '["Java", "JavaScript", "Cloud", "ML"]'),
    ]
    
    for company_name, industry, size, tech_stack in companies:
        cursor.execute('''
            INSERT INTO companies (company_name, industry, company_size, tech_stack_focus)
            VALUES (?, ?, ?, ?)
        ''', (company_name, industry, size, tech_stack))

if __name__ == '__main__':
    init_db()
    print("Database initialized successfully!")