# Letterboxd Rating Scraper

Extract average user ratings from Letterboxd for bulk movie lists.

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Input CSV Format

Create a CSV file with the following columns:

| Column | Required | Description |
|--------|----------|-------------|
| `movie_name` | Yes | Name of the movie |
| `letterboxd_url` | No | Letterboxd URL (full or short boxd.it URL) |

**Example (`movies_input.csv`):**
```csv
movie_name,letterboxd_url
Arrival,https://boxd.it/aNGk
The Matrix,
Inception,https://letterboxd.com/film/inception/
```

### Running the Scraper

```bash
# Basic usage (outputs to movies_with_ratings.csv)
python letterboxd_scraper.py movies_input.csv

# Specify output file
python letterboxd_scraper.py movies_input.csv my_output.csv

# Add custom delay between requests (in seconds)
python letterboxd_scraper.py movies_input.csv my_output.csv 2.0
```

### Output CSV Format

The output CSV contains:

| Column | Description |
|--------|-------------|
| `movie_name` | Original movie name |
| `letterboxd_url` | Resolved full Letterboxd URL |
| `rating` | Average rating (out of 5) |
| `rating_count` | Number of ratings |
| `review_count` | Number of reviews |
| `status` | `success` or `failed` |
| `error_message` | Error details if failed |

**Example Output:**
```csv
movie_name,letterboxd_url,rating,rating_count,review_count,status,error_message
Arrival,https://letterboxd.com/film/arrival-2016/,4.13,2091077,260870,success,
The Matrix,https://letterboxd.com/film/the-matrix/,4.32,1500000,100000,success,
```

## Features

- Handles both full and short (boxd.it) URLs
- Automatically searches for movies by name if no URL provided
- Follows redirects automatically
- Respectful scraping with configurable delays
- Detailed error reporting
- Progress tracking during bulk processing

## Notes

- Default delay between requests is 1 second (be respectful to Letterboxd servers)
- For large batches, consider increasing the delay
- Movies not found on Letterboxd will be marked as failed with an error message
