"""Command line: `python -m rangescan run` and `python -m rangescan calibrate`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import calibrate, data, pipeline
from .settings import load_defaults


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="rangescan")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="analyse the universe and write results/")
    run_p.add_argument("--universe", type=Path, default=data.DEFAULT_UNIVERSE)
    run_p.add_argument("--prices-dir", type=Path, default=data.DEFAULT_PRICES_DIR)
    run_p.add_argument("--out", type=Path, default=pipeline.DEFAULT_OUT)
    run_p.add_argument("--workers", type=int, default=None)

    cal_p = sub.add_parser("calibrate", help="choose default detection settings")
    cal_p.add_argument("--universe", type=Path, default=data.DEFAULT_UNIVERSE)
    cal_p.add_argument("--prices-dir", type=Path, default=data.DEFAULT_PRICES_DIR)
    cal_p.add_argument("--out", type=Path, default=calibrate.DEFAULT_OUT)
    cal_p.add_argument("--workers", type=int, default=None)

    args = parser.parse_args(argv)
    if args.command == "run":
        summary = pipeline.run(load_defaults(), args.universe, args.prices_dir, args.out, args.workers)
        print(json.dumps({k: summary[k] for k in (
            "universe_size", "processed", "skipped", "ranges_total", "ranges_by_horizon", "return_triggers")}, indent=2))
    else:
        result = calibrate.run(args.out, args.universe, args.prices_dir, workers=args.workers)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
