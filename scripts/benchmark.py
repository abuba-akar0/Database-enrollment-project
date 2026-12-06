"""Run the fixed 70/20/10 workload at the required concurrency levels."""
from __future__ import annotations

import argparse
import csv
import math
import queue
import random
import statistics
import sys
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from scripts.config import (
    DATABASE_NAME,
    MONGO_URI,
    READ_OFFERING_WEIGHT,
    READ_ROSTER_WEIGHT,
    READ_TRANSCRIPT_WEIGHT,
    INSERT_REQUEST_WEIGHT,
    CONFIRM_WEIGHT,
)
from scripts.data_factory import choose_offering, make_enrollment_document
from scripts.db_ops import BusinessRejection, confirm_enrollment

TOTAL_WEIGHT = 100
if sum((READ_TRANSCRIPT_WEIGHT, READ_OFFERING_WEIGHT, READ_ROSTER_WEIGHT,
        INSERT_REQUEST_WEIGHT, CONFIRM_WEIGHT)) != TOTAL_WEIGHT:
    raise RuntimeError("Configured workload weights must sum to 100.")
RESULT_COLUMNS = [
    "clients", "duration_seconds", "total_ops", "throughput_ops_per_sec",
    "avg_latency_ms", "p95_latency_ms", "errors", "transcript_read_ops",
    "offering_read_ops", "roster_read_ops", "request_insert_ops",
    "confirm_attempt_ops", "confirm_success_ops", "confirm_rejected_ops",
    "duplicate_request_rejections", "actual_read_percent", "actual_insert_percent",
    "actual_critical_percent", "pending_pool_exhaustions",
]


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return ordered[index]


def reset_benchmark_state(db: Any, pool_size: int, seed: int) -> queue.Queue[tuple[str, str, str]]:
    """Restore baseline counts and create a fresh, unique pending confirmation pool."""
    db.enrollments.delete_many({"benchmarkPool": True})
    db.enrollments.delete_many({"workloadGenerated": True})
    db.courseOfferings.update_many(
        {},
        [{"$set": {"enrolledCount": "$seedEnrolledCount"}}],
    )

    used_pairs = {
        (doc["studentId"], doc["offeringId"])
        for doc in db.enrollments.find(
            {"status": "CONFIRMED"},
            {"studentId": 1, "offeringId": 1},
        )
    }
    students = list(db.students.find({}, {"_id": 1, "studentId": 1, "name": 1, "program": 1, "campus": 1}))
    offerings = list(db.courseOfferings.find({}, {"_id": 1, "offeringId": 1, "courseId": 1, "courseCode": 1, "title": 1, "credits": 1, "campus": 1, "semester": 1}))
    by_campus = {campus: [item for item in offerings if item["campus"] == campus] for campus in ("M", "L", "F")}
    if not students or not offerings:
        raise RuntimeError("Seed students and course offerings before running the benchmark.")

    rng = random.Random(seed)
    documents: list[dict[str, Any]] = []
    serial = 1
    attempts = 0
    max_attempts = max(pool_size * 30, 100_000)
    while serial <= pool_size and attempts < max_attempts:
        attempts += 1
        student = rng.choice(students)
        offering = choose_offering(student["campus"], by_campus, rng, cross_campus_rate=0.05)
        pair = (student["studentId"], offering["offeringId"])
        if pair in used_pairs:
            continue
        used_pairs.add(pair)
        documents.append(
            make_enrollment_document(
                f"BENCH-{uuid.uuid4().hex}",
                student,
                offering,
                "PENDING",
                benchmarkPool=True,
            )
        )
        serial += 1
        if len(documents) >= 1_000:
            db.enrollments.insert_many(documents, ordered=False)
            documents.clear()
    if documents:
        db.enrollments.insert_many(documents, ordered=False)
    if serial <= pool_size:
        raise RuntimeError(f"Created only {serial - 1:,} pending requests; required {pool_size:,}.")

    pending = queue.Queue()
    for doc in db.enrollments.find(
        {"benchmarkPool": True, "status": "PENDING"},
        {"_id": 1, "studentId": 1, "offeringId": 1},
    ):
        pending.put((doc["_id"], doc["studentId"], doc["offeringId"]))
    if pending.qsize() < pool_size:
        raise RuntimeError("Benchmark pending pool was not loaded completely.")
    return pending


