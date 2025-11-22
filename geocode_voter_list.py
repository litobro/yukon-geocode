#!/usr/bin/env python3
"""Geocode voter list addresses and generate summary report."""

import csv
import json
import random
import sys
import threading
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from yukon_geocode import YukonGeocoder


def clear_lines(n):
    """Clear n lines from terminal."""
    for _ in range(n):
        sys.stdout.write('\033[F\033[K')


def print_progress(i, total, stats, recent_results, sample_mode=False):
    """Print live progress with statistics and recent geocodes."""
    geocodable = i - stats.get('skipped_no_address', 0)
    successful = stats.get('exact', 0) + stats.get('interpolated', 0) + stats.get('nearest', 0) + stats.get('fuzzy', 0)
    
    # Header
    print(f"\n{'='*80}")
    print(f"GEOCODING PROGRESS {'(SAMPLE)' if sample_mode else ''}")
    print(f"{'='*80}")
    
    # Progress bar
    progress = i / total
    bar_length = 50
    filled = int(bar_length * progress)
    bar = '█' * filled + '░' * (bar_length - filled)
    print(f"Progress: [{bar}] {i}/{total} ({progress*100:.1f}%)")
    
    # Statistics
    print(f"\nStatistics:")
    print(f"  ✓ Exact:        {stats.get('exact', 0):6,}")
    print(f"  ~ Interpolated: {stats.get('interpolated', 0):6,}")
    print(f"  ≈ Nearest:      {stats.get('nearest', 0):6,}")
    print(f"  ? Fuzzy:        {stats.get('fuzzy', 0):6,}")
    print(f"  ✗ Not found:    {stats.get('not_found', 0):6,}")
    
    if geocodable > 0:
        print(f"  Success rate:   {successful}/{geocodable} ({successful/geocodable*100:.1f}%)")
    
    # Recent geocodes (last 5)
    print(f"\nRecent Geocodes:")
    print(f"{'Input Address':<40} {'Match Type':<12} {'Matched Address':<30}")
    print(f"{'-'*80}")
    for result in recent_results:
        input_addr = (result.get('input_geocode_address') or '')[:38]
        match_type = (result.get('match_type') or 'unknown')[:10]
        matched_addr = (result.get('geocoded_address') or 'N/A')[:28]
        
        # Color code by match type
        if match_type == 'exact':
            match_display = f"\033[92m{match_type}\033[0m"  # Green
        elif match_type == 'interpolated':
            match_display = f"\033[93m{match_type}\033[0m"  # Yellow
        elif match_type == 'nearest':
            match_display = f"\033[96m{match_type}\033[0m"  # Cyan
        elif match_type == 'fuzzy':
            match_display = f"\033[94m{match_type}\033[0m"  # Blue
        else:
            match_display = f"\033[91m{match_type}\033[0m"  # Red
        
        print(f"{input_addr:<40} {match_display:<20} {matched_addr:<30}")
    
    print(f"{'='*80}\n")


