"""Command-line interface for Yukon geocoding."""

import click
import json

from yukon_geocode import YukonGeocoder, YukonDataLoader, setup_database


@click.group()
def main():
    """Yukon Geocode - Address geocoding and interpolation for Yukon Territory."""
    pass


@main.command()
def setup():
    """Set up the database schema."""
    click.echo("Setting up database schema...")
    try:
        setup_database()
        click.echo("✅ Database setup complete!")
    except Exception as e:
        click.echo(f"❌ Error: {e}", err=True)
        raise click.Abort()


@main.command()
@click.option("--data-dir", default="./data", help="Directory to store downloaded data")
def load_data(data_dir):
    """Download and load GeoYukon data into the database."""
    click.echo("Loading GeoYukon data...")
    try:
        loader = YukonDataLoader(data_dir=data_dir)
        loader.load_all()
        click.echo("✅ Data loading complete!")
    except Exception as e:
        click.echo(f"❌ Error: {e}", err=True)
        raise click.Abort()


@main.command()
@click.argument("address")
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["text", "json"]),
    default="text",
    help="Output format",
)
@click.option("--no-cache", is_flag=True, help="Disable geocoding cache")
def geocode(address, output_format, no_cache):
    """Geocode a single address."""
    try:
        geocoder = YukonGeocoder()
        result = geocoder.geocode(address, use_cache=not no_cache)

        if output_format == "json":
            click.echo(json.dumps(result, indent=2))
        else:
            click.echo(f"\n{'='*60}")
            click.echo(f"Input Address: {result['input_address']}")
            click.echo(f"{'='*60}")

            if result["latitude"] is not None:
                click.echo(f"Matched Address: {result['matched_address']}")
                click.echo(f"Latitude:        {result['latitude']:.6f}")
                click.echo(f"Longitude:       {result['longitude']:.6f}")
                if result.get("community"):
                    click.echo(f"Community:       {result['community']}")
                click.echo(f"Match Type:      {result['match_type']}")
                click.echo(f"Confidence:      {result['confidence']:.2f}")
            else:
                click.echo("❌ Address not found")

            click.echo(f"{'='*60}\n")

    except Exception as e:
        click.echo(f"❌ Error: {e}", err=True)
        raise click.Abort()


@main.command()
@click.argument("input_file", type=click.File("r"))
@click.option("--output", "-o", type=click.File("w"), help="Output file (default: stdout)")
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["json", "csv"]),
    default="json",
    help="Output format",
)
@click.option("--no-cache", is_flag=True, help="Disable geocoding cache")
def batch(input_file, output, output_format, no_cache):
    """Geocode addresses from a file (one address per line)."""
    try:
        geocoder = YukonGeocoder()

        # Read addresses
        addresses = [line.strip() for line in input_file if line.strip()]
        click.echo(f"Geocoding {len(addresses)} addresses...")

        # Geocode
        results = geocoder.geocode_batch(addresses, use_cache=not no_cache)

        # Output results
        if output_format == "json":
            output_text = json.dumps(results, indent=2)
        else:  # CSV
            headers = [
                "input_address",
                "matched_address",
                "latitude",
                "longitude",
                "community",
                "match_type",
                "confidence",
            ]
            rows = [[r[h] for h in headers] for r in results]

            # Create CSV
            csv_lines = [",".join(headers)]
            for row in rows:
                csv_lines.append(",".join([f'"{str(v)}"' if v is not None else '""' for v in row]))
            output_text = "\n".join(csv_lines)

        if output:
            output.write(output_text)
            click.echo(f"✅ Results written to {output.name}")
        else:
            click.echo(output_text)

    except Exception as e:
        click.echo(f"❌ Error: {e}", err=True)
        raise click.Abort()


@main.command()
def stats():
    """Show database statistics."""
    try:
        from yukon_geocode.config import get_db_connection

        conn = get_db_connection()
        cur = conn.cursor()

        # Get counts
        cur.execute("SELECT COUNT(*) FROM yukon_roads")
        road_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM yukon_addresses")
        address_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM geocode_cache")
        cache_count = cur.fetchone()[0]

        # Get communities
        cur.execute(
            "SELECT DISTINCT community FROM yukon_addresses WHERE community IS NOT NULL ORDER BY community"
        )
        communities = [row[0] for row in cur.fetchall()]

        cur.close()
        conn.close()

        click.echo(f"\n{'='*60}")
        click.echo("Database Statistics")
        click.echo(f"{'='*60}")
        click.echo(f"Road Segments:    {road_count:,}")
        click.echo(f"Address Points:   {address_count:,}")
        click.echo(f"Cached Geocodes:  {cache_count:,}")
        click.echo(f"\nCommunities ({len(communities)}):")
        for community in communities:
            click.echo(f"  • {community}")
        click.echo(f"{'='*60}\n")

    except Exception as e:
        click.echo(f"❌ Error: {e}", err=True)
        raise click.Abort()


if __name__ == "__main__":
    main()
