"""Offline unit tests for utils/text_utils.py."""

from utils.text_utils import (
    calculate_text_readability_score,
    clean_skill_name,
    extract_email_addresses,
    extract_phone_numbers,
    extract_sections_from_cv,
    extract_urls,
    extract_years_experience,
    lemmatize_text,
    normalize_text,
    remove_stopwords,
)


def test_normalize_text():
    assert normalize_text("") == ""
    assert normalize_text(None) == ""
    assert normalize_text("  Hello   WORLD  Python (v3.11)  ") == "hello world python (v3.11)"
    # Special characters outside [\w\s\-.,()] are replaced with spaces
    normalized = normalize_text("C++/Python & SQL!")
    assert "c" in normalized and "python" in normalized and "sql" in normalized
    assert "!" not in normalized and "&" not in normalized


def test_extract_years_experience_explicit_and_date_ranges():
    assert extract_years_experience("") == 0
    assert extract_years_experience("Fresh graduate seeking entry-level role") == 0
    assert extract_years_experience("Over 5 years of experience in backend systems") == 5
    assert extract_years_experience("7+ years experience building ML pipelines") == 7
    assert extract_years_experience("Experience: 4 years") == 4
    assert extract_years_experience("Software Engineer 2019 - 2024") == 5
    assert extract_years_experience("Developer Jan 2021 - Present") == 3
    # Picks maximum across multiple signals
    assert extract_years_experience("3 years experience; worked 2016 - 2024") == 8


def test_extract_contact_and_url_helpers():
    text = (
        "Contact jane.doe@example.com or backup_user+cv@sub.domain.org. "
        "Phones: 415-555-0199, 212.555.0144, 6505550100. "
        "Links: https://github.com/janedoe and http://portfolio.example.com/cv"
    )
    emails = extract_email_addresses(text)
    assert emails == ["jane.doe@example.com", "backup_user+cv@sub.domain.org"]

    phones = extract_phone_numbers(text)
    assert "415-555-0199" in phones
    assert "212.555.0144" in phones
    assert "6505550100" in phones

    urls = extract_urls(text)
    assert urls == ["https://github.com/janedoe", "http://portfolio.example.com/cv"]


def test_clean_skill_name():
    assert clean_skill_name("") == ""
    assert clean_skill_name("  Python   3.11  ") == "Python"
    assert clean_skill_name("React.js") == "React"
    assert clean_skill_name("Django framework") == "Django"
    assert clean_skill_name("NumPy library") == "NumPy"
    assert clean_skill_name("Go language") == "Go"


def test_extract_sections_from_cv():
    assert extract_sections_from_cv("") == {}
    cv = (
        "Work Experience\n"
        "Senior Engineer at Acme Corp building distributed APIs for four years in production.\n\n"
        "Education\n"
        "Bachelor of Science in Computer Science from State University with honors.\n\n"
        "Technical Skills\n"
        "Python, Flask, PostgreSQL, Docker, Kubernetes, AWS, Terraform, Git.\n\n"
        "Key Projects\n"
        "Realtime Analytics Platform processing 100k events per second.\n\n"
        "Certifications\n"
        "AWS Solutions Architect Associate (2024)\n"
    )
    sections = extract_sections_from_cv(cv)
    assert set(sections.keys()) == {"experience", "education", "skills", "projects", "certifications"}
    assert "Acme Corp" in sections["experience"]
    assert "Computer Science" in sections["education"]
    assert "PostgreSQL" in sections["skills"]


def test_readability_and_nltk_fallbacks():
    assert calculate_text_readability_score("") == 0
    assert calculate_text_readability_score("Short sentence. Another short one.") == 85
    long_sentence = " ".join(["word"] * 25)
    assert calculate_text_readability_score(long_sentence) == 50

    # Must work cleanly offline whether NLTK corpora are installed or missing
    filtered = remove_stopwords("Python and Flask are great tools")
    assert "Python" in filtered
    assert "Flask" in filtered

    lemmatized = lemmatize_text("Running Tests Quickly")
    assert isinstance(lemmatized, str)
    assert len(lemmatized) > 0
