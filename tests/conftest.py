"""Pytest configuration and fixtures."""

import pytest
from unittest.mock import Mock, MagicMock
from yukon_geocode import YukonGeocoder


@pytest.fixture
def mock_db_connection():
    """Mock database connection for testing."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    return mock_conn, mock_cursor


@pytest.fixture
def geocoder_no_db(monkeypatch):
    """Create geocoder instance without real database connection."""
    mock_conn = MagicMock()
    
    def mock_get_db_connection():
        return mock_conn
    
    monkeypatch.setattr("yukon_geocode.geocoder.get_db_connection", mock_get_db_connection)
    return YukonGeocoder()
