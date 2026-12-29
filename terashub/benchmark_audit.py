"""Cross-check recorded C3 benchmark evidence without running the lab.

This validates internal consistency, not provenance or authenticity.
"""
import argparse
import ipaddress
import json
import math
import re
import statistics
from pathlib import Path

from .benchmark_report import BACKENDS, FAMILIES, field, number, validate_pairs

DEFAULT_FOLDER = Path(__file__).resolve().parents[1] / "evidence" / "benchmarks"
PING_HEADER = re.compile(r"^PING\s+\S+\s+\(([^)]+)\)", re.MULTILINE)
PING_COUNTS = re.compile(r"(\d+) packets transmitted,\s*(\d+) received")
PING_RTT = re.compile(
    r"(?:rtt|round-trip) min/avg/max/(?:mdev|stddev)\s*=\s*"
    r"([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms"
)
RULE_NFT = re.compile(r"\bcounter\s+packets\s+\d+\s+bytes\s+\d+\b")
RULE_OVS = re.compile(r"\bactions=")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def same_number(actual, expected, label):
    if not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError(f"{label}: recorded {actual}, expected {expected}")


def parse_ping(text, family):
    """Read the destination, sample counts and RTT from Linux ping output."""
    header = PING_HEADER.search(text)
    counts = PING_COUNTS.search(text)
    rtt = PING_RTT.search(text)
    if not (header and counts and rtt):
        raise ValueError("missing ping destination, packet counts or RTT summary")
    destination = ipaddress.ip_address(header.group(1))
    if destination.version != int(family):
        raise ValueError("ping destination address family does not match trial")
    sent, received = map(int, counts.groups())
    if sent != 20 or not 0 < received <= sent:
        raise ValueError(f"invalid ping sample counts: {sent} sent, {received} received")
    minimum, average, maximum, spread = map(float, rtt.groups())
    if not all(math.isfinite(x) for x in (minimum, average, maximum, spread)):
        raise ValueError("nonfinite ping RTT statistic")
    if not 0 <= minimum <= average <= maximum or spread < 0:
        raise ValueError("inconsistent ping RTT statistics")
    return {
        "destination": str(destination),
        "sent": sent,
        "received": received,
        "rtt_avg_ms": average,
    }


def parse_iperf(data, family):
    """Decode receiver throughput and verify the original test profile."""
    if not isinstance(data, dict) or "error" in data:
        raise ValueError("iperf JSON contains an error or invalid root")
    destination = ipaddress.ip_address(field(data, ("start", "connecting_to", "host")))
    port = number(data, ("start", "connecting_to", "port"))
    if destination.version != int(family):
        raise ValueError("iperf destination address family does not match trial")
    if port != 5201:
        raise ValueError("iperf destination is not benchmark TCP port 5201")
    protocol = field(data, ("start", "test_start", "protocol"))
    streams = number(data, ("start", "test_start", "num_streams"))
    duration = number(data, ("start", "test_start", "duration"))
    if protocol != "TCP" or streams != 1 or duration != 2:
        raise ValueError("iperf test must record one TCP stream for two seconds")
    received = ("end", "sum_received")
    byte_count = number(data, received + ("bytes",))
    seconds = number(data, received + ("seconds",))
    rate = number(data, received + ("bits_per_second",))
    if byte_count <= 0 or seconds <= 0 or rate <= 0:
        raise ValueError("iperf receiver has no valid positive transfer")
    same_number(rate, byte_count * 8 / seconds, "iperf receiver rate")
    return {"destination": str(destination), "received_bps": rate}


def count_snapshot_rules(snapshot, backend):
    """Count recorded ACL entries, including the catch-all drop.

    This is a count/default-drop check, not a complete semantic rule audit.
    """
    if field(snapshot, ("backend",)) != backend:
        raise ValueError("snapshot backend does not match trial")
    nft, ovs = field(snapshot, ("nft",)), field(snapshot, ("openflow",))
    if not isinstance(nft, str) or not isinstance(ovs, str):
        raise ValueError("snapshot rule dumps must be strings")
    if backend == "nft":
        if not nft.strip() or ovs.strip():
            raise ValueError("missing nft rules or unexpected OpenFlow rules")
        if not re.search(r"^\s*counter packets \d+ bytes \d+ drop\s*$", nft, re.MULTILINE):
            raise ValueError("nft catch-all drop not recorded")
        return sum(bool(RULE_NFT.search(line)) for line in nft.splitlines())
    if backend == "ovs":
        if not ovs.strip() or nft.strip():
            raise ValueError("missing OpenFlow rules or unexpected nft rules")
        if not re.search(r"\bpriority=0\s+actions=drop\s*$", ovs, re.MULTILINE):
            raise ValueError("OpenFlow catch-all drop not recorded")
        return sum(bool(RULE_OVS.search(line)) for line in ovs.splitlines())
    raise ValueError("unknown policy backend")


