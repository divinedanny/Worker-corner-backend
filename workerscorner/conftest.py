"""
Pytest configuration for WorkersCorner.
"""

import pytest
from django.test.utils import setup_test_environment


@pytest.fixture(autouse=True)
def django_test_environment():
    """Set up Django test environment."""
    setup_test_environment()
