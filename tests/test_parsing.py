"""Tests for address parsing functionality."""

import pytest
from yukon_geocode import YukonGeocoder


class TestAddressParsing:
    """Test address parsing methods."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_parse_standard_address(self, geocoder):
        """Test parsing standard address format."""
        result = geocoder.parse_address("123 Main Street, Whitehorse")
        
        assert result["civic_number"] == "123"
        assert result["street_name"] == "Main"
        assert result["street_type"] == "Street"
        assert result["community"] == "Whitehorse"
        assert result["unit"] is None

    def test_parse_canadian_unit_format_numeric(self, geocoder):
        """Test parsing Canadian unit format with numeric unit (5-2)."""
        result = geocoder.parse_address("5-2 Example Rd, Whitehorse")
        
        assert result["civic_number"] == "2"
        assert result["street_name"] == "Example"
        assert result["street_type"] == "Rd"
        assert result["community"] == "Whitehorse"
        assert result["unit"] == "5"

    def test_parse_canadian_unit_format_alpha(self, geocoder):
        """Test parsing Canadian unit format with alpha unit (A-16)."""
        result = geocoder.parse_address("A-16 9th Avenue, Whitehorse")
        
        assert result["civic_number"] == "16"
        assert result["street_name"] == "9th"
        assert result["street_type"] == "Avenue"
        assert result["community"] == "Whitehorse"
        assert result["unit"] == "A"

    def test_parse_canadian_unit_format_alphanumeric(self, geocoder):
        """Test parsing Canadian unit format with alphanumeric unit (2B-50)."""
        result = geocoder.parse_address("2B-50 Main St, Whitehorse")
        
        assert result["civic_number"] == "50"
        assert result["street_name"] == "Main"
        assert result["street_type"] == "St"
        assert result["community"] == "Whitehorse"
        assert result["unit"] == "2B"

    def test_parse_address_with_directional(self, geocoder):
        """Test parsing address with directional (should be stripped)."""
        result = geocoder.parse_address("123 Main Street N, Whitehorse")
        
        assert result["civic_number"] == "123"
        assert result["street_name"] == "Main"
        assert result["street_type"] == "Street"
        assert result["community"] == "Whitehorse"

    def test_parse_address_abbreviated_street_type(self, geocoder):
        """Test parsing address with abbreviated street type."""
        result = geocoder.parse_address("123 Main St, Whitehorse")
        
        assert result["civic_number"] == "123"
        assert result["street_name"] == "Main"
        assert result["street_type"] == "St"

    def test_parse_address_no_city(self, geocoder):
        """Test parsing address without city."""
        result = geocoder.parse_address("123 Main Street")
        
        assert result["civic_number"] == "123"
        assert result["street_name"] == "Main"
        assert result["street_type"] == "Street"
        assert result["community"] is None

    def test_parse_address_no_civic_number(self, geocoder):
        """Test parsing address without civic number."""
        result = geocoder.parse_address("Main Street, Whitehorse")
        
        assert result["civic_number"] is None
        assert result["street_name"] == "Main"
        assert result["street_type"] == "Street"
        assert result["community"] == "Whitehorse"

    def test_parse_address_case_insensitive(self, geocoder):
        """Test that parsing is case-insensitive."""
        result_upper = geocoder.parse_address("123 MAIN STREET, WHITEHORSE")
        result_lower = geocoder.parse_address("123 main street, whitehorse")
        result_mixed = geocoder.parse_address("123 MaIn StReEt, WhItEhOrSe")
        
        # All should parse to same components
        assert result_upper["civic_number"] == result_lower["civic_number"] == "123"
        assert result_upper["community"].lower() == result_lower["community"].lower()

    def test_parse_address_extra_whitespace(self, geocoder):
        """Test parsing address with extra whitespace."""
        result = geocoder.parse_address("  123   Main   Street,   Whitehorse  ")
        
        assert result["civic_number"] == "123"
        assert result["street_name"] == "Main"
        assert result["street_type"] == "Street"
        assert result["community"] == "Whitehorse"

    def test_parse_empty_address(self, geocoder):
        """Test parsing empty address."""
        result = geocoder.parse_address("")
        
        assert result["civic_number"] is None
        # Empty string is acceptable for street_name when parsing empty address
        assert result["street_name"] in (None, "")

    def test_parse_address_with_numeric_street(self, geocoder):
        """Test parsing address with numeric street name."""
        result = geocoder.parse_address("100 1st Avenue, Whitehorse")
        
        assert result["civic_number"] == "100"
        assert result["street_name"] == "1st"
        assert result["street_type"] == "Avenue"

    def test_normalize_street_name(self, geocoder):
        """Test street name normalization."""
        normalized = geocoder.normalize_street_name("Main Street")
        assert "main" in normalized.lower()
        
        normalized = geocoder.normalize_street_name("1st Avenue")
        assert "1st" in normalized.lower()


class TestInputValidation:
    """Test input validation and edge cases."""

    @pytest.fixture
    def geocoder(self, geocoder_no_db):
        """Geocoder instance for testing."""
        return geocoder_no_db

    def test_sql_injection_attempt(self, geocoder):
        """Test that SQL injection attempts are safely handled."""
        malicious_input = "123 Main Street'; DROP TABLE yukon_addresses; --, Whitehorse"
        
        # Should parse without raising exception
        result = geocoder.parse_address(malicious_input)
        assert result is not None

    def test_xss_attempt(self, geocoder):
        """Test that XSS attempts are handled."""
        malicious_input = "123 Main Street<script>alert('xss')</script>, Whitehorse"
        
        # Should parse without raising exception
        result = geocoder.parse_address(malicious_input)
        assert result is not None

    def test_very_long_input(self, geocoder):
        """Test handling of very long input strings."""
        long_street = "123 " + "A" * 200 + " Street, Whitehorse"
        
        # Should parse without raising exception
        result = geocoder.parse_address(long_street)
        assert result is not None

    def test_special_characters(self, geocoder):
        """Test handling of special characters."""
        test_cases = [
            "123 Main Street, Whitehorse!",
            "123 Main Street?, Whitehorse",
            "123 Main Street; Whitehorse",
            "123 Main Street - Whitehorse",
        ]
        
        for address in test_cases:
            result = geocoder.parse_address(address)
            assert result is not None

    def test_fractional_civic_number(self, geocoder):
        """Test handling of fractional civic numbers."""
        result = geocoder.parse_address("123 1/2 Main Street, Whitehorse")
        assert result is not None

    def test_zero_civic_number(self, geocoder):
        """Test handling of zero civic number."""
        result = geocoder.parse_address("0 Main Street, Whitehorse")
        assert result["civic_number"] == "0"

    def test_large_civic_number(self, geocoder):
        """Test handling of very large civic number."""
        result = geocoder.parse_address("999999 Main Street, Whitehorse")
        assert result["civic_number"] == "999999"
