#!/usr/bin/env python3
"""Scrape a state regulatory body website for PDF documents and download them."""

import argparse
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


def normalize_url(url):
    """Ensure the URL has a scheme."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def is_same_domain(url, base_domain):
    """Check if a URL belongs to the same domain (or subdomain) as the base."""
    parsed = urlparse(url)
    return parsed.netloc == base_domain or parsed.netloc.endswith("." + base_domain)


def is_pdf_url(url):
    """Check if a URL points to a PDF file."""
    parsed = urlparse(url)
    path = parsed.path.lower()
    return path.endswith(".pdf")


def sanitize_filename(name):
    """Remove or replace characters that are unsafe for filenames."""
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = re.sub(r"\s+", "_", name)
    name = name.strip("._")
    return name[:200] if name else "document"


def extract_filename(url, response):
    """Extract a filename from the URL path or Content-Disposition header."""
    content_disp = response.headers.get("Content-Disposition", "")
    if "filename=" in content_disp:
        match = re.search(r'filename="?([^";]+)"?', content_disp)
        if match:
            return sanitize_filename(match.group(1))

    path = urlparse(url).path
    basename = os.path.basename(path)
    if basename.lower().endswith(".pdf"):
        return sanitize_filename(basename)

    return None


def discover_pdfs(start_url, max_depth, session, verbose=False):
    """Crawl the site starting from start_url and return a set of PDF URLs."""
    base_domain = urlparse(start_url).netloc
    visited = set()
    pdf_urls = set()
    queue = [(start_url, 0)]

    while queue:
        current_url, depth = queue.pop(0)

        if current_url in visited:
            continue
        visited.add(current_url)

        if verbose:
            print(f"  Crawling ({depth}/{max_depth}): {current_url}")

        try:
            resp = session.get(current_url, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as e:
            if verbose:
                print(f"    Failed to fetch: {e}")
            continue

        content_type = resp.headers.get("Content-Type", "")
        if "pdf" in content_type.lower() or is_pdf_url(current_url):
            pdf_urls.add(current_url)
            continue

        if "html" not in content_type.lower():
            continue

        soup = BeautifulSoup(resp.text, "html.parser")

        for tag in soup.find_all("a", href=True):
            href = tag["href"].strip()
            if not href or href.startswith(("#", "mailto:", "javascript:", "tel:")):
                continue

            absolute_url = urljoin(current_url, href)
            # Strip fragments
            absolute_url = absolute_url.split("#")[0]

            if not is_same_domain(absolute_url, base_domain):
                continue

            if is_pdf_url(absolute_url):
                pdf_urls.add(absolute_url)
            elif depth < max_depth and absolute_url not in visited:
                queue.append((absolute_url, depth + 1))

    return pdf_urls


def download_pdfs(pdf_urls, output_dir, session, verbose=False):
    """Download all discovered PDFs into output_dir."""
    os.makedirs(output_dir, exist_ok=True)
    used_names = set()
    downloaded = 0

    for url in sorted(pdf_urls):
        if verbose:
            print(f"  Downloading: {url}")

        try:
            resp = session.get(url, timeout=60, stream=True)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"  Failed to download {url}: {e}")
            continue

        filename = extract_filename(url, resp)
        if not filename:
            filename = f"document_{downloaded + 1}.pdf"

        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"

        # Avoid collisions
        base, ext = os.path.splitext(filename)
        candidate = filename
        counter = 1
        while candidate.lower() in used_names:
            candidate = f"{base}_{counter}{ext}"
            counter += 1
        used_names.add(candidate.lower())
        filename = candidate

        filepath = os.path.join(output_dir, filename)
        with open(filepath, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)

        downloaded += 1
        if verbose:
            print(f"    Saved: {filename}")

        # Be polite to the server
        time.sleep(0.5)

    return downloaded


def main():
    parser = argparse.ArgumentParser(
        description="Scrape a state regulatory body website for regulation PDFs."
    )
    parser.add_argument("url", help="Root URL of the state regulatory body website")
    parser.add_argument(
        "-o",
        "--output",
        default="downloaded_regulations",
        help="Output directory for downloaded PDFs (default: downloaded_regulations)",
    )
    parser.add_argument(
        "-d",
        "--depth",
        type=int,
        default=2,
        help="Maximum crawl depth for subpages (default: 2)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable verbose output"
    )
    parser.add_argument(
        "--user-agent",
        default="StateRegulationScraper/1.0",
        help="Custom User-Agent string",
    )

    args = parser.parse_args()
    start_url = normalize_url(args.url)

    print(f"Starting scrape of: {start_url}")
    print(f"Max crawl depth: {args.depth}")
    print(f"Output directory: {args.output}")

    session = requests.Session()
    session.headers.update({"User-Agent": args.user_agent})

    print("\nPhase 1: Discovering PDF links...")
    pdf_urls = discover_pdfs(start_url, args.depth, session, verbose=args.verbose)

    if not pdf_urls:
        print("No PDFs found.")
        sys.exit(0)

    print(f"\nFound {len(pdf_urls)} PDF(s).")
    print("\nPhase 2: Downloading PDFs...")
    count = download_pdfs(pdf_urls, args.output, session, verbose=args.verbose)

    print(f"\nDone. Downloaded {count} PDF(s) to '{args.output}'.")


if __name__ == "__main__":
    main()
