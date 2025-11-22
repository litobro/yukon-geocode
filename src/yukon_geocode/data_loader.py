"""Download and load GeoYukon data into PostGIS database."""

import requests
import zipfile
from pathlib import Path
import geopandas as gpd
from tqdm import tqdm
import json
import pandas as pd

from yukon_geocode.config import get_db_connection, ROAD_NETWORK_URL, CIVIC_ADDRESS_URL


class YukonDataLoader:
    """Handles downloading and importing GeoYukon data."""

    def __init__(self, data_dir="./data"):
        """
        Initialize the data loader.

        Args:
            data_dir: Directory to store downloaded data
        """
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(exist_ok=True)

    def download_shapefile(self, url, name):
        """
        Download a shapefile from GeoYukon.

        Args:
            url: URL to download from
            name: Name for the downloaded file

        Returns:
            Path to the downloaded shapefile
        """
        print(f"\nDownloading {name}...")

        # Direct shapefile URLs from GeoYukon
        zip_filename = None

        # Common patterns for Yukon open data - use .shp.zip extension
        if "Road_Network" in url:
            zip_filename = "Yukon_Road_Network.shp.zip"
        elif "Civic_Address" in url:
            zip_filename = "Civic_Address_Point.shp.zip"

        if zip_filename:
            file_url = url.rstrip("/") + "/" + zip_filename
        else:
            # Fallback: try to parse the directory listing
            # This is a simplified approach - you may need to adjust based on actual HTML
            file_url = url

        # Download the file
        zip_path = self.data_dir / f"{name}.zip"

        try:
            print(f"  Downloading from: {file_url}")
            response = requests.get(file_url, stream=True)
            response.raise_for_status()

            total_size = int(response.headers.get("content-length", 0))

            with (
                open(zip_path, "wb") as f,
                tqdm(total=total_size, unit="B", unit_scale=True, desc=name) as pbar,
            ):
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
                    pbar.update(len(chunk))

            print(f"  ✓ Downloaded to {zip_path}")

        except requests.exceptions.RequestException:
            print(f"  ⚠ Could not download from {file_url}")
            print("  Please manually download the shapefile from:")
            print(f"  {url}")
            print(f"  And save it as: {zip_path}")
            raise

        # Extract the shapefile
        extract_dir = self.data_dir / name
        extract_dir.mkdir(exist_ok=True)

        print(f"  Extracting to {extract_dir}...")
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            zip_ref.extractall(extract_dir)

        # Find the .shp file
        shp_files = list(extract_dir.glob("**/*.shp"))
        if not shp_files:
            raise FileNotFoundError(f"No .shp file found in {extract_dir}")

        print(f"  ✓ Extracted shapefile: {shp_files[0].name}")
        return shp_files[0]

    def load_roads(self, shapefile_path=None):
        """
        Load road network data into the database.

        Args:
            shapefile_path: Path to shapefile, or None to download
        """
        if shapefile_path is None:
            shapefile_path = self.download_shapefile(ROAD_NETWORK_URL, "road_network")

        print("\nLoading road network into database...")

        # Read shapefile with geopandas - use pyogrio engine for faster I/O
        try:
            gdf = gpd.read_file(shapefile_path, engine="pyogrio")
        except (ImportError, ValueError):
            # Fallback to default fiona engine if pyogrio not available
            gdf = gpd.read_file(shapefile_path)

        # Ensure we're using WGS84 (EPSG:4326)
        if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
            print(f"  Reprojecting from {gdf.crs} to EPSG:4326...")
            gdf = gdf.to_crs(epsg=4326)

        print(f"  Found {len(gdf)} road segments")

        # Prepare data for bulk insert
        print("  Preparing data for bulk insert...")

        # Map column names and prepare rows
        records = []
        for idx, row in gdf.iterrows():
            # Extract relevant fields using actual Yukon road network field names
            road_name = row.get("STREETNAME", row.get("ROUTENAME1", row.get("ST_NAME", "")))
            road_type = row.get("ROAD_TYPE", row.get("ST_POSTYPE", ""))
            community = row.get("COMMUNITY", row.get("INC_MUNI", ""))

            # Address ranges - Yukon uses LFTADDNUMF/L and RGTADDNUMF/L
            from_left = row.get("LFTADDNUMF", row.get("FROM_LEFT", None))
            to_left = row.get("LFTADDNUML", row.get("TO_LEFT", None))
            from_right = row.get("RGTADDNUMF", row.get("FROM_RIGHT", None))
            to_right = row.get("RGTADDNUML", row.get("TO_RIGHT", None))

            # Convert to int and handle 0 values (treat as None)
            if from_left is not None and float(from_left) == 0:
                from_left = None
            elif from_left is not None:
                from_left = int(float(from_left))

            if to_left is not None and float(to_left) == 0:
                to_left = None
            elif to_left is not None:
                to_left = int(float(to_left))

            if from_right is not None and float(from_right) == 0:
                from_right = None
            elif from_right is not None:
                from_right = int(float(from_right))

            if to_right is not None and float(to_right) == 0:
                to_right = None
            elif to_right is not None:
                to_right = int(float(to_right))

            # Store original data as JSON
            original_data = row.drop("geometry").to_dict()
            original_data = {
                k: (v if not isinstance(v, (pd.Timestamp, pd.Timedelta)) else str(v))
                for k, v in original_data.items()
                if pd.notna(v)
            }

            # Get WKT geometry
            geom_wkt = row.geometry.wkt if row.geometry is not None else None

            if geom_wkt:
                records.append(
                    (
                        road_name,
                        road_type,
                        community,
                        from_left,
                        to_left,
                        from_right,
                        to_right,
                        geom_wkt,
                        json.dumps(original_data),
                    )
                )

        conn = get_db_connection()
        cur = conn.cursor()

        try:
            # Clear existing data (TRUNCATE is much faster than DELETE)
            cur.execute("TRUNCATE TABLE yukon_roads CASCADE;")

            # Bulk insert using execute_values for much faster performance
            from psycopg2.extras import execute_values

            print(f"  Bulk inserting {len(records)} road segments...")
            execute_values(
                cur,
                """
                INSERT INTO yukon_roads 
                (road_name, road_type, community, from_left, to_left, 
                 from_right, to_right, geometry, original_data)
                VALUES %s
                """,
                records,
                template="(%s, %s, %s, %s, %s, %s, %s, ST_GeomFromText(%s, 4326), %s)",
                page_size=1000,
            )

            conn.commit()
            print(f"  ✓ Loaded {len(records)} road segments")

        except Exception as e:
            conn.rollback()
            print(f"  ❌ Error loading roads: {e}")
            raise
        finally:
            cur.close()
            conn.close()

    def load_addresses(self, shapefile_path=None):
        """
        Load civic address points into the database.

        Args:
            shapefile_path: Path to shapefile, or None to download
        """
        if shapefile_path is None:
            shapefile_path = self.download_shapefile(CIVIC_ADDRESS_URL, "civic_addresses")

        print("\nLoading civic addresses into database...")

        # Read shapefile with geopandas - use pyogrio engine for faster I/O
        try:
            gdf = gpd.read_file(shapefile_path, engine="pyogrio")
        except (ImportError, ValueError):
            # Fallback to default fiona engine if pyogrio not available
            gdf = gpd.read_file(shapefile_path)

        # Ensure we're using WGS84 (EPSG:4326)
        if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
            print(f"  Reprojecting from {gdf.crs} to EPSG:4326...")
            gdf = gdf.to_crs(epsg=4326)

        print(f"  Found {len(gdf)} address points")

        # Prepare data for bulk insert
        print("  Preparing data for bulk insert...")

        # Map column names and prepare rows
        records = []
        for idx, row in gdf.iterrows():
            # Extract relevant fields using actual Yukon GeoYukon field names
            civic_number = row.get("ADD_NUMBER", row.get("CIVIC_NUMB", row.get("NUMBER", "")))
            street_name = row.get("ST_NAME", row.get("STREET_NAM", row.get("STREET", "")))
            street_type = row.get("ST_POSTYPE", row.get("STREET_TYP", row.get("SUFFIX", "")))
            community = row.get("INC_MUNI", row.get("COMMUNITY", row.get("CITY", "")))
            postal_code = row.get("POST_CODE", row.get("POSTAL_COD", row.get("POSTALCODE", "")))

            # Extract unit number (if present and not '0' or complex range)
            unit = row.get("UNIT", "")
            if unit and str(unit) != "0":
                unit_str = str(unit).strip()
                # Skip complex ranges like "Units 201 to 210", keep simple units
                if len(unit_str) <= 20 and not unit_str.lower().startswith("units"):
                    unit = unit_str
                else:
                    unit = None
            else:
                unit = None

            # Build full address
            full_address = f"{civic_number} {street_name} {street_type}".strip()
            if community:
                full_address += f", {community}"

            # Store original data as JSON
            original_data = row.drop("geometry").to_dict()
            original_data = {
                k: (v if not isinstance(v, (pd.Timestamp, pd.Timedelta)) else str(v))
                for k, v in original_data.items()
                if pd.notna(v)
            }

            # Get WKT geometry
            geom_wkt = row.geometry.wkt if row.geometry is not None else None

            if geom_wkt:
                records.append(
                    (
                        civic_number,
                        street_name,
                        street_type,
                        community,
                        postal_code,
                        unit,
                        full_address,
                        geom_wkt,
                        json.dumps(original_data),
                    )
                )

        conn = get_db_connection()
        cur = conn.cursor()

        try:
            # Clear existing data (TRUNCATE is much faster than DELETE)
            cur.execute("TRUNCATE TABLE yukon_addresses CASCADE;")

            # Bulk insert using execute_values for much faster performance
            from psycopg2.extras import execute_values

            print(f"  Bulk inserting {len(records)} addresses...")
            execute_values(
                cur,
                """
                INSERT INTO yukon_addresses 
                (civic_number, street_name, street_type, community, 
                 postal_code, unit, full_address, geometry, original_data)
                VALUES %s
                """,
                records,
                template="(%s, %s, %s, %s, %s, %s, %s, ST_GeomFromText(%s, 4326), %s)",
                page_size=1000,
            )

            conn.commit()
            print(f"  ✓ Loaded {len(records)} address points")

        except Exception as e:
            conn.rollback()
            print(f"  ❌ Error loading addresses: {e}")
            raise
        finally:
            cur.close()
            conn.close()

    def load_all(self):
        """Download and load all GeoYukon data."""
        print("=" * 60)
        print("Loading GeoYukon Data")
        print("=" * 60)

        self.load_roads()
        self.load_addresses()
        self.compute_address_ranges()

        print("\n" + "=" * 60)
        print("✅ All data loaded successfully!")
        print("=" * 60)

    def compute_address_ranges(self):
        """
        Calculate address ranges for road segments by analyzing civic addresses.

        For each road segment:
        1. Find all civic addresses on that street/community
        2. Determine which side (left/right) each address is on
        3. Calculate min/max addresses for each side
        4. Update the road segment with the computed ranges
        """
        print("\n" + "=" * 60)
        print("Computing Address Ranges for Road Segments")
        print("=" * 60)

        conn = get_db_connection()
        cur = conn.cursor()

        try:
            # Get count of roads without address ranges
            cur.execute(
                """
                SELECT COUNT(*) 
                FROM yukon_roads 
                WHERE from_left IS NULL 
                   OR to_left IS NULL 
                   OR from_right IS NULL 
                   OR to_right IS NULL
            """
            )
            roads_without_ranges = cur.fetchone()[0]
            print(f"Roads without complete address ranges: {roads_without_ranges:,}")

            # Get count of roads with street names
            cur.execute(
                """
                SELECT COUNT(*) 
                FROM yukon_roads 
                WHERE road_name IS NOT NULL 
                  AND road_name != ''
                  AND (from_left IS NULL OR to_left IS NULL OR from_right IS NULL OR to_right IS NULL)
            """
            )
            named_roads_without_ranges = cur.fetchone()[0]
            print(f"Named roads without ranges: {named_roads_without_ranges:,}\n")

            # Get all road IDs that need processing
            cur.execute(
                """
                SELECT id 
                FROM yukon_roads 
                WHERE road_name IS NOT NULL 
                  AND road_name != ''
                  AND (from_left IS NULL OR to_left IS NULL OR from_right IS NULL OR to_right IS NULL)
                ORDER BY id
            """
            )
            road_ids = [row[0] for row in cur.fetchall()]

            if not road_ids:
                print("⚠ No roads to process. Skipping...")
                return

            # Process in batches
            batch_size = 100
            total_updated = 0
            total_batches = (len(road_ids) + batch_size - 1) // batch_size

            print(
                f"Processing {len(road_ids):,} road segments in {total_batches} batches of {batch_size}..."
            )

            for batch_num in range(0, len(road_ids), batch_size):
                batch_ids = road_ids[batch_num : batch_num + batch_size]
                batch_index = batch_num // batch_size + 1

                if batch_index == 1:  # Debug first batch
                    print(f"  DEBUG: batch_ids sample: {batch_ids[:5]}...")

                try:
                    # Process this batch
                    cur.execute(
                        """
                        WITH road_segments AS (
                            SELECT 
                                r.id,
                                r.road_name,
                                r.community,
                                r.geometry,
                                -- Normalize ordinal numbers for matching
                                REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(
                                REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(
                                    LOWER(r.road_name),
                                    'first', '1st'), 'second', '2nd'), 'third', '3rd'), 'fourth', '4th'), 'fifth', '5th'),
                                    'sixth', '6th'), 'seventh', '7th'), 'eighth', '8th'), 'ninth', '9th'), 'tenth', '10th'),
                                    'eleventh', '11th'), 'twelfth', '12th'), 'thirteenth', '13th'), 'fourteenth', '14th'), 'fifteenth', '15th'
                                ) as normalized_name
                            FROM yukon_roads r
                            WHERE r.id = ANY(%s)
                              AND ST_NPoints(r.geometry) >= 2  -- Need at least 2 points
                        ),
                        addresses_on_roads AS (
                            SELECT 
                                rs.id as road_id,
                                CAST(a.civic_number AS INTEGER) as civic_int,
                                CASE 
                                    WHEN sign(
                                        (ST_X(ST_EndPoint(rs.geometry)) - ST_X(ST_StartPoint(rs.geometry))) * 
                                        (ST_Y(a.geometry) - ST_Y(ST_StartPoint(rs.geometry))) -
                                        (ST_Y(ST_EndPoint(rs.geometry)) - ST_Y(ST_StartPoint(rs.geometry))) * 
                                        (ST_X(a.geometry) - ST_X(ST_StartPoint(rs.geometry)))
                                    ) > 0 THEN 'left'
                                    ELSE 'right'
                                END as side
                            FROM road_segments rs
                            JOIN yukon_addresses a ON (
                                (
                                    -- Try exact match first
                                    a.street_name ILIKE rs.road_name
                                    -- Or try normalized ordinal match
                                    OR LOWER(a.street_name) ILIKE rs.normalized_name
                                    OR rs.normalized_name ILIKE LOWER(a.street_name)
                                )
                                AND a.civic_number ~ '^[0-9]+$'
                                AND ST_DWithin(a.geometry, rs.geometry, 0.001)
                                AND (
                                    (rs.community IS NULL OR rs.community = '')
                                    OR (a.community IS NULL OR a.community = '')
                                    OR a.community ILIKE '%%' || rs.community || '%%'
                                    OR rs.community ILIKE '%%' || a.community || '%%'
                                )
                            )
                        ),
                        computed_ranges AS (
                            SELECT 
                                road_id,
                                MIN(CASE WHEN side = 'left' THEN civic_int END) as from_left,
                                MAX(CASE WHEN side = 'left' THEN civic_int END) as to_left,
                                MIN(CASE WHEN side = 'right' THEN civic_int END) as from_right,
                                MAX(CASE WHEN side = 'right' THEN civic_int END) as to_right
                            FROM addresses_on_roads
                            GROUP BY road_id
                            HAVING COUNT(*) >= 2
                        )
                        UPDATE yukon_roads r
                        SET 
                            from_left = COALESCE(cr.from_left, r.from_left),
                            to_left = COALESCE(cr.to_left, r.to_left),
                            from_right = COALESCE(cr.from_right, r.from_right),
                            to_right = COALESCE(cr.to_right, r.to_right)
                        FROM computed_ranges cr
                        WHERE r.id = cr.road_id
                    """,
                        (batch_ids,),
                    )  # psycopg2 handles list to array conversion

                    batch_updated = cur.rowcount
                    total_updated += batch_updated
                    conn.commit()

                    print(
                        f"  Batch {batch_index}/{total_batches}: Updated {batch_updated} road segments (Total: {total_updated:,})"
                    )

                except Exception as e:
                    conn.rollback()
                    import traceback

                    print(f"  ⚠ Batch {batch_index}/{total_batches} error: {e}")
                    if batch_index == 1:  # Print full traceback for first error
                        traceback.print_exc()
                    # Continue with next batch
                    continue

            print(
                f"\n✅ Successfully updated {total_updated:,} road segments with computed address ranges"
            )

            # Show some examples
            print("\nExample roads with computed ranges:")
            cur.execute(
                """
                SELECT road_name, community, from_left, to_left, from_right, to_right
                FROM yukon_roads
                WHERE from_left IS NOT NULL OR to_left IS NOT NULL 
                   OR from_right IS NOT NULL OR to_right IS NOT NULL
                ORDER BY road_name
                LIMIT 10
            """
            )

            for row in cur.fetchall():
                road_name, community, fl, tl, fr, tr = row
                print(
                    f"  {road_name}, {community or 'N/A'}: L({fl or 'N/A'}-{tl or 'N/A'}) R({fr or 'N/A'}-{tr or 'N/A'})"
                )

        except Exception as e:
            conn.rollback()
            print(f"\n❌ Error computing address ranges: {e}")
            raise
        finally:
            cur.close()
            conn.close()


if __name__ == "__main__":
    loader = YukonDataLoader()
    loader.load_all()
