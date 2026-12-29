"""Read-only C3 analysis of recorded paired benchmark trials.

The module imports no lab controller and never executes network commands.
"""
import argparse
import json
import math
import statistics
from pathlib import Path

BACKENDS = ("nft", "ovs")
FAMILIES = ("4", "6")
# (display name, raw field path, scale, unit, direction)
METRICS = (
    ("IPv4 RTT", ("measurements", "4", "rtt_avg_ms"), 1, "ms", "lower"),
    ("IPv6 RTT", ("measurements", "6", "rtt_avg_ms"), 1, "ms", "lower"),
    ("IPv4 throughput", ("measurements", "4", "received_bps"), 1e9, "Gbit/s", "higher"),
    ("IPv6 throughput", ("measurements", "6", "received_bps"), 1e9, "Gbit/s", "higher"),
    ("Add policy API", ("add_policy_api_ms",), 1, "ms", "lower"),
    ("Remove policy API", ("remove_policy_api_ms",), 1, "ms", "lower"),
)
DEFAULT_INPUT = Path(__file__).resolve().parents[1] / "evidence" / "benchmarks" / "raw.json"


def field(record, path):
    """Read a nested field with a useful error for missing evidence."""
    value = record
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise ValueError(f"missing field {'.'.join(path)}")
        value = value[key]
    return value


def number(record, path):
    value = field(record, path)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{'.'.join(path)} must be numeric")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < 0:
        raise ValueError(f"{'.'.join(path)} must be finite and nonnegative")
    return value


def validate_pairs(rows):
    """Reject incomplete/duplicate trials rather than silently bias averages."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty JSON array of benchmark trials")
    pairs = {}
    for row in rows:
        repetition = field(row, ("repetition",))
        backend = field(row, ("backend",))
        order = field(row, ("order",))
        if type(repetition) is not int or repetition < 0:
            raise ValueError("repetition must be a nonnegative integer")
        if backend not in BACKENDS:
            raise ValueError(f"unknown backend: {backend!r}")
        if order not in (list(BACKENDS), list(reversed(BACKENDS))):
            raise ValueError(f"trial {repetition} has invalid backend order")
        pair = pairs.setdefault(repetition, {})
        if backend in pair:
            raise ValueError(f"duplicate {backend} trial for repetition {repetition}")
        for _, path, _, _, _ in METRICS:
            number(row, path)
        for family in FAMILIES:
            for key in ("http80", "http8080_blocked"):
                if type(field(row, ("measurements", family, key))) is not bool:
                    raise ValueError(f"IPv{family} {key} must be a boolean")
        pair[backend] = row

    for repetition, pair in pairs.items():
        if set(pair) != set(BACKENDS):
            raise ValueError(f"repetition {repetition} is missing a backend")
        if pair["nft"]["order"] != pair["ovs"]["order"]:
            raise ValueError(f"repetition {repetition} has inconsistent backend order")
    return [pairs[rep] for rep in sorted(pairs)]


def describe(values):
    """Descriptive statistics; sample spread is undefined for a single trial."""
    return {
        "mean": statistics.mean(values),
        "stdev": statistics.stdev(values) if len(values) > 1 else None,
        "min": min(values),
        "max": max(values),
    }


def compare(rows):
    """Compute per-backend summaries and matched OVS-minus-nft differences."""
    pairs = validate_pairs(rows)
    metrics = []
    for label, path, scale, unit, direction in METRICS:
        a = [number(pair["nft"], path) / scale for pair in pairs]
        b = [number(pair["ovs"], path) / scale for pair in pairs]
        changes = [ovs - nft for nft, ovs in zip(a, b)]
        mean_a = statistics.mean(a)
        mean_b = statistics.mean(b)
        wins = sum((y < x if direction == "lower" else y > x) for x, y in zip(a, b))
        ties = sum(x == y for x, y in zip(a, b))
        metrics.append({
            "metric": label,
            "unit": unit,
            "preferred_direction": direction,
            "nft": describe(a),
            "ovs": describe(b),
            "paired_difference": describe(changes),
            "relative_change_pct": (mean_b - mean_a) / mean_a * 100 if mean_a else None,
            "ovs_better_pairs": wins,
            "nft_better_pairs": len(pairs) - wins - ties,
            "ties": ties,
        })

    checks = {}
    for backend in BACKENDS:
        checks[backend] = {}
        for family in FAMILIES:
            checks[backend]["ipv" + family] = {
                key: sum(pair[backend]["measurements"][family][key] for pair in pairs)
                for key in ("http80", "http8080_blocked")
            }
    first = {backend: sum(pair[backend]["order"][0] == backend for pair in pairs)
             for backend in BACKENDS}
    return {
        "paired_trials": len(pairs),
        "declared_first_backend_counts": first,
        "metrics": metrics,
        "recorded_http_pass_counts": checks,
        "all_recorded_http_checks_pass": all(
            count == len(pairs)
            for families in checks.values()
            for outcomes in families.values()
            for count in outcomes.values()
        ),
    }


def format_number(value, digits=4):
    return "n/a" if value is None else f"{value:.{digits}f}"


def markdown(report):
    lines = [
        "# C3 paired benchmark analysis",
        "",
        f"Recorded paired trials: {report['paired_trials']}.",
        "Declared first backend counts: " + ", ".join(
            f"{name}={count}" for name, count in report["declared_first_backend_counts"].items()
        ) + ".",
        "",
        "| Metric | Unit | nft mean ± SD | OVS mean ± SD | Paired OVS − nft mean ± SD | OVS change | Better pairs (nft / OVS / ties) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for metric in report["metrics"]:
        def cell(key):
            data = metric[key]
            return f"{format_number(data['mean'])} ± {format_number(data['stdev'])}"
        relative = metric["relative_change_pct"]
        pct = "n/a" if relative is None else f"{relative:+.2f}%"
        wins = f"{metric['nft_better_pairs']} / {metric['ovs_better_pairs']} / {metric['ties']}"
        lines.append(
            f"| {metric['metric']} | {metric['unit']} | {cell('nft')} | {cell('ovs')} | "
            f"{cell('paired_difference')} | {pct} | {wins} |"
        )

    lines.extend(["", "## Recorded HTTP checks", "",
                  "| Backend | Family | TCP 80 succeeds | TCP 8080 blocked |",
                  "|---|---|---:|---:|"])
    n = report["paired_trials"]
    for backend, families in report["recorded_http_pass_counts"].items():
        for family, outcomes in families.items():
            lines.append(
                f"| {backend} | {family} | {outcomes['http80']}/{n} | "
                f"{outcomes['http8080_blocked']}/{n} |"
            )
    if not report["all_recorded_http_checks_pass"]:
        lines.extend(["", "**Warning:** Not all recorded HTTP checks passed; investigate before comparing performance."])
    lines.extend([
        "",
        "Lower RTT/API duration and higher throughput are preferred. Relative change uses the nft mean as the denominator.",
        "Paired differences are calculated within matching repetitions. SD is sample standard deviation; n/a means undefined.",
        "This is descriptive analysis of existing records, not a new experiment or statistical significance test.",
        "The lab measures same-VM forwarding, not physical link capacity. HTTP flags alone do not establish complete policy parity.",
        "",
    ])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="recorded raw.json path")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)
    try:
        rows = json.loads(args.input.read_text(encoding="utf-8"))
        report = compare(rows)
    except (OSError, ValueError, OverflowError) as exc:
        parser.exit(2, f"benchmark report: {exc}\n")
    if args.format == "json":
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print(markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
