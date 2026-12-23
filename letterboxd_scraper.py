#!/usr/bin/env python3
"""
Letterboxd Movie Rating Scraper
Extracts average user ratings from Letterboxd for a list of movies.
"""

import csv
import json
import re
import time
from typing import Dict, Optional, Tuple
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup


class LetterboxdScraper:
    def __init__(self, delay: float = 1.0):
        """
        Initialize the scraper.

        Args:
            delay: Delay in seconds between requests to be respectful
        """
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

    def get_rating_from_url(self, url: str) -> Dict[str, any]:
        """
        Extract rating data from a Letterboxd URL.

        Args:
            url: Letterboxd URL (can be boxd.it short URL or full letterboxd.com URL)

        Returns:
            Dictionary with rating data or error information
        """
        try:
            # Add delay to be respectful
            time.sleep(self.delay)

            response = self.session.get(url, allow_redirects=True, timeout=10)
            response.raise_for_status()

            # Get the final URL after redirects
            final_url = response.url

            soup = BeautifulSoup(response.content, 'html.parser')

            # Look for JSON-LD structured data
            json_ld_scripts = soup.find_all('script', type='application/ld+json')

            for script in json_ld_scripts:
                try:
                    # Clean CDATA comments from JSON-LD
                    json_text = script.string.strip()
                    json_text = re.sub(r'/\*\s*<!\[CDATA\[\s*\*/', '', json_text)
                    json_text = re.sub(r'/\*\s*\]\]>\s*\*/', '', json_text)

                    data = json.loads(json_text)

                    # Check if this script contains aggregateRating
                    if isinstance(data, dict) and 'aggregateRating' in data:
                        rating_data = data['aggregateRating']
                        genres = data.get('genre', [])
                        if isinstance(genres, str):
                            genres = [genres]

                        actors = data.get('actor') or data.get('actors') or []
                        if isinstance(actors, dict):
                            actors = [actors]
                        cast = [a['name'] for a in actors if isinstance(a, dict) and a.get('name')]

                        dirs = data.get('director', [])
                        if isinstance(dirs, dict):
                            dirs = [dirs]
                        director = [d['name'] for d in dirs if isinstance(d, dict) and d.get('name')]

                        return {
                            'success': True,
                            'url': final_url,
                            'rating': float(rating_data.get('ratingValue', 0)),
                            'rating_count': int(rating_data.get('ratingCount', 0)),
                            'review_count': int(rating_data.get('reviewCount', 0)),
                            'genres': genres,
                            'cast': cast,
                            'director': director,
                            'error': None
                        }
                except (json.JSONDecodeError, KeyError, ValueError):
                    continue

            # No aggregateRating found — still try to extract metadata from JSON-LD
            genres = []
            cast = []
            director = []
            for script in json_ld_scripts:
                try:
                    json_text = script.string.strip()
                    json_text = re.sub(r'/\*\s*<!\[CDATA\[\s*\*/', '', json_text)
                    json_text = re.sub(r'/\*\s*\]\]>\s*\*/', '', json_text)
                    data = json.loads(json_text)
                    if isinstance(data, dict):
                        if not genres and 'genre' in data:
                            g = data['genre']
                            genres = [g] if isinstance(g, str) else list(g)
                        if not cast and ('actor' in data or 'actors' in data):
                            actors = data.get('actor') or data.get('actors') or []
                            if isinstance(actors, dict):
                                actors = [actors]
                            cast = [a['name'] for a in actors if isinstance(a, dict) and a.get('name')]
                        if not director and 'director' in data:
                            dirs = data['director']
                            if isinstance(dirs, dict):
                                dirs = [dirs]
                            director = [d['name'] for d in dirs if isinstance(d, dict) and d.get('name')]
                        if genres and cast and director:
                            break
                except (json.JSONDecodeError, KeyError, ValueError):
                    continue

            return {
                'success': False,
                'url': final_url,
                'rating': None,
                'rating_count': None,
                'review_count': None,
                'genres': genres,
                'cast': cast,
                'director': director,
                'error': 'Rating data not found in page'
            }

        except requests.exceptions.RequestException as e:
            return {
                'success': False,
                'url': url,
                'rating': None,
                'rating_count': None,
                'review_count': None,
                'genres': [],
                'cast': [],
                'director': [],
                'error': f'Request failed: {str(e)}'
            }

    def search_movie_by_name(self, movie_name: str) -> Optional[str]:
        """
        Search for a movie by name and return the first result URL.

        Args:
            movie_name: Name of the movie to search for

        Returns:
            Letterboxd URL if found, None otherwise
        """
        try:
            # Construct search URL
            search_query = quote(movie_name)
            search_url = f'https://letterboxd.com/search/{search_query}/'

            time.sleep(self.delay)

            response = self.session.get(search_url, timeout=10)
            response.raise_for_status()

            soup = BeautifulSoup(response.content, 'html.parser')

            # Look for first film result
            film_link = soup.find('span', class_='film-title-wrapper')
            if film_link:
                link = film_link.find('a')
                if link and link.get('href'):
                    return f"https://letterboxd.com{link['href']}"

            return None

        except requests.exceptions.RequestException:
            return None

    def get_rating(self, movie_name: str, url: Optional[str] = None) -> Dict[str, any]:
        """
        Get rating for a movie by name or URL.

        Args:
            movie_name: Name of the movie
            url: Optional Letterboxd URL

        Returns:
            Dictionary with rating data
        """
        # If no URL provided, search for it
        if not url or url.strip() == '':
            print(f"  Searching for '{movie_name}'...")
            url = self.search_movie_by_name(movie_name)

            if not url:
                return {
                    'success': False,
                    'url': None,
                    'rating': None,
                    'rating_count': None,
                    'review_count': None,
                    'error': 'Movie not found in search'
                }

        print(f"  Fetching rating from {url}...")
        return self.get_rating_from_url(url)


