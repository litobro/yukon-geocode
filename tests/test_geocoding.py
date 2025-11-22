"""Tests for geocoding functionality with mocked database."""

import pytest
from unittest.mock import MagicMock, patch


class TestGeocodingMethods:
    """Test geocoding methods with mocked database responses."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_geocode_exact_match(self, geocoder):
        """Test exact match geocoding."""
        mock_cursor = geocoder.conn.cursor.return_value
        mock_cursor.fetchone.return_value = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
            "latitude": 60.7212,
            "longitude": -135.0568,
            "match_type": "exact",
            "confidence": 1.0,
        }
        
        parsed = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
        }
        result = geocoder.geocode_exact(parsed)
        
        assert result is not None
        assert result["latitude"] == 60.7212
        assert result["longitude"] == -135.0568
        assert result["match_type"] == "exact"
        assert result["confidence"] == 1.0

    def test_geocode_exact_match_with_unit(self, geocoder):
        """Test exact match with unit number."""
        mock_cursor = geocoder.conn.cursor.return_value
        mock_cursor.fetchone.return_value = {
            "civic_number": "100",
            "street_name": "Example",
            "street_type": "St",
            "community": "Whitehorse",
            "unit": "5",
            "latitude": 60.7212,
            "longitude": -135.0568,
            "match_type": "exact",
            "confidence": 1.0,
        }
        
        parsed = {
            "civic_number": "100",
            "street_name": "Example",
            "street_type": "St",
            "community": "Whitehorse",
            "unit": "5",
        }
        result = geocoder.geocode_exact(parsed)
        
        assert result is not None
        assert result["unit"] == "5"
        assert result["confidence"] == 1.0

    def test_geocode_no_match(self, geocoder):
        """Test geocoding with no match."""
        mock_cursor = geocoder.conn.cursor.return_value
        mock_cursor.fetchone.return_value = None
        
        parsed = {
            "civic_number": "999",
            "street_name": "Nonexistent",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
        }
        result = geocoder.geocode_exact(parsed)
        
        assert result is None

    def test_geocode_batch(self, geocoder):
        """Test batch geocoding."""
        addresses = [
            "100 First St, Whitehorse",
            "200 Second Ave, Whitehorse",
        ]
        
        with patch.object(geocoder, "geocode") as mock_geocode:
            mock_geocode.side_effect = [
                {
                    "input_address": addresses[0],
                    "latitude": 60.7212,
                    "longitude": -135.0568,
                    "match_type": "exact",
                    "confidence": 1.0,
                },
                {
                    "input_address": addresses[1],
                    "latitude": 60.7213,
                    "longitude": -135.0569,
                    "match_type": "interpolated",
                    "confidence": 0.8,
                },
            ]
            
            results = geocoder.geocode_batch(addresses, use_cache=False)
            
            assert len(results) == 2
            assert results[0]["match_type"] == "exact"
            assert results[1]["match_type"] == "interpolated"


class TestGeocodingFlow:
    """Test the overall geocoding flow and fallback logic."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_geocode_returns_exact_when_available(self, geocoder):
        """Test that exact match is preferred over other methods."""
        with patch.object(geocoder, "geocode_exact") as mock_exact:
            mock_exact.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "exact",
                "confidence": 1.0,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            assert result["match_type"] == "exact"
            assert result["confidence"] == 1.0
            mock_exact.assert_called_once()

    def test_geocode_falls_back_to_interpolation(self, geocoder):
        """Test fallback to interpolation when exact match fails."""
        with patch.object(geocoder, "geocode_exact") as mock_exact, patch.object(
            geocoder, "geocode_interpolated"
        ) as mock_interp:
            mock_exact.return_value = None
            mock_interp.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "interpolated",
                "confidence": 0.8,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            assert result["match_type"] == "interpolated"
            assert result["confidence"] == 0.8

    def test_geocode_falls_back_to_nearest(self, geocoder):
        """Test fallback to nearest when interpolation fails."""
        with patch.object(geocoder, "geocode_exact") as mock_exact, patch.object(
            geocoder, "geocode_interpolated"
        ) as mock_interp, patch.object(geocoder, "geocode_nearest") as mock_nearest:
            mock_exact.return_value = None
            mock_interp.return_value = None
            mock_nearest.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "nearest",
                "confidence": 0.5,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            assert result["match_type"] == "nearest"
            assert result["confidence"] == 0.5

    def test_geocode_returns_not_found(self, geocoder):
        """Test that not_found is returned when all methods fail."""
        with patch.object(geocoder, "geocode_exact") as mock_exact, patch.object(
            geocoder, "geocode_interpolated"
        ) as mock_interp, patch.object(geocoder, "geocode_nearest") as mock_nearest:
            mock_exact.return_value = None
            mock_interp.return_value = None
            mock_nearest.return_value = None
            
            result = geocoder.geocode("999 Nonexistent Street, Nowhere", use_cache=False)
            
            assert result["match_type"] == "not_found"
            assert result["latitude"] is None
            assert result["longitude"] is None

    def test_geocode_handles_no_street_address(self, geocoder):
        """Test handling of PO Box and other non-street addresses."""
        result = geocoder.geocode("PO BOX 123, Whitehorse", use_cache=False)
        
        # PO Box addresses return not_found since there's no geocodable street address
        assert result["match_type"] == "not_found"
        assert result["latitude"] is None


class TestConfidenceScores:
    """Test confidence score calculations."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_exact_match_confidence(self, geocoder):
        """Test exact match returns confidence of 1.0."""
        mock_cursor = geocoder.conn.cursor.return_value
        mock_cursor.fetchone.return_value = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
            "latitude": 60.7212,
            "longitude": -135.0568,
            "match_type": "exact",
            "confidence": 1.0,
        }
        
        parsed = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
        }
        result = geocoder.geocode_exact(parsed)
        
        assert result["confidence"] == 1.0

    def test_exact_match_without_unit_confidence(self, geocoder):
        """Test exact match without unit returns confidence of 0.9."""
        mock_cursor = geocoder.conn.cursor.return_value
        # First call returns None (no match with unit)
        # Second call returns match (without unit requirement)
        mock_cursor.fetchone.side_effect = [
            None,
            {
                "civic_number": "200",
                "street_name": "Test",
                "street_type": "Ave",
                "community": "Whitehorse",
                "unit": None,
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "exact",
                "confidence": 0.9,
            },
        ]
        
        parsed = {
            "civic_number": "200",
            "street_name": "Test",
            "street_type": "Ave",
            "community": "Whitehorse",
            "unit": "10",
        }
        result = geocoder.geocode_exact(parsed)
        
        assert result["confidence"] == 0.9