def verify_summary(rows, summary, backend):
    """Recompute the existing summary fields in original units."""
    trials = [row for row in rows if row["backend"] == backend]
    base = ("results", backend)
    same_number(number(summary, base + ("repetitions",)), len(trials), "repetition count")
    for key, source in (("policy_add_api_ms", "add_policy_api_ms"),
                        ("policy_remove_api_ms", "remove_policy_api_ms")):
        expected = statistics.mean(row[source] for row in trials)
        same_number(number(summary, base + (key,)), expected, key)
    for family in FAMILIES:
        for key in ("rtt_avg_ms", "received_bps"):
            values = [row["measurements"][family][key] for row in trials]
            stats = {"mean": statistics.mean(values), "min": min(values), "max": max(values)}
            prefix = base + ("ipv" + family, key)
            if len(values) > 1:
                stats["stdev"] = statistics.stdev(values)
            elif field(summary, prefix + ("stdev",)) is not None:
                raise ValueError("sample SD must be null for a single trial")
            for label, expected in stats.items():
                same_number(number(summary, prefix + (label,)), expected,
                            f"IPv{family} {key} {label}")


def audit(folder):
    """Return all detectable inconsistencies, not just the first missing file."""
    folder = Path(folder)
    rows = read_json(folder / "raw.json")
    pairs = validate_pairs(rows)
    summary = read_json(folder / "summary.json")
    report = {
        "paired_trials": len(pairs),
        "checks": {"ping": 0, "iperf": 0, "snapshot": 0, "summary": 0},
        "errors": [],
        "warnings": [],
    }

    def check(kind, label, operation):
        try:
            result = operation()
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            report["errors"].append({"check": kind, "source": label, "detail": str(exc)})
            return None
        report["checks"][kind] += 1
        return result

    for row in sorted(rows, key=lambda item: (item["repetition"], item["backend"])):
        backend, rep = row["backend"], row["repetition"]
        for family in FAMILIES:
            prefix = f"{backend}-{rep}-ipv{family}"
            measurements = row["measurements"][family]

            def ping_check():
                result = parse_ping((folder / (prefix + "-ping.txt")).read_text(encoding="utf-8"), family)
                same_number(measurements["rtt_avg_ms"], result["rtt_avg_ms"], "raw RTT")
                return result

            def iperf_check():
                result = parse_iperf(read_json(folder / (prefix + "-iperf.json")), family)
                same_number(measurements["received_bps"], result["received_bps"], "raw throughput")
                return result

            ping = check("ping", prefix + "-ping.txt", ping_check)
            iperf = check("iperf", prefix + "-iperf.json", iperf_check)
            if ping and iperf and ping["destination"] != iperf["destination"]:
                report["errors"].append({
                    "check": "destination", "source": prefix,
                    "detail": "ping and iperf destinations differ",
                })
            if ping and ping["received"] < ping["sent"]:
                report["warnings"].append(f"{prefix}: ping packet loss recorded")
            if not measurements["http80"] or not measurements["http8080_blocked"]:
                report["warnings"].append(f"{prefix}: recorded HTTP policy check failed")

        name = f"{backend}-{rep}-rules.json"

        def snapshot_check():
            actual = count_snapshot_rules(read_json(folder / name), backend)
            key = "nft" if backend == "nft" else "openflow"
            expected = number(summary, ("rule_counts", key))
            same_number(actual, expected, "ACL rule count")

        check("snapshot", name, snapshot_check)

    for backend in BACKENDS:
        check("summary", f"summary.json:{backend}", lambda: verify_summary(rows, summary, backend))

    report["consistent"] = not report["errors"]
    return report


def format_text(report):
    status = "consistent" if report["consistent"] else "inconsistent"
    lines = [f"Benchmark evidence: {status}", f"Paired trials: {report['paired_trials']}"]
    lines.extend(f"{name} checks passed: {count}" for name, count in report["checks"].items())
    lines.extend(f"ERROR {item['check']} {item['source']}: {item['detail']}" for item in report["errors"])
    lines.extend(f"WARNING {message}" for message in report["warnings"])
    lines.append("Offline consistency checks only; no live network or measurement provenance verification.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    try:
        report = audit(args.directory)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        parser.exit(2, f"benchmark audit: {exc}\n")
    print(json.dumps(report, indent=2) if args.format == "json" else format_text(report))
    return 0 if report["consistent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
