"""Общее для тестов: свои интеграции из custom_components/ разрешены."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
