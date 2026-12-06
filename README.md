# Riphah University Student Enrollment System

Deliverable 1 (Design & Baseline) implementation starter for the Advanced Database Systems project.

## What this repository contains

- A reproducible single-node MongoDB baseline running as a **one-member replica set**. The replica-set mode is intentional: the critical enrollment confirmation spans the `courseOfferings` and `enrollments` collections and uses a multi-document transaction.
- A deterministic synthetic dataset generator. The default dataset contains **262,400 documents**: 30,000 students, 2,400 course offerings, 180,000 confirmed enrollments, and 50,000 pending benchmark requests.
- Indexes for student transcript reads, offering lookups, course rosters, and unique student/offering enrollment pairs.
- A fixed logical workload: 50% transcript reads, 10% offering reads, 10% roster reads, 20% pending-request inserts, and 10% transactional confirmations. This is a 70% read / 20% insert / 10% critical-operation mix.
- A benchmark runner for 1, 4, 8, and 16 concurrent clients, 60 seconds per run, with CSV output and chart generation.
- A concurrency smoke test that races two requests for the final seat and verifies exactly one confirmation.
- The paper design for a future two-shard cluster in `docs/deliverable1-design.md`.

## Prerequisites

- Docker Engine and Docker Compose plugin.
- No local MongoDB installation is required.

The `tools` container runs Python 3.12 with PyMongo and Matplotlib. Database and benchmark scripts run inside Docker Compose so the same environment can be recreated from a clean clone.

## 1. Start the baseline MongoDB container

From the repository root:

```bash
docker compose up -d mongodb
```

Wait until the MongoDB container is healthy:

```bash
docker compose ps
```

## 2. Initialize the one-member replica set

```bash
docker compose --profile tools run --rm tools python -m scripts.init_replica
```

The replica-set member is advertised as `mongodb:27017`, which is resolvable by the project tools container on the Compose network.

## 3. Generate and load the dataset

```bash
docker compose --profile tools run --rm tools python -m scripts.seed_data --reset
```

Expected document counts:

| Collection | Documents |
|---|---:|
| `students` | 30,000 |
| `courseOfferings` | 2,400 |
| `enrollments` | 230,000 |
| **Total** | **262,400** |

The enrollment collection contains 180,000 confirmed records and 50,000 pending benchmark-pool records. Before each benchmark case, the runner replaces that seed pool with a fresh 100,000-request test pool. The generator uses a fixed seed (`20261206`) and produces exact 50/30/20 student distribution across Main, Lahore, and Faisalabad.

The `--reset` option drops and recreates only the three project collections. Do not use it against a database containing real data.

## 4. Verify document counts

```bash
docker compose --profile tools run --rm tools python -c "from pymongo import MongoClient; c=MongoClient('mongodb://mongodb:27017/?replicaSet=rs0'); d=c['university_enrollment']; print({n:d[n].count_documents({}) for n in ['students','courseOfferings','enrollments']}); c.close()"
```

## 5. Run the critical-operation concurrency test

```bash
docker compose --profile tools run --rm tools python -m scripts.smoke_test_critical
```

Expected result: `PASS`, with exactly one of two concurrent requests confirmed for a course offering with one available seat. The test creates temporary records and removes them after completion.

## 6. Run the baseline benchmark

The required benchmark uses 1, 4, 8, and 16 concurrent clients for 60 seconds each:

```bash
docker compose --profile tools run --rm tools python -m scripts.benchmark --clients 1 4 8 16 --duration 60 --pool-size 100000
```

Before each concurrency level, the script restores course counters and creates a fresh set of pending confirmation requests. That prevents one benchmark run from consuming the pending requests needed by the next run. The timed interval excludes this preparation phase.

Results are written to:

```text
results/baseline_results.csv
```

The CSV contains overall throughput, average latency, P95 latency, operation counts, outcome counts, and the actual operation mix observed during the run. Business rejections (for example, a full offering) are reported separately from database errors.

## 7. Generate charts

```bash
docker compose --profile tools run --rm tools python -m scripts.plot_results
```

Charts are saved to:

```text
results/charts/throughput.png
results/charts/latency.png
```

## 8. Stop the environment

```bash
docker compose down
```

To remove the MongoDB data volume and start from a completely fresh database:

```bash
docker compose down -v
```

## Workload definition

| Logical operation | Weight | Operation |
|---|---:|---|
| Transcript read | 50% | Read confirmed enrollments by `studentId` |
| Offering read | 10% | Read an offering by `offeringId` |
| Course roster read | 10% | Read confirmed enrollments by `offeringId` |
| Request insert | 20% | Insert a `PENDING` enrollment request |
| Critical confirmation | 10% | Transactionally reserve a seat and change `PENDING` to `CONFIRMED` |

The operation selector uses a fixed 100-slot distribution. The benchmark is intentionally the same script for the baseline and, later, the distributed cluster. Only `MONGO_URI` and the target deployment change.

## Critical confirmation semantics

A confirmation transaction:

1. Conditionally increments `courseOfferings.enrolledCount` only when it is below `capacity`.
2. Changes exactly one matching enrollment from `PENDING` to `CONFIRMED`.
3. Commits both changes together with snapshot read concern and majority+journaled transaction write concern.

The unique compound index `{studentId: 1, offeringId: 1}` prevents duplicate enrollment pairs. The transaction aborts if the offering is full or the pending enrollment is no longer eligible.

## Baseline and distributed design distinction

Deliverable 1 runs against one MongoDB replica-set member. This permits transaction testing but does **not** provide redundancy or failover. The two-shard, three-member-per-shard design is a paper design for Deliverable 1 and is implemented in Deliverable 2.

The proposed distributed design uses `studentId` as the enrollment shard key and `offeringId` as the course-offering shard key. Transcript reads are targeted by student; roster reads by offering are scatter-gather across enrollment shards. A critical confirmation may therefore be a cross-shard transaction in Deliverable 2.

## Notes on measurements

No benchmark numbers are pre-populated. Run the benchmark on the team's target computer and retain the generated CSV and charts. Include the CPU, RAM, OS, Docker version, MongoDB image version, and whether other workloads were running when reporting results. Do not copy example values or claim unmeasured RTO/RPO performance.
