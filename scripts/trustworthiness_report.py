#!/usr/bin/env python3
"""Trustworthiness report for the MTGA deckbuilding pipeline.

Aggregates collection health (pool.json legality/bans) and deck validation
results (deck_check.py) into a single trustworthiness summary: how many decks
are legal and affordable, which failure categories dominate, and what the
collection's banned/rotated exposure looks like.

Usage:
    python scripts/trustworthiness_report.py                          # collection health only
    python scripts/trustworthiness_report.py --decks "decks/*.txt"    # + deck validation
    python scripts/trustworthiness_report.py --decks "decks/*.txt" --json
    python scripts/trustworthiness_report.py --pool pool.json --decks "decks/*.txt"
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
POOL = os.path.join(ROOT, "pool.json")
DECK_CHECK = os.path.join(HERE, "deck_check.py")

# Keywords used to categorise deck_check.py error lines into failure buckets.
# Order matters only for readability; each error line maps to exactly one bucket.
FAILURE_BUCKETS = (
    ("banned", "BANNED in"),
    ("illegal", "Not legal in"),
    ("unresolved", "Unresolved card names"),
    ("wildcard", "Not enough wildcards"),
    ("singleton", "Singleton violation"),
    ("four_of", "More than 4 copies"),
    ("color_identity", "Colour identity"),
    ("commander", "Commander must be"),
    ("construction", ("needs exactly 1 commander", "must be exactly", "has no sideboard")),
)


def _utf8_stdout():
    """Windows consoles default to cp1252 and card text is full of Unicode."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_pool(path=POOL):
    """Load pool.json, return (pool dict, missing list) or (None, []) if absent."""
    if not os.path.exists(path):
        return None, []
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("pool", {}), data.get("missing", [])


def collection_health(pool, missing):
    """Summarise collection legality/ban exposure from pool.json."""
    report = {
        "distinct_cards": len(pool),
        "total_copies": sum(e.get("qty", 0) for e in pool.values()),
        "standard_legal": 0,
        "standard_banned_owned": [],
        "standard_banned_unowned": [],
        "competitive_brawl_banned_owned": [],
        "standard_brawl_banned_owned": [],
    }
    for name, entry in pool.items():
        if entry.get("standard") == "legal":
            report["standard_legal"] += 1
        if entry.get("standard") == "banned":
            (report["standard_banned_owned"] if entry.get("qty", 0) > 0
             else report["standard_banned_unowned"]).append(name)
        if entry.get("competitivebrawl") == "banned" and entry.get("qty", 0) > 0:
            report["competitive_brawl_banned_owned"].append(name)
        if entry.get("standardbrawl") == "banned" and entry.get("qty", 0) > 0:
            report["standard_brawl_banned_owned"].append(name)
    for key in ("standard_banned_owned", "standard_banned_unowned",
                "competitive_brawl_banned_owned", "standard_brawl_banned_owned"):
        report[key].sort()
    return report


def categorize_error(line):
    """Return the failure bucket for a deck_check error line, or None."""
    for bucket, patterns in FAILURE_BUCKETS:
        pats = patterns if isinstance(patterns, tuple) else (patterns,)
        if any(p in line for p in pats):
            return bucket
    return "other"


def _infer_format(path):
    base = os.path.basename(path).lower()
    if base.startswith("brawl"):
        return "brawl"
    if base.startswith("standard60-brawl-"):
        return "standardbrawl"
    return "standard"


