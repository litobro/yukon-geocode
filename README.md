# Yukon Geocode

A Python library for geocoding and address interpolation for Yukon Territory addresses using official GeoYukon data and PostGIS.

## Features

- **Geocode Yukon addresses** using official GeoYukon datasets
- **Address interpolation** along road segments for addresses not in the civic address database
- **Multiple matching strategies**: exact, interpolated, and fuzzy matching
- **Built-in caching** to speed up repeated geocoding requests
- **PostGIS integration** with spatial indexing for fast queries
- **CLI and Python API** for flexible usage
- **Batch processing** for geocoding multiple addresses at once

## Data Sources

This project uses official open data from the Government of Yukon:

- **Yukon Road Network**: Road segments with address ranges for interpolation
  - Source: https://map-data.service.yukon.ca/GeoYukon/Transportation/Yukon_Road_Network/
  
- **Civic Address Points**: Known civic addresses with precise coordinates
  - Source: https://map-data.service.yukon.ca/GeoYukon/People_and_Structures/Civic_Address_Point/

## Prerequisites

- Python 3.9 or higher
- PostgreSQL database with PostGIS extensions (Supabase or self-hosted)
- The following PostgreSQL extensions enabled:
  - `postgis`
  - `postgis_topology`
  - `postgis_tiger_geocoder`
  - `address_standardizer`

## Installation

1. **Clone or download this repository**

2. **Install the package**:

```bash
# Option 1: Install in development mode (recommended for development)
pip install -e .

# Option 2: Install dependencies only
pip install -r requirements.txt
```

3. **Set up your environment variables**:

Create a `.env` file in the project root with your Supabase database URL:

```env
DATABASE_URL=postgresql://user:password@host:port/database
```

## Quick Start

### 1. Set up the database

First, create the necessary tables and indexes:

```bash
yukon-geocode setup
```

Or in Python:

```python
from yukon_geocode import setup_database
setup_database()
```

### 2. Load GeoYukon data

Download and import the official Yukon road network and civic address data:

```bash
yukon-geocode load-data
```

Or in Python:

```python
from yukon_geocode import YukonDataLoader

loader = YukonDataLoader()
loader.load_all()
```

**Note**: The data download may take several minutes depending on your connection speed. The shapefiles will be downloaded to a `./data` directory.

### 3. Geocode addresses

**Command line**:

```bash
# Single address
yukon-geocode geocode "123 Main Street, Whitehorse"

# Batch geocoding from a file
yukon-geocode batch addresses.txt -o results.json

# CSV output
yukon-geocode batch addresses.txt -o results.csv --format csv
```

**Python API**:

```python
from yukon_geocode import YukonGeocoder

# Initialize geocoder
geocoder = YukonGeocoder()

# Geocode a single address
result = geocoder.geocode("123 Main Street, Whitehorse")

print(f"Latitude: {result['latitude']}")
print(f"Longitude: {result['longitude']}")
print(f"Match type: {result['match_type']}")
print(f"Confidence: {result['confidence']}")

# Batch geocoding
addresses = [
    "1308 Grove St, Whitehorse",
    "905 Alaska Hwy, Whitehorse",
    "602 Hyland Ave, Watson Lake"
]

results = geocoder.geocode_batch(addresses)
for r in results:
    print(f"{r['input_address']} -> {r['latitude']}, {r['longitude']}")
```

## Geocoding Strategies

The geocoder uses multiple strategies in order of preference:

1. **Exact Match**: Looks for an exact match in the civic address points database
   - Highest confidence (1.0)
   - Returns precise coordinates from official data

2. **Address Interpolation**: Interpolates position along a road segment
   - Used when the civic number falls within a road's address range
   - Confidence: 0.8
   - Estimates location based on position between from/to addresses

3. **Fuzzy Match**: Uses string similarity matching on street names
   - Lowest confidence (0.6)
   - Fallback when exact and interpolation fail

## CLI Reference

### Commands

- `yukon-geocode setup` - Set up database schema
- `yukon-geocode load-data` - Download and load GeoYukon data
- `yukon-geocode geocode ADDRESS` - Geocode a single address
- `yukon-geocode batch INPUT_FILE` - Batch geocode from file
- `yukon-geocode stats` - Show database statistics

### Options

- `--format {text,json,csv}` - Output format
- `--no-cache` - Disable geocoding cache
- `-o, --output FILE` - Output file for batch geocoding
- `--data-dir DIR` - Directory for downloaded data (default: ./data)

## Python API Reference

### YukonGeocoder

```python
from yukon_geocode import YukonGeocoder

geocoder = YukonGeocoder()
```

**Methods**:

- `geocode(address: str, use_cache: bool = True) -> Dict`
  - Geocode a single address
  - Returns dict with keys: `input_address`, `matched_address`, `latitude`, `longitude`, `community`, `match_type`, `confidence`

- `geocode_batch(addresses: List[str], use_cache: bool = True) -> List[Dict]`
  - Geocode multiple addresses
  - Returns list of geocoding results

- `parse_address(address: str) -> Dict[str, str]`
  - Parse an address into components
  - Returns dict with: `civic_number`, `street_name`, `street_type`, `community`, `original`

### YukonDataLoader

```python
from yukon_geocode import YukonDataLoader

loader = YukonDataLoader(data_dir="./data")
```

**Methods**:

- `load_all()` - Download and load all GeoYukon data
- `load_roads(shapefile_path=None)` - Load road network data
- `load_addresses(shapefile_path=None)` - Load civic address points

## Examples

See the `examples/` directory for detailed usage examples:

- `basic_usage.py` - Basic geocoding examples
- `csv_geocoding.py` - Geocoding from CSV files

## Database Schema

The project creates three main tables:

### yukon_roads
Stores road network segments with address ranges for interpolation.

### yukon_addresses
Stores civic address points with precise coordinates.

### geocode_cache
Caches geocoding results for faster repeated lookups.

All tables include PostGIS geometry columns and spatial indexes for efficient querying.

## Troubleshooting

### Data Download Issues

If automatic download fails, manually download the shapefiles:

1. Visit the data source URLs listed above
2. Download the ZIP files
3. Extract to `./data/road_network/` and `./data/civic_addresses/`
4. Run `yukon-geocode load-data` again

### No Matches Found

- Ensure data has been loaded: `yukon-geocode stats`
- Check address format (e.g., "123 Main Street, Whitehorse")
- Try different address variations
- Community names are important for disambiguation

### Database Connection Issues

- Verify your `DATABASE_URL` in `.env`
- Ensure PostGIS extensions are enabled
- Check database permissions

## Development

To contribute or modify the project:

```bash
# Install development dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Format code
black src/

# Lint code
ruff check src/
```

## License

MIT License - see LICENSE file for details

## Acknowledgments

- Data provided by the Government of Yukon (Open Government Licence – Yukon)
- Built with PostGIS, GeoPandas, and other open-source tools

## Support

For issues or questions:
- Check existing GitHub issues
- Create a new issue with details about your problem
- Include example addresses and error messages
