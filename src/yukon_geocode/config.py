"""Configuration and database connection utilities."""

import os
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import RealDictCursor

# Load environment variables
load_dotenv()


def get_db_connection():
    """
    Create and return a database connection.

    Returns:
        psycopg2.connection: Database connection object
    """
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL not found in environment variables")

    return psycopg2.connect(database_url)


def get_db_cursor(connection=None, dict_cursor=True):
    """
    Get a database cursor.

    Args:
        connection: Existing connection or None to create a new one
        dict_cursor: If True, return a RealDictCursor

    Returns:
        Cursor object
    """
    if connection is None:
        connection = get_db_connection()

    if dict_cursor:
        return connection.cursor(cursor_factory=RealDictCursor)
    return connection.cursor()


# GeoYukon data URLs
ROAD_NETWORK_URL = "https://map-data.service.yukon.ca/GeoYukon/Transportation/Yukon_Road_Network/"
CIVIC_ADDRESS_URL = (
    "https://map-data.service.yukon.ca/GeoYukon/People_and_Structures/Civic_Address_Point/"
)