def process_csv(input_file: str, output_file: str, delay: float = 1.0, limit: Optional[int] = None):
    """
    Process a CSV file of movies and extract ratings.

    Args:
        input_file: Path to input CSV file
        output_file: Path to output CSV file
        delay: Delay between requests in seconds
    """
    scraper = LetterboxdScraper(delay=delay)

    results = []

    # Read input CSV
    with open(input_file, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        movies = list(reader)

    if limit is not None:
        movies = movies[:limit]

    print(f"Processing {len(movies)} movies...\n")

    # Process each movie
    for i, row in enumerate(movies, 1):
        movie_name = row.get('movie_name', '').strip()
        url = row.get('letterboxd_url', '').strip()

        print(f"[{i}/{len(movies)}] {movie_name}")

        if not movie_name:
            print("  Skipping: No movie name provided\n")
            results.append({
                'movie_name': movie_name,
                'input_url': url,
                'letterboxd_url': '',
                'rating': '',
                'rating_count': '',
                'review_count': '',
                'status': 'failed',
                'error_message': 'No movie name provided'
            })
            continue

        # Get rating
        rating_data = scraper.get_rating(movie_name, url)

        # Prepare result
        result = {
            'movie_name': movie_name,
            'input_url': url,
            'letterboxd_url': rating_data['url'] or '',
            'rating': rating_data['rating'] if rating_data['rating'] is not None else '',
            'rating_count': rating_data['rating_count'] if rating_data['rating_count'] is not None else '',
            'review_count': rating_data['review_count'] if rating_data['review_count'] is not None else '',
            'status': 'success' if rating_data['success'] else 'failed',
            'error_message': rating_data['error'] or ''
        }

        results.append(result)

        if rating_data['success']:
            print(f"  OK Rating: {rating_data['rating']}/5 ({rating_data['rating_count']:,} ratings)\n")
        else:
            print(f"  ERROR: {rating_data['error']}\n")

    # Write output CSV
    with open(output_file, 'w', encoding='utf-8', newline='') as f:
        fieldnames = ['movie_name', 'input_url', 'letterboxd_url', 'rating', 'rating_count',
                     'review_count', 'status', 'error_message']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    # Print summary
    successful = sum(1 for r in results if r['status'] == 'success')
    print(f"\n{'='*60}")
    print(f"Complete! {successful}/{len(results)} movies processed successfully")
    print(f"Results saved to: {output_file}")
    print(f"{'='*60}")


if __name__ == '__main__':
    import sys

    if len(sys.argv) < 2:
        print("Usage: python letterboxd_scraper.py <input_csv> [output_csv] [delay] [limit]")
        print("\nExample:")
        print("  python letterboxd_scraper.py movies_input.csv")
        print("  python letterboxd_scraper.py movies_input.csv movies_output.csv 2.0")
        print("  python letterboxd_scraper.py movies_input.csv movies_output.csv 1.0 5")
        print("\nInput CSV format:")
        print("  movie_name,letterboxd_url")
        print('  "Arrival","https://boxd.it/aNGk"')
        print('  "The Matrix",""')
        sys.exit(1)

    input_csv = sys.argv[1]
    output_csv = sys.argv[2] if len(sys.argv) > 2 else 'movies_with_ratings.csv'
    delay = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    limit = int(sys.argv[4]) if len(sys.argv) > 4 else None

    process_csv(input_csv, output_csv, delay, limit)