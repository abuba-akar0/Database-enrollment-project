"""Create throughput and latency charts from benchmark_results.csv."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib.pyplot as plt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="results/baseline_results.csv")
    parser.add_argument("--output-dir", default="results/charts")
    args = parser.parse_args()
    source = Path(args.input)
    if not source.exists():
        raise SystemExit(f"Results file not found: {source}")
    with source.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise SystemExit("Results file has no benchmark rows.")
    clients = [int(row["clients"]) for row in rows]
    throughput = [float(row["throughput_ops_per_sec"]) for row in rows]
    average = [float(row["avg_latency_ms"]) for row in rows]
    p95 = [float(row["p95_latency_ms"]) for row in rows]
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    plt.figure(figsize=(8, 5))
    plt.plot(clients, throughput, marker="o")
    plt.xlabel("Concurrent clients")
    plt.ylabel("Throughput (operations/second)")
    plt.title("Single-node MongoDB baseline throughput")
    plt.xticks(clients)
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(output_dir / "throughput.png", dpi=180)
    plt.close()

    plt.figure(figsize=(8, 5))
    plt.plot(clients, average, marker="o", label="Average latency")
    plt.plot(clients, p95, marker="s", label="P95 latency")
    plt.xlabel("Concurrent clients")
    plt.ylabel("Latency (milliseconds)")
    plt.title("Single-node MongoDB baseline latency")
    plt.xticks(clients)
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(output_dir / "latency.png", dpi=180)
    plt.close()
    print(f"Charts saved under {output_dir}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