def validate_decks(deck_globs, fmt=None, pool_path=POOL):
    """Run deck_check.py --quiet on every deck matching the globs.

    Returns (results, aggregate). results is a list of per-deck dicts;
    aggregate is a Counter tallying failures by bucket plus totals.
    """
    paths = []
    for g in deck_globs:
        paths.extend(sorted(glob.glob(g)) or [g])
    results = []
    aggregate = Counter()
    total = 0
    legal = 0
    wildcard_shortfall = defaultdict(int)
    for p in paths:
        if not os.path.exists(p):
            results.append({"path": p, "ok": False, "error": "missing file"})
            aggregate["missing"] += 1
            total += 1
            continue
        f = fmt or _infer_format(p)
        abs_path = os.path.abspath(p)
        cmd = [
            sys.executable,
            DECK_CHECK,
            abs_path,
            "--format",
            f,
            "--quiet",
            "--pool",
            pool_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
        out = (proc.stdout + proc.stderr).strip()
        ok = proc.returncode == 0
        total += 1
        if ok:
            legal += 1
            results.append({"path": p, "ok": True, "format": f, "output": out})
            continue
        failures = []
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("- "):
                bucket = categorize_error(line[2:])
                failures.append({"bucket": bucket, "message": line[2:]})
                aggregate[bucket] += 1
            m = re.search(r"Not enough wildcards:\s*(.+)", line)
            if m:
                for part in m.group(1).split(","):
                    mm = re.search(r"(\d+) more (\w+)", part.strip())
                    if mm:
                        wildcard_shortfall[mm.group(2)] += int(mm.group(1))
        results.append({"path": p, "ok": False, "format": f,
                        "failures": failures, "output": out})
    aggregate["total"] = total
    aggregate["legal"] = legal
    aggregate["illegal_decks"] = total - legal
    aggregate["wildcard_shortfall"] = dict(wildcard_shortfall)
    return results, aggregate


def main():
    _utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pool", default=POOL, help="path to pool.json")
    ap.add_argument("--decks", nargs="+", help="deck glob(s) to validate")
    ap.add_argument("--format", choices=("standard", "standardbrawl", "brawl"),
                    help="format to assume for all decks (default: infer from filename)")
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = ap.parse_args()

    pool, missing = load_pool(args.pool)
    health = collection_health(pool, missing) if pool is not None else None

    report = {}
    if health is not None:
        report["collection"] = health
    else:
        report["collection"] = {"error": f"pool.json not found at {args.pool}. "
                                         f"Run scripts/pool.py first."}

    if args.decks:
        results, aggregate = validate_decks(args.decks, args.format, args.pool)
        report["decks"] = {
            "total": aggregate["total"],
            "legal": aggregate["legal"],
            "illegal": aggregate["illegal_decks"],
            "failures_by_category": {k: aggregate[k] for k in
                                     ("banned", "illegal", "unresolved", "wildcard",
                                      "singleton", "four_of", "color_identity",
                                      "commander", "construction", "missing", "other")
                                     if aggregate[k]},
            "wildcard_shortfall": aggregate["wildcard_shortfall"],
            "details": results,
        }

    # Derive exit status from report problems, not output format.
    ok = True
    coll = report["collection"]
    if "error" in coll:
        ok = False
    else:
        if coll["standard_banned_owned"]:
            ok = False
        if coll["competitive_brawl_banned_owned"]:
            ok = False
        if coll["standard_brawl_banned_owned"]:
            ok = False
    if args.decks and report["decks"]["illegal"] > 0:
        ok = False

    if args.json:
        print(json.dumps(report, indent=2))
        sys.exit(0 if ok else 1)

    # Human-readable
    print("=" * 68)
    print("TRUSTWORTHINESS REPORT")
    print("=" * 68)
    if "error" in coll:
        print(f"Collection: {coll['error']}")
    else:
        print(f"Distinct cards : {coll['distinct_cards']}")
        print(f"Total copies   : {coll['total_copies']}")
        print(f"Standard legal : {coll['standard_legal']}")
        if coll["standard_banned_owned"]:
            print(f"Standard BANNED owned ({len(coll['standard_banned_owned'])}):")
            for n in coll["standard_banned_owned"]:
                print(f"    ! {n}")
        if coll["competitive_brawl_banned_owned"]:
            print(f"Competitive Brawl BANNED owned ({len(coll['competitive_brawl_banned_owned'])}):")
            for n in coll["competitive_brawl_banned_owned"][:20]:
                print(f"    ! {n}")
        if coll["standard_brawl_banned_owned"]:
            print(f"Standard Brawl BANNED owned ({len(coll['standard_brawl_banned_owned'])}):")
            for n in coll["standard_brawl_banned_owned"]:
                print(f"    ! {n}")
    print()
    if args.decks:
        d = report["decks"]
        print(f"Decks checked          : {d['total']}")
        print(f"Legal & affordable     : {d['legal']}")
        print(f"Illegal / unaffordable : {d['illegal']}")
        if d["failures_by_category"]:
            print("Failures by category:")
            for cat, count in sorted(d["failures_by_category"].items(),
                                     key=lambda x: -x[1]):
                print(f"  {cat:<20} {count}")
        if d["wildcard_shortfall"]:
            print("Wildcard shortfall:")
            for r, n in sorted(d["wildcard_shortfall"].items()):
                print(f"  {r:<10} {n}")
        print()
        if d["illegal"] == 0:
            print("RESULT: all decks legal and affordable")
        else:
            print(f"RESULT: {d['illegal']} deck(s) have problem(s)")
    else:
        print("No decks validated (pass --decks 'decks/*.txt' to include deck checks).")
    print()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
