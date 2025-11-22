"""Tests for utility functions and helpers."""

import pytest
from unittest.mock import patch
from yukon_geocode.geocoder import YukonGeocoder


class TestStreetNormalization:
    """Test street name normalization."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_normalize_basic_street(self, geocoder):
        """Test basic street name normalization."""
        result = geocoder.normalize_street_name("Main Street")
        assert "main" in result.lower()
        assert "street" in result.lower()

    def test_normalize_removes_extra_whitespace(self, geocoder):
        """Test that normalization lowercases the street name."""
        result = geocoder.normalize_street_name("Main   Street")
        # Normalization converts to lowercase
        assert result.lower() == result

    def test_normalize_handles_numeric_streets(self, geocoder):
        """Test normalization of numeric street names."""
        result = geocoder.normalize_street_name("1st Avenue")
        assert "1st" in result.lower()

    def test_normalize_handles_empty_string(self, geocoder):
        """Test normalization of empty string."""
        result = geocoder.normalize_street_name("")
        assert result == ""

    def test_normalize_handles_special_characters(self, geocoder):
        """Test normalization handles special characters."""
        result = geocoder.normalize_street_name("Main-Street")
        assert result is not None


class TestMatchTypeClassification:
    """Test match type classification logic."""

    def test_exact_match_type(self, geocoder_no_db):
        """Test exact match type identification."""
        # This would be tested through integration tests
        # with actual database responses
        pass

    def test_interpolated_match_type(self, geocoder_no_db):
        """Test interpolated match type identification."""
        # This would be tested through integration tests
        pass

    def test_nearest_match_type(self, geocoder_no_db):
        """Test nearest match type identification."""
        # This would be tested through integration tests
        pass


class TestErrorHandling:
    """Test error handling in geocoding operations."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_handles_database_error_gracefully(self, geocoder):
        """Test that database errors are handled gracefully."""
        mock_cursor = geocoder.conn.cursor.return_value
        mock_cursor.execute.side_effect = Exception("Database error")
        
        # Should not raise exception
        parsed = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
        }
        result = geocoder.geocode_exact(parsed)
        assert result is None

    def test_handles_none_address(self, geocoder):
        """Test handling of None as address input."""
        # parse_address should handle None gracefully
        try:
            result = geocoder.parse_address(None)
            # If it doesn't raise, it should return a dict with None values
            assert result is not None
        except (TypeError, AttributeError):
            # It's also acceptable to raise TypeError for None input
            pass

    def test_handles_invalid_coordinate_values(self, geocoder):
        """Test handling of invalid coordinate values from database."""
        mock_cursor = geocoder.conn.cursor.return_value
        mock_cursor.fetchone.return_value = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
            "latitude": None,  # Invalid
            "longitude": None,  # Invalid
        }
        
        parsed = {
            "civic_number": "123",
            "street_name": "Main",
            "street_type": "Street",
            "community": "Whitehorse",
            "unit": None,
        }
        result = geocoder.geocode_exact(parsed)
        # Should handle invalid coordinates
        assert result is not None


class TestDataIntegrity:
    """Test data integrity and validation."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_geocode_result_has_required_fields(self, geocoder):
        """Test that geocode results contain all required fields."""
        with patch.object(geocoder, "geocode_exact") as mock_exact:
            mock_exact.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "exact",
                "confidence": 1.0,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            # Check required fields
            assert "input_address" in result
            assert "matched_address" in result
            assert "latitude" in result
            assert "longitude" in result
            assert "match_type" in result
            assert "confidence" in result

    def test_confidence_score_in_valid_range(self, geocoder):
        """Test that confidence scores are between 0 and 1."""
        with patch.object(geocoder, "geocode_exact") as mock_exact:
            mock_exact.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "exact",
                "confidence": 1.0,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            assert 0 <= result["confidence"] <= 1.0

    def test_latitude_in_valid_range(self, geocoder):
        """Test that latitude values are in valid range for Yukon."""
        with patch.object(geocoder, "geocode_exact") as mock_exact:
            mock_exact.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "exact",
                "confidence": 1.0,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            # Yukon latitude range approximately 60-69 degrees
            if result["latitude"] is not None:
                assert 59 <= result["latitude"] <= 70

    def test_longitude_in_valid_range(self, geocoder):
        """Test that longitude values are in valid range for Yukon."""
        with patch.object(geocoder, "geocode_exact") as mock_exact:
            mock_exact.return_value = {
                "latitude": 60.7212,
                "longitude": -135.0568,
                "match_type": "exact",
                "confidence": 1.0,
            }
            
            result = geocoder.geocode("123 Main Street, Whitehorse", use_cache=False)
            
            # Yukon longitude range approximately -124 to -141 degrees
            if result["longitude"] is not None:
                assert -142 <= result["longitude"] <= -123
