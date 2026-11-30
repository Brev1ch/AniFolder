"""Ошибочные адреса интеграционного стенда отклоняются до обращения к БД."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[3] / 'tests/integration/recommendations_flow.py'


@pytest.mark.parametrize('arguments', [
    ['--backend-url', 'http://127.0.0.1:8000'],
    ['--ml-url', 'http://example.com:8001'],
    ['--ml-url', 'http://user:secret@127.0.0.1:8001'],
    ['--ml-url', 'http://127.0.0.1:8001/internal'],
    ['--ml-url', 'http://127.0.0.1:99999'],
    ['--backend-url', 'http://example.com:8000', '--ml-url', 'http://127.0.0.1:8001'],
])
def test_invalid_target_fails_before_database_access(arguments):
    env = {key: value for key, value in os.environ.items() if key != 'TEST_DATABASE_URL'}
    result = subprocess.run(
        [sys.executable, str(SCRIPT), '--backend-python', sys.executable, *arguments],
        env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 2
    assert 'error:' in result.stderr
    assert 'Traceback' not in result.stderr


def test_non_test_database_rejected_even_with_python_optimization():
    result = subprocess.run(
        [sys.executable, '-O', str(SCRIPT), '--backend-python', sys.executable],
        env={**os.environ, 'TEST_DATABASE_URL': 'postgresql://127.0.0.1:1/anifolder'},
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0
    assert 'Use a dedicated test DB ending in _ml_integration' in result.stderr