def pick_weighted_operation(rng: random.Random) -> str:
    value = rng.randrange(TOTAL_WEIGHT)
    if value < READ_TRANSCRIPT_WEIGHT:
        return "transcript_read"
    value -= READ_TRANSCRIPT_WEIGHT
    if value < READ_OFFERING_WEIGHT:
        return "offering_read"
    value -= READ_OFFERING_WEIGHT
    if value < READ_ROSTER_WEIGHT:
        return "roster_read"
    value -= READ_ROSTER_WEIGHT
    if value < INSERT_REQUEST_WEIGHT:
        return "request_insert"
    return "confirm_enrollment"


def run_case(client: MongoClient, db: Any, clients: int, duration: int, seed: int, pending_pool: queue.Queue[tuple[str, str, str]]) -> dict[str, Any]:
    students = list(db.students.find({}, {"_id": 1, "studentId": 1}))
    offerings = list(db.courseOfferings.find({}, {"_id": 1, "offeringId": 1, "campus": 1}))
    student_ids = [item["studentId"] for item in students]
    offering_ids = [item["offeringId"] for item in offerings]
    offerings_by_campus = {campus: [item["offeringId"] for item in offerings if item["campus"] == campus] for campus in ("M", "L", "F")}
    if not student_ids or not offering_ids:
        raise RuntimeError("Missing students or course offerings.")

    barrier = threading.Barrier(clients + 1)
    results: list[dict[str, Any]] = [
        {"latencies": [], "counts": Counter(), "errors": 0, "pool_empty": 0} for _ in range(clients)
    ]

    def worker(worker_id: int) -> None:
        local = results[worker_id]
        rng = random.Random(seed + worker_id * 1_000_003)
        barrier.wait()
        end_time = start_time[0] + duration
        while time.perf_counter() < end_time:
            operation = pick_weighted_operation(rng)
            started = time.perf_counter()
            outcome = "ok"
            count_operation = True
            try:
                if operation == "transcript_read":
                    student_id = rng.choice(student_ids)
                    list(
                        db.enrollments.find(
                            {"studentId": student_id, "status": "CONFIRMED"},
                            {"_id": 0, "offeringId": 1, "courseSnapshot": 1, "semester": 1},
                        )
                    )
                elif operation == "offering_read":
                    db.courseOfferings.find_one({"offeringId": rng.choice(offering_ids)})
                elif operation == "roster_read":
                    list(
                        db.enrollments.find(
                            {"offeringId": rng.choice(offering_ids), "status": "CONFIRMED"},
                            {"_id": 0, "studentId": 1, "studentSnapshot": 1},
                        ).limit(200)
                    )
                elif operation == "request_insert":
                    student_id = rng.choice(student_ids)
                    student_doc = db.students.find_one(
                        {"studentId": student_id},
                        {"_id": 1, "studentId": 1, "name": 1, "program": 1, "campus": 1},
                    )
                    if rng.random() < 0.05:
                        remote_campuses = [c for c in ("M", "L", "F") if c != student_doc["campus"]]
                        target_campus = rng.choice(remote_campuses)
                    else:
                        target_campus = student_doc["campus"]
                    offering_id = rng.choice(offerings_by_campus[target_campus])
                    offering_doc = db.courseOfferings.find_one(
                        {"offeringId": offering_id},
                        {"_id": 1, "offeringId": 1, "courseId": 1, "courseCode": 1, "title": 1, "credits": 1, "campus": 1, "semester": 1},
                    )
                    request = make_enrollment_document(
                        f"LOAD-{uuid.uuid4().hex}",
                        student_doc,
                        offering_doc,
                        "PENDING",
                        workloadGenerated=True,
                    )
                    db.enrollments.insert_one(request)
                else:
                    try:
                        enrollment_id, student_id, offering_id = pending_pool.get_nowait()
                    except queue.Empty:
                        outcome = "pool_empty"
                        local["pool_empty"] += 1
                        count_operation = False
                    else:
                        try:
                            outcome = confirm_enrollment(
                                db, client, enrollment_id, student_id, offering_id
                            )
                        except BusinessRejection as exc:
                            outcome = str(exc)
            except DuplicateKeyError:
                outcome = "duplicate_request_rejected"
            except PyMongoError:
                outcome = "database_error"
                local["errors"] += 1
            except Exception:
                outcome = "unexpected_error"
                local["errors"] += 1
            finally:
                if count_operation:
                    local["latencies"].append((time.perf_counter() - started) * 1000.0)
                    local["counts"][(operation, outcome)] += 1

    start_time = [0.0]
    threads = [threading.Thread(target=worker, args=(index,), daemon=True) for index in range(clients)]
    for thread in threads:
        thread.start()
    # Prime the connection pool and common query paths before the timed interval.
    client.admin.command("ping")
    db.students.find_one({}, {"_id": 1})
    db.courseOfferings.find_one({}, {"_id": 1})
    db.enrollments.find_one({"status": "CONFIRMED"}, {"_id": 1})
    start_time[0] = time.perf_counter()
    barrier.wait()
    for thread in threads:
        thread.join()

    all_latencies = [latency for result in results for latency in result["latencies"]]
    all_counts: Counter = Counter()
    total_errors = 0
    pool_exhaustions = 0
    for result in results:
        all_counts.update(result["counts"])
        total_errors += result["errors"]
        pool_exhaustions += result["pool_empty"]

    total_ops = len(all_latencies)
    transcript = sum(value for (op, _), value in all_counts.items() if op == "transcript_read")
    offering = sum(value for (op, _), value in all_counts.items() if op == "offering_read")
    roster = sum(value for (op, _), value in all_counts.items() if op == "roster_read")
    inserts = sum(value for (op, _), value in all_counts.items() if op == "request_insert")
    confirms = sum(value for (op, _), value in all_counts.items() if op == "confirm_enrollment")
    confirm_success = all_counts[("confirm_enrollment", "CONFIRMED")]
    confirm_rejected = sum(
        value for (op, outcome), value in all_counts.items()
        if op == "confirm_enrollment" and outcome not in ("CONFIRMED", "pool_empty")
    )
    duplicate_rejections = all_counts[("request_insert", "duplicate_request_rejected")]
    read_ops = transcript + offering + roster
    return {
        "clients": clients,
        "duration_seconds": duration,
        "total_ops": total_ops,
        "throughput_ops_per_sec": round(total_ops / duration, 2),
        "avg_latency_ms": round(statistics.fmean(all_latencies), 3) if all_latencies else 0,
        "p95_latency_ms": round(percentile(all_latencies, 0.95), 3),
        "errors": total_errors,
        "transcript_read_ops": transcript,
        "offering_read_ops": offering,
        "roster_read_ops": roster,
        "request_insert_ops": inserts,
        "confirm_attempt_ops": confirms,
        "confirm_success_ops": confirm_success,
        "confirm_rejected_ops": confirm_rejected,
        "duplicate_request_rejections": duplicate_rejections,
        "actual_read_percent": round(100 * read_ops / total_ops, 2) if total_ops else 0,
        "actual_insert_percent": round(100 * inserts / total_ops, 2) if total_ops else 0,
        "actual_critical_percent": round(100 * confirms / total_ops, 2) if total_ops else 0,
        "pending_pool_exhaustions": pool_exhaustions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=MONGO_URI)
    parser.add_argument("--database", default=DATABASE_NAME)
    parser.add_argument("--clients", nargs="+", type=int, default=[1, 4, 8, 16])
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--seed", type=int, default=20261206)
    parser.add_argument("--pool-size", type=int, default=100_000)
    parser.add_argument("--output", default="results/baseline_results.csv")
    args = parser.parse_args()
    if args.duration <= 0 or any(number <= 0 for number in args.clients):
        parser.error("duration and client counts must be positive")

    client = MongoClient(args.uri, serverSelectionTimeoutMS=10_000, connectTimeoutMS=10_000)
    try:
        client.admin.command("ping")
        db = client[args.database]
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        rows: list[dict[str, Any]] = []
        for clients in args.clients:
            print(f"\nPreparing baseline state for {clients} concurrent client(s)...")
            pool = reset_benchmark_state(db, args.pool_size, args.seed + clients)
            print(f"Running {clients} client(s) for {args.duration} seconds...")
            result = run_case(client, db, clients, args.duration, args.seed, pool)
            if result["pending_pool_exhaustions"]:
                if rows:
                    with output.open("w", newline="", encoding="utf-8") as handle:
                        writer = csv.DictWriter(handle, fieldnames=RESULT_COLUMNS)
                        writer.writeheader()
                        writer.writerows(rows)
                raise RuntimeError(
                    f"The pending confirmation pool was exhausted {result['pending_pool_exhaustions']:,} times "
                    f"at {clients} clients. This run is invalid; rerun with a larger --pool-size."
                )
            rows.append(result)
            with output.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=RESULT_COLUMNS)
                writer.writeheader()
                writer.writerows(rows)
            print(
                f"  ops={result['total_ops']:,}, throughput={result['throughput_ops_per_sec']:.2f} ops/s, "
                f"avg={result['avg_latency_ms']:.3f} ms, p95={result['p95_latency_ms']:.3f} ms, "
                f"errors={result['errors']}"
            )
        print(f"\nSaved benchmark results to {output}.")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Benchmark failed: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
