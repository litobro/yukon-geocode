"""Database schema setup for Yukon geocoding."""

from yukon_geocode.config import get_db_connection


def setup_database():
    """
    Set up the database schema with PostGIS tables and indexes.
    """
    conn = get_db_connection()
    cur = conn.cursor()

    try:
        print("Setting up database schema...")

        # Enable PostGIS extensions (should already be enabled)
        print("Ensuring PostGIS extensions are enabled...")
        extensions = [
            "postgis",
            "postgis_topology",
            "postgis_tiger_geocoder",
            "address_standardizer",
        ]

        for ext in extensions:
            try:
                cur.execute(f"CREATE EXTENSION IF NOT EXISTS {ext};")
                print(f"  ✓ {ext}")
            except Exception as e:
                print(f"  ⚠ {ext}: {e}")

        conn.commit()

        # Create road network table
        print("\nCreating road network table...")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS yukon_roads (
                id SERIAL PRIMARY KEY,
                road_name VARCHAR(255),
                road_type VARCHAR(50),
                community VARCHAR(100),
                from_left INTEGER,
                to_left INTEGER,
                from_right INTEGER,
                to_right INTEGER,
                geometry GEOMETRY(LINESTRING, 4326),
                original_data JSONB
            );
        """
        )

        # Create civic address points table
        print("Creating civic address points table...")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS yukon_addresses (
                id SERIAL PRIMARY KEY,
                civic_number VARCHAR(20),
                street_name VARCHAR(255),
                street_type VARCHAR(50),
                community VARCHAR(100),
                postal_code VARCHAR(10),
                unit VARCHAR(20),
                full_address TEXT,
                geometry GEOMETRY(POINT, 4326),
                original_data JSONB
            );
        """
        )

        # Create geocoding cache table
        print("Creating geocoding cache table...")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS geocode_cache (
                id SERIAL PRIMARY KEY,
                input_address TEXT UNIQUE,
                standardized_address TEXT,
                latitude DOUBLE PRECISION,
                longitude DOUBLE PRECISION,
                match_type VARCHAR(50),
                confidence DOUBLE PRECISION,
                geometry GEOMETRY(POINT, 4326),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """
        )

        conn.commit()

        # Close transaction for CONCURRENT index creation
        cur.close()
        conn.close()

        # Reopen with autocommit for concurrent index creation
        conn = get_db_connection()
        conn.autocommit = True
        cur = conn.cursor()

        # Create spatial indexes
        print("\nCreating spatial indexes (this may take a few minutes)...")
        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_yukon_roads_geom 
            ON yukon_roads USING GIST(geometry);
        """
        )
        print("  ✓ Roads spatial index")

        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_yukon_addresses_geom 
            ON yukon_addresses USING GIST(geometry);
        """
        )
        print("  ✓ Addresses spatial index")

        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_geocode_cache_geom 
            ON geocode_cache USING GIST(geometry);
        """
        )
        print("  ✓ Cache spatial index")

        # Create text indexes for searching
        print("\nCreating text indexes...")
        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_yukon_roads_name 
            ON yukon_roads(road_name) WHERE road_name IS NOT NULL;
        """
        )
        print("  ✓ Roads name index")

        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_yukon_addresses_street 
            ON yukon_addresses(street_name) WHERE street_name IS NOT NULL;
        """
        )
        print("  ✓ Addresses street name index")

        # Note: Pattern matching index for civic numbers - only create if data exists
        print("\nCreating civic number index (for numeric addresses only)...")
        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_yukon_addresses_civic 
            ON yukon_addresses(civic_number) WHERE civic_number ~ '^[0-9]+$';
        """
        )
        print("  ✓ Civic number index")

        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_yukon_addresses_unit 
            ON yukon_addresses(unit) WHERE unit IS NOT NULL;
        """
        )
        print("  ✓ Unit number index")

        cur.execute(
            """
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_geocode_cache_address 
            ON geocode_cache(input_address);
        """
        )
        print("  ✓ Cache address index")

        conn.commit()
        print("\n✅ Database schema setup complete!")

    except Exception as e:
        conn.rollback()
        print(f"\n❌ Error setting up database: {e}")
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    setup_database()
