import argparse
import json
import sys
from pathlib import Path

from prd_reviewer.reviewer import ALL_CRITERIA, format_markdown_report, review_prd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m prd_reviewer",
        description="Review a Markdown PRD across scope, metrics, requirements, clarity, and readiness.",
    )
    parser.add_argument("prd_path", help="Path to the Markdown PRD file to review.")
    parser.add_argument(
        "--criteria",
        nargs="+",
        choices=list(ALL_CRITERIA),
        default=list(ALL_CRITERIA),
        help="Subset of criteria to run (defaults to all 5).",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown).",
    )
    parser.add_argument(
        "--prd-id",
        default=None,
        help="Optional identifier for the PRD (defaults to filename stem).",
    )
    args = parser.parse_args(argv)

    path = Path(args.prd_path)
    if not path.is_file():
        print(f"Error: PRD file not found: {path}", file=sys.stderr)
        return 1

    prd_text = path.read_text(encoding="utf-8")
    prd_id = args.prd_id or path.stem

    review = review_prd(
        prd_text,
        prd_id=prd_id,
        criteria=args.criteria,
        deduplicate_cross_criterion=True,
    )

    if args.format == "json":
        print(json.dumps(review.model_dump(), indent=2))
    else:
        print(format_markdown_report(review))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
