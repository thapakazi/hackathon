"""CLI entry point for running research queries."""
import argparse
import asyncio
import logging
import sys

from src.main import run_research

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")


def main():
    parser = argparse.ArgumentParser(description="Web Research Agent")
    parser.add_argument("url", nargs="?", default=None, help="URL to research (optional if Bright Data SERP configured)")
    parser.add_argument(
        "-q", "--question",
        default="What is this company's core product and who is their target audience?",
        help="Research question",
    )
    args = parser.parse_args()

    urls = [args.url] if args.url else None
    results = asyncio.run(run_research(args.question, urls))
    for r in results:
        print(r.model_dump_json(indent=2))
    if not results:
        print("No results returned", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
