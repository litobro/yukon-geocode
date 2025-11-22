"""Geocoding and address interpolation for Yukon addresses."""

import re
from typing import Dict, List, Optional
from psycopg2.extras import RealDictCursor

from yukon_geocode.config import get_db_connection


class YukonGeocoder:
    """Geocode Yukon addresses using PostGIS and address interpolation."""

    # Ordinal number mapping for normalization
    ORDINALS = {
        "first": "1st",
        "second": "2nd",
        "third": "3rd",
        "fourth": "4th",
        "fifth": "5th",
        "sixth": "6th",
        "seventh": "7th",
        "eighth": "8th",
        "ninth": "9th",
        "tenth": "10th",
        "eleventh": "11th",
        "twelfth": "12th",
        "thirteenth": "13th",
        "fourteenth": "14th",
        "fifteenth": "15th",
    }

    def __init__(self, cache_ttl: int = 60):
        """
        Initialize the geocoder.

        Args:
            cache_ttl: Cache time-to-live in seconds (default: 60)
        """
        self.conn = get_db_connection()
        self.cache_ttl = cache_ttl
        self._cache = {}  # In-memory cache: {address: (result, timestamp)}

    def normalize_street_name(self, name):
        """Normalize street name by converting ordinal words to numbers."""
        if not name:
            return name

        name_lower = name.lower()
        for word, abbr in self.ORDINALS.items():
            name_lower = name_lower.replace(word, abbr)
        return name_lower

    def __del__(self):
        """Clean up database connection."""
        if hasattr(self, "conn") and self.conn:
            self.conn.close()

    def parse_address(self, address: str) -> Dict[str, str]:
        """
        Parse an address string into components.

        Args:
            address: Address string (e.g., "123 Main Street, Whitehorse")

        Returns:
            Dictionary with parsed components
        """
        # Remove extra whitespace
        address = " ".join(address.split())

        # Extract unit/suite/apt information BEFORE removing it
        unit = None

        # Check for Canadian format: Unit-Civic (e.g., "104-51 Main St" or "A-16 Main St")
        canadian_unit_pattern = r"^([\dA-Z]+)-(\d+)\s+(.+)$"
        canadian_match = re.match(canadian_unit_pattern, address, re.IGNORECASE)
        if canadian_match:
            unit = canadian_match.group(1).upper()
            # Reconstruct address as "civic street, community"
            address = f"{canadian_match.group(2)} {canadian_match.group(3)}"

        # Standard unit patterns: "Unit 5", "Apt 5", "#5"
        unit_pattern = r"\s+(UNIT|APT|APARTMENT|SUITE|#)\s+([\dA-Z]+)"
        unit_match = re.search(unit_pattern, address, re.IGNORECASE)
        if unit_match and not unit:  # Only if we didn't already find Canadian format
            unit = unit_match.group(2)

        # Remove unit/suite/apt information from address string for street parsing
        address_no_unit = re.sub(unit_pattern + r".*?(?=,|$)", "", address, flags=re.IGNORECASE)

        # Split by comma to separate street from community
        parts = [p.strip() for p in address_no_unit.split(",")]
        street_part = parts[0]
        community = parts[1] if len(parts) > 1 else None

        # Extract civic number from the beginning - but handle special cases
        # Pattern: digits optionally followed by a letter suffix (e.g., 123A)
        # But NOT directional indicators like "12TH E" where E is separate
        civic_match = re.match(r"^(\d+)([A-Z])?\s+(.+)$", street_part, re.IGNORECASE)

        if civic_match:
            civic_number = civic_match.group(1)
            suffix = civic_match.group(2)
            street_remainder = civic_match.group(3)

            # If there's a suffix like A, B, C (single letter), keep it with civic number
            if suffix:
                civic_number += suffix
        else:
            civic_number = None
            street_remainder = street_part

        # Common street types in Yukon
        street_types = [
            "Street",
            "St",
            "Avenue",
            "Ave",
            "Road",
            "Rd",
            "Drive",
            "Dr",
            "Lane",
            "Ln",
            "Boulevard",
            "Blvd",
            "Crescent",
            "Cres",
            "Court",
            "Ct",
            "Crt",
            "Place",
            "Pl",
            "Way",
            "Circle",
            "Cir",
            "Trail",
            "Highway",
            "Hwy",
        ]

        # Try to extract street type
        street_type = None
        street_name = street_remainder

        for st_type in street_types:
            pattern = rf"\b{re.escape(st_type)}\b"
            if re.search(pattern, street_remainder, re.IGNORECASE):
                street_type = st_type
                street_name = re.sub(pattern, "", street_remainder, flags=re.IGNORECASE).strip()
                break

        # Remove directional indicators (N, S, E, W, NE, NW, SE, SW) from end of street name
        # Common in addresses like "10TH AVE E" or "MAIN ST N"
        directional_pattern = r"\s+(N|S|E|W|NE|NW|SE|SW)$"
        street_name = re.sub(directional_pattern, "", street_name, flags=re.IGNORECASE).strip()

        return {
            "civic_number": civic_number,
            "street_name": street_name,
            "street_type": street_type,
            "unit": unit,
            "community": community,
            "original": address,
        }

    def geocode_exact(self, parsed_address: Dict[str, str]) -> Optional[Dict]:
        """
        Try to find an exact match in the civic address points.

        Args:
            parsed_address: Parsed address components

        Returns:
            Geocoding result or None
        """
        cur = self.conn.cursor(cursor_factory=RealDictCursor)

        # Build query based on available components
        conditions = []
        params = []

        if parsed_address.get("civic_number"):
            # Clean civic number - remove any non-digits for comparison
            civic_clean = re.sub(r"[^0-9]", "", parsed_address["civic_number"])
            if civic_clean:
                conditions.append("civic_number = %s")
                params.append(civic_clean)

        if parsed_address.get("street_name"):
            # Make sure street_name doesn't look like a number-only string
            street_name = parsed_address["street_name"]
            if street_name and not street_name.isdigit():
                # Try both original and normalized versions
                normalized = self.normalize_street_name(street_name)
                conditions.append("(street_name ILIKE %s OR LOWER(street_name) ILIKE %s)")
                params.append(f"%{street_name}%")
                params.append(f"%{normalized}%")

        if parsed_address.get("community"):
            conditions.append("community ILIKE %s")
            params.append(f"%{parsed_address['community']}%")

        if not conditions:
            return None

        # First try: exact match including unit
        if parsed_address.get("unit"):
            unit_conditions = conditions + ["unit = %s"]
            unit_params = params + [parsed_address["unit"]]

            query = f"""
                SELECT 
                    full_address,
                    ST_X(geometry) as longitude,
                    ST_Y(geometry) as latitude,
                    community,
                    unit,
                    'exact' as match_type,
                    1.0 as confidence
                FROM yukon_addresses
                WHERE {' AND '.join(unit_conditions)}
                LIMIT 1
            """

            try:
                cur.execute(query, unit_params)
                result = cur.fetchone()
                if result:
                    cur.close()
                    return dict(result)
            except Exception:
                self.conn.rollback()

        # Second try: match civic/street/community without unit requirement
        # This handles cases where building exists but unit doesn't (better than interpolation)
        query = f"""
            SELECT 
                full_address,
                ST_X(geometry) as longitude,
                ST_Y(geometry) as latitude,
                community,
                unit,
                'exact' as match_type,
                0.9 as confidence
            FROM yukon_addresses
            WHERE {' AND '.join(conditions)}
            LIMIT 1
        """

        try:
            cur.execute(query, params)
            result = cur.fetchone()
            cur.close()

            if result:
                return dict(result)
        except Exception:
            self.conn.rollback()
            cur.close()

        return None

    def geocode_interpolated(self, parsed_address: Dict[str, str]) -> Optional[Dict]:
        """
        Geocode by interpolating along a road segment.

        Args:
            parsed_address: Parsed address components

        Returns:
            Geocoding result or None
        """
        civic_number = parsed_address.get("civic_number")
        if not civic_number:
            return None

        try:
            # Clean civic number - remove any non-digits
            civic_clean = re.sub(r"[^0-9]", "", civic_number)
            if not civic_clean:
                return None
            civic_num = int(civic_clean)
        except (ValueError, TypeError):
            return None

        cur = self.conn.cursor(cursor_factory=RealDictCursor)

        # Find matching road segment with address ranges
        conditions = []
        params = []

        # Add civic_num params FIRST for the CASE expression (2 instances)
        params.extend([civic_num, civic_num])

        if parsed_address.get("street_name"):
            normalized = self.normalize_street_name(parsed_address["street_name"])
            conditions.append("(road_name ILIKE %s OR LOWER(road_name) ILIKE %s)")
            params.append(f"%{parsed_address['street_name']}%")
            params.append(f"%{normalized}%")

        if parsed_address.get("community"):
            conditions.append("community ILIKE %s")
            params.append(f"%{parsed_address['community']}%")

        if not conditions:
            return None

        # Add civic_num params AGAIN for the WHERE BETWEEN clauses (2 more instances)
        params.extend([civic_num, civic_num])

        query = f"""
            SELECT 
                road_name,
                road_type,
                community,
                from_left,
                to_left,
                from_right,
                to_right,
                geometry,
                CASE 
                    WHEN from_left IS NOT NULL AND to_left IS NOT NULL 
                         AND %s BETWEEN LEAST(from_left, to_left) AND GREATEST(from_left, to_left)
                    THEN 'left'
                    WHEN from_right IS NOT NULL AND to_right IS NOT NULL 
                         AND %s BETWEEN LEAST(from_right, to_right) AND GREATEST(from_right, to_right)
                    THEN 'right'
                    ELSE NULL
                END as side
            FROM yukon_roads
            WHERE {' AND '.join(conditions)}
                AND (
                    (from_left IS NOT NULL AND to_left IS NOT NULL 
                     AND %s BETWEEN LEAST(from_left, to_left) AND GREATEST(from_left, to_left))
                    OR
                    (from_right IS NOT NULL AND to_right IS NOT NULL 
                     AND %s BETWEEN LEAST(from_right, to_right) AND GREATEST(from_right, to_right))
                )
            LIMIT 1
        """

        try:
            cur.execute(query, params)
            road = cur.fetchone()

            if not road or not road["side"]:
                cur.close()
                return None

            # Calculate interpolation factor
            if road["side"] == "left":
                from_addr = road["from_left"]
                to_addr = road["to_left"]
            else:
                from_addr = road["from_right"]
                to_addr = road["to_right"]

            # Calculate position along the line
            if from_addr == to_addr:
                fraction = 0.5
            else:
                fraction = (civic_num - from_addr) / (to_addr - from_addr)

            # Clamp fraction to [0, 1]
            fraction = max(0.0, min(1.0, fraction))

            # Get interpolated point
            cur.execute(
                """
                SELECT 
                    ST_X(ST_LineInterpolatePoint(geometry, %s)) as longitude,
                    ST_Y(ST_LineInterpolatePoint(geometry, %s)) as latitude
                FROM yukon_roads
                WHERE road_name = %s AND community = %s
                LIMIT 1
            """,
                (fraction, fraction, road["road_name"], road["community"]),
            )

            point = cur.fetchone()
            cur.close()

            if point:
                full_address = f"{civic_number} {road['road_name']}"
                if road["road_type"]:
                    full_address += f" {road['road_type']}"
                if road["community"]:
                    full_address += f", {road['community']}"

                return {
                    "full_address": full_address,
                    "longitude": point["longitude"],
                    "latitude": point["latitude"],
                    "community": road["community"],
                    "match_type": "interpolated",
                    "confidence": 0.8,
                }
        except Exception:
            self.conn.rollback()
            cur.close()

        return None

    def geocode_nearest(self, parsed_address: Dict[str, str]) -> Optional[Dict]:
        """
        Find the nearest address on the same street when exact/interpolated fails.

        Args:
            parsed_address: Parsed address components

        Returns:
            Geocoding result or None
        """
        civic_number = parsed_address.get("civic_number")
        if not civic_number or not parsed_address.get("street_name"):
            return None

        try:
            # Clean civic number - remove any non-digits
            civic_clean = re.sub(r"[^0-9]", "", civic_number)
            if not civic_clean:
                return None
            civic_num = int(civic_clean)
        except (ValueError, TypeError):
            return None

        cur = self.conn.cursor(cursor_factory=RealDictCursor)

        # Build conditions for street matching
        conditions = []
        params = []

        # Add civic_num FIRST for the ABS calculation in SELECT
        params.append(civic_num)

        if parsed_address.get("street_name"):
            normalized = self.normalize_street_name(parsed_address["street_name"])
            conditions.append("(street_name ILIKE %s OR LOWER(street_name) ILIKE %s)")
            params.append(f"%{parsed_address['street_name']}%")
            params.append(f"%{normalized}%")

        if parsed_address.get("community"):
            conditions.append("community ILIKE %s")
            params.append(f"%{parsed_address['community']}%")

        if not conditions:
            return None

        query = f"""
            SELECT 
                full_address,
                civic_number,
                ST_X(geometry) as longitude,
                ST_Y(geometry) as latitude,
                community,
                ABS(civic_number::int - %s) as distance
            FROM yukon_addresses
            WHERE {' AND '.join(conditions)}
                AND civic_number ~ '^[0-9]+$'
            ORDER BY distance
            LIMIT 1
        """

        try:
            cur.execute(query, params)
            result = cur.fetchone()
            cur.close()

            if result:
                # Calculate confidence based on distance
                # Closer = higher confidence, but cap at 0.5
                distance = result["distance"]
                confidence = max(0.3, 0.5 - (distance / 100))

                return {
                    "full_address": result["full_address"],
                    "longitude": result["longitude"],
                    "latitude": result["latitude"],
                    "community": result["community"],
                    "match_type": "nearest",
                    "confidence": confidence,
                    "nearest_civic": result["civic_number"],
                    "requested_civic": civic_number,
                }
        except Exception:
            self.conn.rollback()
            cur.close()

        return None

    def geocode_fuzzy(self, parsed_address: Dict[str, str]) -> Optional[Dict]:
        """
        Try fuzzy matching on street names.

        Args:
            parsed_address: Parsed address components

        Returns:
            Geocoding result or None
        """
        if not parsed_address.get("street_name"):
            return None

        cur = self.conn.cursor(cursor_factory=RealDictCursor)

        # Build conditions
        conditions = []
        params = [parsed_address["street_name"]]

        if parsed_address.get("community"):
            conditions.append("community ILIKE %s")
            params.append(f"%{parsed_address['community']}%")

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        query = f"""
            SELECT 
                full_address,
                ST_X(geometry) as longitude,
                ST_Y(geometry) as latitude,
                community,
                similarity(street_name, %s) as sim_score
            FROM yukon_addresses
            {where_clause}
            ORDER BY similarity(street_name, %s) DESC
            LIMIT 1
        """

        # Add street_name parameter again for ORDER BY
        params.append(parsed_address["street_name"])

        try:
            cur.execute(query, params)
            result = cur.fetchone()
            cur.close()

            if result and result["sim_score"] > 0.6:  # Minimum similarity threshold
                return {
                    "full_address": result["full_address"],
                    "longitude": result["longitude"],
                    "latitude": result["latitude"],
                    "community": result["community"],
                    "match_type": "fuzzy",
                    "confidence": 0.6,
                }
        except Exception:
            self.conn.rollback()
            cur.close()

        return None

    def geocode(self, address: str, use_cache: bool = True) -> Dict:
        """
        Geocode an address using multiple strategies.

        Args:
            address: Address string to geocode
            use_cache: Deprecated - caching should be handled externally

        Returns:
            Dictionary with geocoding result
        """
        # Parse the address
        parsed = self.parse_address(address)

        # Try exact match first
        result = self.geocode_exact(parsed)

        # Try interpolation if exact match fails
        if not result:
            result = self.geocode_interpolated(parsed)

        # Try nearest address on same street if interpolation fails
        if not result:
            result = self.geocode_nearest(parsed)

        # Fuzzy matching disabled - produces too many false matches
        # if not result:
        #     result = self.geocode_fuzzy(parsed)

        # Format result
        if result:
            output = {
                "input_address": address,
                "matched_address": result.get("full_address", ""),
                "latitude": result["latitude"],
                "longitude": result["longitude"],
                "community": result.get("community", ""),
                "match_type": result["match_type"],
                "confidence": result["confidence"],
            }

            return output
        else:
            return {
                "input_address": address,
                "matched_address": None,
                "latitude": None,
                "longitude": None,
                "community": None,
                "match_type": "not_found",
                "confidence": 0.0,
            }

    def geocode_batch(self, addresses: List[str], use_cache: bool = True) -> List[Dict]:
        """
        Geocode multiple addresses.

        Args:
            addresses: List of address strings
            use_cache: Deprecated - caching should be handled externally

        Returns:
            List of geocoding results
        """
        results = []
        for address in addresses:
            result = self.geocode(address, use_cache=False)
            results.append(result)
        return results

    def _get_from_cache(self, address: str) -> Optional[Dict]:
        """Get geocoding result from cache."""
        cur = self.conn.cursor(cursor_factory=RealDictCursor)

        cur.execute(
            """
            SELECT 
                input_address,
                standardized_address as matched_address,
                latitude,
                longitude,
                match_type,
                confidence
            FROM geocode_cache
            WHERE input_address = %s
        """,
            (address,),
        )

        result = cur.fetchone()
        cur.close()

        if result:
            return dict(result)
        return None

    def _save_to_cache(self, result: Dict):
        """Save geocoding result to cache."""
        cur = self.conn.cursor()

        try:
            cur.execute(
                """
                INSERT INTO geocode_cache 
                (input_address, standardized_address, latitude, longitude, 
                 match_type, confidence, geometry)
                VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))
                ON CONFLICT (input_address) DO UPDATE SET
                    standardized_address = EXCLUDED.standardized_address,
                    latitude = EXCLUDED.latitude,
                    longitude = EXCLUDED.longitude,
                    match_type = EXCLUDED.match_type,
                    confidence = EXCLUDED.confidence,
                    geometry = EXCLUDED.geometry
            """,
                (
                    result["input_address"],
                    result["matched_address"],
                    result["latitude"],
                    result["longitude"],
                    result["match_type"],
                    result["confidence"],
                    result["longitude"],
                    result["latitude"],
                ),
            )

            self.conn.commit()
        except Exception as e:
            self.conn.rollback()
            print(f"Warning: Could not save to cache: {e}")
        finally:
            cur.close()


if __name__ == "__main__":
    # Test the geocoder
    geocoder = YukonGeocoder()

    test_addresses = [
        "1308 Grove St, Whitehorse",
        "905 Alaska Hwy, Whitehorse",
        "602 Hyland Ave, Watson Lake",
    ]

    for addr in test_addresses:
        result = geocoder.geocode(addr)
        print(f"\nAddress: {addr}")
        print(f"Result: {result}")
