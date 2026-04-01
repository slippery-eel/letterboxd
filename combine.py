#!/usr/bin/env python3
"""
Combines movies_input.csv (your ratings) with movies_with_ratings.csv
(Letterboxd average ratings) into a single file, joined on the boxd.it URL.
"""

import csv
import sys


def combine(input_file: str, scraped_file: str, output_file: str):
    # Load scraped data keyed by input_url (boxd.it URL)
    scraped = {}
    with open(scraped_file, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            scraped[row["input_url"]] = row

    fieldnames = [
        "movie_name",
        "input_url",
        "letterboxd_url",
        "my_rating",
        "average_rating",
        "rating_difference",
        "total_rating_count",
        "total_review_count",
        "status",
        "error_message",
    ]

    rows_written = 0
    with open(input_file, encoding="utf-8") as f_in, \
         open(output_file, "w", encoding="utf-8", newline="") as f_out:

        writer = csv.DictWriter(f_out, fieldnames=fieldnames)
        writer.writeheader()

        for row in csv.DictReader(f_in):
            url = row["letterboxd_url"]
            my_rating_str = row.get("my_rating", "")
            s = scraped.get(url, {})

            avg_rating_str = s.get("rating", "")

            # Compute difference only when both values are present
            rating_diff = ""
            if my_rating_str and avg_rating_str:
                try:
                    rating_diff = round(float(my_rating_str) - float(avg_rating_str), 2)
                except ValueError:
                    pass

            writer.writerow({
                "movie_name": row["movie_name"],
                "input_url": url,
                "letterboxd_url": s.get("letterboxd_url", ""),
                "my_rating": my_rating_str,
                "average_rating": avg_rating_str,
                "rating_difference": rating_diff,
                "total_rating_count": s.get("rating_count", ""),
                "total_review_count": s.get("review_count", ""),
                "status": s.get("status", "not_scraped"),
                "error_message": s.get("error_message", ""),
            })
            rows_written += 1

    print(f"Combined {rows_written} movies -> {output_file}")


if __name__ == "__main__":
    input_csv   = sys.argv[1] if len(sys.argv) > 1 else "movies_input.csv"
    scraped_csv = sys.argv[2] if len(sys.argv) > 2 else "movies_with_ratings.csv"
    output_csv  = sys.argv[3] if len(sys.argv) > 3 else "movies_combined.csv"

    combine(input_csv, scraped_csv, output_csv)
