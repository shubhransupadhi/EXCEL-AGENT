"""Command-line entry point for the AI Spreadsheet Copilot.

Usage:
    python main.py "path/to/file.xlsx" "your question"

Options:
    --sheet NAME     Analyse a specific sheet (default: the first sheet)
    --inplace        Add the AI_Analysis sheet into the ORIGINAL file
    --output PATH    Write the results to a specific .xlsx path

Examples:
    python main.py data.xlsx "Top 10 transaction types"
    python main.py data.xlsx "Find TalentBeat_1939"
    python main.py data.xlsx "Show average amount by card type"
"""

from __future__ import annotations

import argparse
import sys

from copilot.app import format_console, run


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Generic AI Spreadsheet Copilot for .xlsx files."
    )
    parser.add_argument("file", help="Path to the .xlsx spreadsheet")
    parser.add_argument("question", help="Your natural-language question")
    parser.add_argument("--sheet", default=None, help="Sheet name to analyse")
    parser.add_argument(
        "--inplace",
        action="store_true",
        help="Add AI_Analysis into the original file (default writes a new file)",
    )
    parser.add_argument("--output", default=None, help="Custom output .xlsx path")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    try:
        result = run(
            args.file,
            args.question,
            sheet=args.sheet,
            inplace=args.inplace,
            output=args.output,
        )
    except FileNotFoundError:
        print(f"Error: file not found: {args.file}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - surface a clean message to the user
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(format_console(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
