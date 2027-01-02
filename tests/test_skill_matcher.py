"""Offline unit tests for SkillMatcher."""

import json

import pytest

import data.database as database
from utils.skill_matcher import SkillMatcher


@pytest.fixture
def matcher(tmp_path, monkeypatch):
    db_file = tmp_path / "test_skills.db"
    monkeypatch.setattr(database, "DATABASE_PATH", str(db_file))
    database.init_db()

    conn = database.get_db_connection()
    conn.execute("DELETE FROM skills_taxonomy")
    rows = [
        (1, "Python", "Programming", "Backend", json.dumps(["py", "python3"]), 0.95),
        (2, "Django", "Programming", "Backend", json.dumps(["django framework"]), 0.8),
        (3, "JavaScript", "Programming", "Frontend", json.dumps(["js", "ecmascript"]), 0.9),
        (4, "Machine Learning", "AI", "Modeling", json.dumps(["ml"]), 0.95),
        (5, "Docker", "DevOps", "Containers", json.dumps(["docker engine"]), 0.92),
    ]
    conn.executemany(
        """
        INSERT INTO skills_taxonomy (id, skill_name, category, subcategory, synonyms, weight)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    conn.close()

    return SkillMatcher()


def test_find_skill_matches_empty_text(matcher):
    assert matcher.find_skill_matches("") == []
    assert matcher.find_skill_matches(None) == []


def test_find_skill_matches_exact_synonym_and_deduplication(matcher):
    text = "Experienced in Python (python3) and JS for web services."
    matches = matcher.find_skill_matches(text, confidence_threshold=0.85)
    by_name = {m["skill_name"]: m for m in matches}

    # Exact match beats synonym for Python during deduplication
    assert by_name["Python"]["match_type"] == "exact"
    assert by_name["Python"]["confidence"] == 1.0

    # Synonym match for JavaScript via "js"
    assert by_name["JavaScript"]["match_type"] == "synonym"
    assert by_name["JavaScript"]["confidence"] == 0.9


def test_find_skill_matches_fuzzy_single_and_multi_word(matcher):
    text = "Built services using Dockr and Machne Learnng pipelines."
    matches = matcher.find_skill_matches(text, confidence_threshold=0.75)
    by_name = {m["skill_name"]: m for m in matches}

    assert "Docker" in by_name
    assert by_name["Docker"]["match_type"] == "fuzzy"
    assert 0.6 <= by_name["Docker"]["confidence"] < 0.9

    assert "Machine Learning" in by_name
    assert by_name["Machine Learning"]["match_type"] == "fuzzy"


def test_lookup_category_similarity_and_related_skills(matcher):
    assert matcher.get_skill_by_name("python")["name"] == "Python"
    assert matcher.get_skill_by_name("ecmascript")["name"] == "JavaScript"
    assert matcher.get_skill_by_name("nonexistent") is None

    prog_names = {s["name"] for s in matcher.get_skills_by_category("programming")}
    assert prog_names == {"Python", "Django", "JavaScript"}

    assert matcher.calculate_skill_similarity("Python", "python3") == 1.0
    assert matcher.calculate_skill_similarity("Python", "Django") == 0.7
    assert matcher.calculate_skill_similarity("Python", "JavaScript") == 0.5
    assert matcher.calculate_skill_similarity("Python", "Docker") == 0.2
    assert matcher.calculate_skill_similarity("Python", "Unknown") == 0.0

    related = matcher.suggest_related_skills("Python", limit=3)
    assert related[0]["skill_name"] == "Django"
    assert related[0]["similarity"] == 0.9
    assert all(r["skill_name"] != "Python" for r in related)
    assert matcher.suggest_related_skills("Unknown") == []


def test_get_skill_context_score(matcher):
    assert matcher.get_skill_context_score("Python", "") == 0.0
    assert matcher.get_skill_context_score("", "Python developer") == 0.0

    weak = matcher.get_skill_context_score("Python", "Skills: Python")
    strong = matcher.get_skill_context_score(
        "Python",
        "Proficient in Python. Developed and implemented a Python project and worked on a Python system.",
    )
    assert weak == 0.0
    assert 0.5 <= strong <= 1.0
