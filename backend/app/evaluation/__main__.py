"""uv run python -m backend.app.evaluation --performance --output <directory>."""

import argparse
import logging
from pathlib import Path

from backend.app.evaluation.baselines import compare, save
from backend.app.evaluation.reports import write
from backend.app.evaluation.runners import run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".evaluation-results"))
    parser.add_argument("--performance", action="store_true")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--baseline", type=Path, help="Compare a prior compact baseline")
    parser.add_argument("--save-baseline", type=Path, help="Create a new baseline; never overwrite")
    args = parser.parse_args()
    if args.repetitions < 2:
        parser.error("--repetitions must be at least 2 for replay and warm measurements")
    logging.disable(logging.INFO)
    result = run(performance=args.performance, repetitions=args.repetitions)
    if args.baseline:
        result.warnings.extend(compare(result, args.baseline))
    write(result, args.output)
    if args.save_baseline:
        save(result, args.save_baseline)
    print(f"Evaluation {result.version}: {result.summary}; reports: {args.output.resolve()}")
    for failure in result.failures:
        print(f"FAIL {failure}")
    return 1 if result.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
