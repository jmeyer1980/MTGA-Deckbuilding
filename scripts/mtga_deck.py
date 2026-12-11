#!/usr/bin/env python3
"""Unified CLI entrypoint for the MTGA deckbuilding pipeline.

Delegates to the existing single-purpose scripts so one command can run the
full build -> validate -> report workflow instead of invoking each script
separately.

Usage:
    python scripts/mtga_deck.py pool [--report]                 # build/refresh pool.json
    python scripts/mtga_deck.py validate [decks...] [--quiet]   # deck_check.py on decks
    python scripts/mtga_deck.py report [--decks ...] [--json]   # trustworthiness report
    python scripts/mtga_deck.py full [decks...]                 # pool + validate + report
"""
import argparse
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SCRIPTS = {
    "pool": os.path.join(HERE, "pool.py"),
    "deck_check": os.path.join(HERE, "deck_check.py"),
    "report": os.path.join(HERE, "trustworthiness_report.py"),
}


def run(script, extra):
    """Run a sibling script with extra args, returning its exit code.

    The caller's working directory is preserved so relative deck paths,
    globs, and --pool values resolve against where the CLI was invoked,
    not the repository root. Sibling scripts already use absolute paths
    for their default repository resources.
    """
    cmd = [sys.executable, script] + extra
    return subprocess.run(cmd)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    p_pool = sub.add_parser("pool", help="build/refresh pool.json from collection.txt")
    p_pool.add_argument("--report", action="store_true",
                        help="print legality/ban report after building")
    p_pool.add_argument("--reuse", action="store_true",
                        help="report from existing pool.json without re-fetching")

    p_val = sub.add_parser("validate", help="run deck_check.py on one or more decks")
    p_val.add_argument("decks", nargs="+", help="deck file(s) or glob(s)")
    p_val.add_argument("--format", choices=("standard", "standardbrawl", "brawl"),
                       help="format to assume for all decks (default: infer from filename)")
    p_val.add_argument("--quiet", action="store_true", help="one line per deck")

    p_rep = sub.add_parser("report", help="trustworthiness report (collection + decks)")
    p_rep.add_argument("--pool", default=os.path.join(ROOT, "pool.json"),
                       help="path to pool.json")
    p_rep.add_argument("--decks", nargs="+", help="deck glob(s) to validate")
    p_rep.add_argument("--format", choices=("standard", "standardbrawl", "brawl"),
                       help="format to assume for all decks (default: infer from filename)")
    p_rep.add_argument("--json", action="store_true",
                       help="emit machine-readable JSON")

    p_full = sub.add_parser("full", help="pool rebuild -> validate all decks -> trustworthiness report")
    p_full.add_argument("decks", nargs="*", default=["decks/*.txt"],
                        help="deck glob(s) (default: decks/*.txt)")
    p_full.add_argument("--format", choices=("standard", "standardbrawl", "brawl"),
                        help="format to assume for all decks (default: infer from filename)")

    args = ap.parse_args()

    if args.command == "pool":
        extra = []
        if args.report:
            extra.append("--report")
        if args.reuse:
            extra.append("--reuse")
        return run(SCRIPTS["pool"], extra).returncode

    if args.command == "validate":
        extra = []
        if args.format:
            extra += ["--format", args.format]
        if args.quiet:
            extra.append("--quiet")
        return run(SCRIPTS["deck_check"], args.decks + extra).returncode

    if args.command == "report":
        extra = ["--pool", args.pool]
        if args.decks:
            extra += ["--decks"] + args.decks
        if args.format:
            extra += ["--format", args.format]
        if args.json:
            extra.append("--json")
        return run(SCRIPTS["report"], extra).returncode

    if args.command == "full":
        code = run(SCRIPTS["pool"], []).returncode
        if code != 0:
            return code
        decks = args.decks if args.decks else ["decks/*.txt"]
        matched = []
        for g in decks:
            matched.extend(sorted(glob.glob(g)) or [g])
        extra = []
        if args.format:
            extra += ["--format", args.format]
        code = run(SCRIPTS["deck_check"], matched + extra).returncode
        rep_extra = ["--pool", os.path.join(ROOT, "pool.json")]
        if matched:
            rep_extra += ["--decks"] + matched
        if args.format:
            rep_extra += ["--format", args.format]
        report_code = run(SCRIPTS["report"], rep_extra).returncode
        # Preserve nonzero status from deck checks even if the report runs clean.
        return code if code != 0 else report_code

    return 1


if __name__ == "__main__":
    sys.exit(main())
