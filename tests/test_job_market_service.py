"""Offline unit tests for JobMarketService caching, local RNG, and Adzuna fallback."""

import random
import time
from unittest.mock import MagicMock, patch

import pytest
import requests

from services.job_market_service import JobMarketService


@pytest.fixture(autouse=True)
def clean_cache_and_env(monkeypatch):
    JobMarketService.clear_cache()
    for var in (
        'ADZUNA_APP_ID',
        'ADZUNA_APP_KEY',
        'RAPIDAPI_KEY',
        'RAPIDAPI_KEY_BACKUP',
    ):
        monkeypatch.delenv(var, raising=False)
    yield
    JobMarketService.clear_cache()


def _make_response(payload, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        err = requests.exceptions.HTTPError(f"{status_code} Error", response=resp)
        resp.raise_for_status.side_effect = err
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_cache_shared_across_instances_for_live_market_data(monkeypatch):
    monkeypatch.setenv('ADZUNA_APP_ID', 'test-id')
    monkeypatch.setenv('ADZUNA_APP_KEY', 'test-key')

    adzuna_payload = {
        'count': 250,
        'results': [
            {
                'salary_min': 100000,
                'salary_max': 150000,
                'company': {'display_name': 'Acme Corp'},
                'location': {'area': ['India', 'Karnataka', 'Bangalore'], 'display_name': 'Bangalore'},
            }
        ],
    }

    with patch('services.job_market_service.requests.get', return_value=_make_response(adzuna_payload)) as mock_get:
        first = JobMarketService().get_live_market_data('Software Engineer', country='in')
        second = JobMarketService().get_live_market_data('Software Engineer', country='in')

    assert mock_get.call_count == 1
    assert first['source'] == 'adzuna_live'
    assert second == first


def test_cache_expires_after_ttl(monkeypatch):
    monkeypatch.setenv('ADZUNA_APP_ID', 'test-id')
    monkeypatch.setenv('ADZUNA_APP_KEY', 'test-key')

    payload = {'count': 42, 'results': []}
    svc1 = JobMarketService()
    svc2 = JobMarketService()
    svc2._cache_ttl = 10

    with patch('services.job_market_service.requests.get', return_value=_make_response(payload)) as mock_get:
        svc1.get_live_market_data('Data Scientist', country='us')
        with JobMarketService._cache_lock:
            JobMarketService._cache['market_Data Scientist_us']['timestamp'] = time.time() - 3601
        svc2.get_live_market_data('Data Scientist', country='us')

    assert mock_get.call_count == 2


def test_generate_smart_market_data_does_not_mutate_global_random_state():
    random.seed(123456)
    expected_next = random.random()

    random.seed(123456)
    state_before = random.getstate()
    data = JobMarketService()._generate_smart_market_data('Software Engineer', 'in')
    assert random.getstate() == state_before
    assert random.random() == expected_next
    assert data['source'] == 'market_intelligence'
    assert data['job_count'] > 0


def test_get_active_jobs_falls_back_to_adzuna_when_rapidapi_key_missing(monkeypatch):
    monkeypatch.setenv('ADZUNA_APP_ID', 'adz-id')
    monkeypatch.setenv('ADZUNA_APP_KEY', 'adz-key')

    adzuna_payload = {
        'count': 1,
        'results': [
            {
                'title': 'Python Engineer',
                'company': {'display_name': 'Beta Labs'},
                'location': {'display_name': 'New York, US'},
                'created': '2026-12-30T10:00:00Z',
                'redirect_url': 'https://example.com/jobs/1',
                'description': 'Build reliable backend APIs in Python.',
            }
        ],
    }

    with patch('services.job_market_service.requests.get', return_value=_make_response(adzuna_payload)) as mock_get:
        result1 = JobMarketService().get_active_jobs('Python Engineer', location='United States')
        result2 = JobMarketService().get_active_jobs('Python Engineer', location='United States')

    assert mock_get.call_count == 1
    assert result1['source'] == 'adzuna_active_jobs_fallback'
    assert result1['total_results'] == 1
    assert result1['jobs'][0]['title'] == 'Python Engineer'
    assert result2 == result1


@pytest.mark.parametrize('status_code', [429, 500, 503])
def test_get_active_jobs_falls_back_to_adzuna_on_rapidapi_429_and_5xx(monkeypatch, status_code):
    monkeypatch.setenv('RAPIDAPI_KEY', 'rapid-key')
    monkeypatch.setenv('ADZUNA_APP_ID', 'adz-id')
    monkeypatch.setenv('ADZUNA_APP_KEY', 'adz-key')

    rapid_fail = _make_response({'message': 'Too Many Requests'}, status_code=status_code)
    adzuna_ok = _make_response({
        'count': 1,
        'results': [
            {
                'title': 'Backend Developer',
                'company': {'display_name': 'Gamma Inc'},
                'location': {'display_name': 'London, UK'},
                'created': '2026-12-31T12:00:00Z',
                'redirect_url': 'https://example.com/jobs/2',
                'description': 'Work on distributed systems.',
            }
        ],
    })

    with patch('services.job_market_service.requests.get', side_effect=[rapid_fail, adzuna_ok]) as mock_get:
        result = JobMarketService().get_active_jobs('Backend Developer', location='United Kingdom')

    assert mock_get.call_count == 2
    assert result['source'] == 'adzuna_active_jobs_fallback'
    assert result['jobs'][0]['company'] == 'Gamma Inc'
    assert 'adzuna.com/v1/api/jobs/gb/' in mock_get.call_args_list[1].args[0]