if __name__ == "__main__":
    import sys
    
    input_file = "data/voter_list/ElectorExtract_2025-Nov-03_20251103_220932.csv"
    output_file = "data/voter_list/geocoded_voters.csv"
    
    # Check for sample mode argument
    sample_mode = False
    sample_size = 100
    num_threads = 3  # Default number of worker threads
    
    if len(sys.argv) > 1:
        if sys.argv[1] == '--sample' or sys.argv[1] == '-s':
            sample_mode = True
            if len(sys.argv) > 2:
                try:
                    sample_size = int(sys.argv[2])
                except ValueError:
                    print(f"Invalid sample size: {sys.argv[2]}, using default 100")
            print(f"\n*** SAMPLE MODE: Processing only {sample_size} addresses ***\n")
        elif sys.argv[1] == '--threads' or sys.argv[1] == '-t':
            if len(sys.argv) > 2:
                try:
                    num_threads = int(sys.argv[2])
                    num_threads = max(1, min(num_threads, 8))  # Clamp to 1-8
                except ValueError:
                    print(f"Invalid thread count: {sys.argv[2]}, using default 3")
        elif sys.argv[1] == '--help' or sys.argv[1] == '-h':
            print("Usage: python geocode_voter_list.py [OPTIONS]")
            print("\nOptions:")
            print("  --sample, -s [N]    Process only first N addresses (default: 100)")
            print("  --threads, -t [N]   Number of worker threads (default: 3, max: 8)")
            print("  --help, -h          Show this help message")
            print("\nExamples:")
            print("  python geocode_voter_list.py                    # Process all addresses")
            print("  python geocode_voter_list.py --sample           # Process 100 addresses")
            print("  python geocode_voter_list.py -s 50              # Process 50 addresses")
            print("  python geocode_voter_list.py --threads 4        # Use 4 worker threads")
            print("  python geocode_voter_list.py -s 100 -t 4        # Sample mode with 4 threads")
            sys.exit(0)
    
    # Check for threads option in any position
    for i, arg in enumerate(sys.argv):
        if arg in ['--threads', '-t'] and i + 1 < len(sys.argv):
            try:
                num_threads = int(sys.argv[i + 1])
                num_threads = max(1, min(num_threads, 8))
            except ValueError:
                pass
    
    # Read and optionally limit the input
    geocoder = YukonGeocoder()
    
    print("Reading voter list...")
    with open(input_file, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    
    # Apply sample limit if requested (random selection)
    if sample_mode:
        random.seed(42)  # For reproducibility
        rows = random.sample(rows, min(sample_size, len(rows)))
        output_file = output_file.replace('.csv', f'_sample_{len(rows)}.csv')
    
    print(f"Processing {len(rows)} voters with {num_threads} worker threads\n")
    
    # Track statistics with thread safety
    stats = Counter()
    stats_lock = threading.Lock()
    results = []
    results_lock = threading.Lock()
    recent_results = deque(maxlen=5)
    recent_lock = threading.Lock()
    lines_printed = 0
    processed_count = 0
    count_lock = threading.Lock()
    
    def geocode_row(row_data):
        """Geocode a single row - runs in worker thread."""
        idx, row = row_data
        
        # Each thread gets its own geocoder instance (with its own DB connection)
        geocoder = YukonGeocoder()
        
        try:
            # Build address from components
            property_addr = row.get('Property Address', '').strip()
            
            # Skip if property address is just a community name (no street indicators)
            has_street = any(x in property_addr.upper() for x in [
                ' ST', ' STREET', ' RD', ' ROAD', ' AVE', ' AVENUE', 
                ' DR', ' DRIVE', ' LANE', ' LN', ' PL', ' PLACE', 
                ' WAY', ' BLVD', ' BOULEVARD', ' CRES', ' CRESCENT', 
                ' CT', ' COURT', ' CRT', ' CIRCLE', ' CIR', 
                ' TRAIL', ' HWY', ' HIGHWAY'
            ])
            
            # Skip if address starts with "0 " (no civic number assigned)
            if property_addr.startswith('0 '):
                result = {
                    **row,
                    'geocoded_address': '',
                    'latitude': '',
                    'longitude': '',
                    'match_type': 'no_civic_number',
                    'confidence': '0.0'
                }
                with stats_lock:
                    stats['skipped_no_address'] += 1
                return idx, result
            
            # Skip if it's just a community name (no street address)
            if not has_street:
                result = {
                    **row,
                    'geocoded_address': '',
                    'latitude': '',
                    'longitude': '',
                    'match_type': 'no_street_address',
                    'confidence': '0.0'
                }
                with stats_lock:
                    stats['skipped_no_address'] += 1
                return idx, result
            
            # Use property address for geocoding (this is the physical location)
            # Append city if available and not already in address
            city = row.get('City', '').strip()
            if city and city.lower() not in property_addr.lower():
                address = f"{property_addr}, {city}"
            else:
                address = property_addr
            
            # Geocode
            geocode_result = geocoder.geocode(address)
            
            # Track statistics
            match_type = geocode_result.get('match_type', 'not_found')
            with stats_lock:
                stats[match_type] += 1
            
            # Combine original row with geocode results
            result = {
                **row,
                'input_geocode_address': address,
                'geocoded_address': geocode_result.get('matched_address', ''),
                'latitude': geocode_result.get('latitude', ''),
                'longitude': geocode_result.get('longitude', ''),
                'match_type': match_type,
                'confidence': geocode_result.get('confidence', 0.0)
            }
            return idx, result
            
        except Exception as e:
            print(f"  Error geocoding row {idx}: {e}")
            with stats_lock:
                stats['error'] += 1
            result = {
                **row,
                'input_geocode_address': property_addr,
                'geocoded_address': '',
                'latitude': '',
                'longitude': '',
                'match_type': 'error',
                'confidence': '0.0'
            }
            return idx, result
        finally:
            # Clean up the geocoder connection
            if hasattr(geocoder, 'conn') and geocoder.conn:
                geocoder.conn.close()
    
    # Process rows with thread pool
    with ThreadPoolExecutor(max_workers=num_threads) as executor:
        # Submit all jobs
        futures = {executor.submit(geocode_row, (i, row)): i for i, row in enumerate(rows)}
        
        # Process results as they complete
        for future in as_completed(futures):
            idx, result = future.result()
            
            # Store result in correct position
            with results_lock:
                if len(results) <= idx:
                    results.extend([None] * (idx - len(results) + 1))
                results[idx] = result
            
            # Update recent results
            with recent_lock:
                recent_results.append(result)
            
            # Update progress
            with count_lock:
                processed_count += 1
                current_count = processed_count
            
            # Update display every 10 addresses (or every address in small samples)
            if current_count % (1 if len(rows) <= 20 else 10) == 0 or current_count == len(rows):
                if lines_printed > 0:
                    clear_lines(lines_printed)
                # Make a thread-safe copy of stats for display
                with stats_lock:
                    stats_copy = dict(stats)
                with recent_lock:
                    recent_copy = list(recent_results)
                print_progress(current_count, len(rows), stats_copy, recent_copy, sample_mode)
                lines_printed = 19  # Number of lines in progress display
    
    # Final display
    if lines_printed > 0:
        clear_lines(lines_printed)
    
    # Get final stats copy
    with stats_lock:
        final_stats = dict(stats)
    
    # Write output
    print(f"\nWriting results to {output_file}...")
    if results:
        # Get all unique fieldnames from all results
        all_fieldnames = set()
        for result in results:
            all_fieldnames.update(result.keys())
        fieldnames = sorted(all_fieldnames)
        
        with open(output_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(results)
    
    # Print summary
    print("\n" + "=" * 60)
    print("GEOCODING SUMMARY" + (" (SAMPLE)" if sample_mode else ""))
    print("=" * 60)
    print(f"Total addresses: {len(rows)}")
    print()
    
    # Calculate percentages
    exact_count = final_stats.get('exact', 0)
    interpolated_count = final_stats.get('interpolated', 0)
    nearest_count = final_stats.get('nearest', 0)
    fuzzy_count = final_stats.get('fuzzy', 0)
    not_found_count = final_stats.get('not_found', 0)
    skipped_po_box = final_stats.get('skipped_po_box', 0)
    skipped_no_address = final_stats.get('skipped_no_address', 0)
    error_count = final_stats.get('error', 0)
    
    geocodable = len(rows) - skipped_po_box - skipped_no_address
    successful = exact_count + interpolated_count + nearest_count + fuzzy_count
    
    print("Match Results:")
    print(f"  ✓ Exact matches:      {exact_count:6,} ({exact_count/geocodable*100:5.1f}%)" if geocodable > 0 else "  ✓ Exact matches:      0")
    print(f"  ~ Interpolated:       {interpolated_count:6,} ({interpolated_count/geocodable*100:5.1f}%)" if geocodable > 0 else "  ~ Interpolated:       0")
    print(f"  ≈ Nearest:            {nearest_count:6,} ({nearest_count/geocodable*100:5.1f}%)" if geocodable > 0 else "  ≈ Nearest:            0")
    print(f"  ? Fuzzy matches:      {fuzzy_count:6,} ({fuzzy_count/geocodable*100:5.1f}%)" if geocodable > 0 else "  ? Fuzzy matches:      0")
    print(f"  ✗ Not found:          {not_found_count:6,} ({not_found_count/geocodable*100:5.1f}%)" if geocodable > 0 else "  ✗ Not found:          0")
    print()
    print("Skipped:")
    print(f"  • PO Box/GD:          {skipped_po_box:6,}")
    print(f"  • No address:         {skipped_no_address:6,}")
    if error_count > 0:
        print(f"  • Errors:             {error_count:6,}")
    print()
    print(f"Successfully geocoded: {successful:6,} / {geocodable:,} ({successful/geocodable*100:5.1f}%)" if geocodable > 0 else "Successfully geocoded: 0 / 0")
    print("=" * 60)
    
    # Save detailed statistics
    stats_file = output_file.replace('.csv', '_stats.json')
    with open(stats_file, 'w') as f:
        json.dump({
            'sample_mode': sample_mode,
            'sample_size': len(rows) if sample_mode else None,
            'total': len(rows),
            'geocodable': geocodable,
            'exact': exact_count,
            'interpolated': interpolated_count,
            'nearest': nearest_count,
            'fuzzy': fuzzy_count,
            'not_found': not_found_count,
            'skipped_po_box': skipped_po_box,
            'skipped_no_address': skipped_no_address,
            'error': error_count,
            'success_rate': successful/geocodable*100 if geocodable > 0 else 0
        }, f, indent=2)
    
    print(f"\nDetailed statistics saved to {stats_file}")
    print(f"Results saved to {output_file}")

