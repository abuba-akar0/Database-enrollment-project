"""Generate and load a deterministic synthetic university enrollment dataset."""
from __future__ import annotations

import argparse
import sys
from random import Random
from typing import Any

from pymongo import MongoClient

from scripts.config import (
    BENCHMARK_PENDING_COUNT,
    DATA_SEED,
    DATABASE_NAME,
    MONGO_URI,
    OFFERINGS_PER_CAMPUS,
    STUDENT_COUNT,
)
from scripts.data_factory import make_enrollment_document, make_offerings, make_students

BATCH_SIZE = 1_000
CONFIRMED_PER_STUDENT = 6


def insert_batches(collection: Any, documents: list[dict[str, Any]], batch_size: int = BATCH_SIZE) -> None:
    for start in range(0, len(documents), batch_size):
        collection.insert_many(documents[start : start + batch_size], ordered=False)


def create_collections_and_validators(db: Any) -> None:
    validators = {
        "students": {
            "$jsonSchema": {
                "bsonType": "object",
                "required": ["studentId", "name", "email", "campus", "program", "currentSemester", "status"],
                "properties": {
                    "studentId": {"bsonType": "string"},
                    "name": {"bsonType": "string"},
                    "email": {"bsonType": "string"},
                    "campus": {"enum": ["M", "L", "F"]},
                    "program": {"bsonType": "string"},
                    "currentSemester": {"bsonType": "int", "minimum": 1, "maximum": 8},
                    "status": {"enum": ["ACTIVE", "GRADUATED", "SUSPENDED"]},
                },
            }
        },
        "courseOfferings": {
            "$jsonSchema": {
                "bsonType": "object",
                "required": ["offeringId", "courseId", "courseCode", "title", "department", "campus", "semester", "credits", "capacity", "enrolledCount", "seedEnrolledCount", "instructorId"],
                "properties": {
                    "offeringId": {"bsonType": "string"},
                    "courseId": {"bsonType": "string"},
                    "courseCode": {"bsonType": "string"},
                    "title": {"bsonType": "string"},
                    "department": {"bsonType": "string"},
                    "campus": {"enum": ["M", "L", "F"]},
                    "semester": {"bsonType": "string"},
                    "credits": {"bsonType": "int"},
                    "capacity": {"bsonType": "int", "minimum": 1},
                    "enrolledCount": {"bsonType": "int", "minimum": 0},
                    "seedEnrolledCount": {"bsonType": "int", "minimum": 0},
                    "instructorId": {"bsonType": "string"},
                },
            }
        },
        "enrollments": {
            "$jsonSchema": {
                "bsonType": "object",
                "required": ["studentId", "offeringId", "courseId", "semester", "status", "requestedAt", "confirmedAt", "studentSnapshot", "courseSnapshot"],
                "properties": {
                    "studentId": {"bsonType": "string"},
                    "offeringId": {"bsonType": "string"},
                    "courseId": {"bsonType": "string"},
                    "semester": {"bsonType": "string"},
                    "status": {"enum": ["PENDING", "CONFIRMED", "DROPPED", "REJECTED"]},
                    "requestedAt": {"bsonType": "date"},
                    "confirmedAt": {"bsonType": ["date", "null"]},
                    "studentSnapshot": {"bsonType": "object"},
                    "courseSnapshot": {"bsonType": "object"},
                },
            }
        },
    }
    existing = set(db.list_collection_names())
    for name, validator in validators.items():
        if name in existing:
            db.command(
                "collMod", name, validator=validator,
                validationLevel="strict", validationAction="error",
            )
        else:
            db.create_collection(
                name, validator=validator,
                validationLevel="strict", validationAction="error",
            )


def create_indexes(db: Any) -> None:
    db.students.create_index([("studentId", 1)], unique=True, name="uq_student_id")
    db.students.create_index([("campus", 1), ("program", 1)], name="campus_program")
    db.courseOfferings.create_index([("offeringId", 1)], unique=True, name="uq_offering_id")
    db.courseOfferings.create_index([("campus", 1), ("semester", 1)], name="campus_semester")
    db.enrollments.create_index([("studentId", 1)], name="student_shard_key")
    db.enrollments.create_index(
        [("studentId", 1), ("offeringId", 1)], unique=True, name="uq_student_offering"
    )
    db.enrollments.create_index(
        [("studentId", 1), ("status", 1), ("semester", 1)], name="student_transcript"
    )
    db.enrollments.create_index(
        [("offeringId", 1), ("status", 1), ("studentId", 1)], name="offering_roster"
    )
    db.enrollments.create_index(
        [("benchmarkPool", 1), ("status", 1)], name="benchmark_pending_pool"
    )


def build_and_load(db: Any, seed: int, student_count: int, offerings_per_campus: int, confirmed_per_student: int, pending_count: int) -> dict[str, int]:
    rng = Random(seed)
    students = make_students(student_count, rng)
    offerings, by_campus = make_offerings(offerings_per_campus, rng)

    insert_batches(db.students, students)
    print(f"Loaded {len(students):,} students.")

    student_pairs: set[tuple[str, str]] = set()
    offering_counts = {offering["offeringId"]: 0 for offering in offerings}
    confirmed_documents: list[dict[str, Any]] = []
    cross_campus_count = 0
    enrollment_serial = 1
    for student in students:
        selected: set[str] = set()
        for _ in range(confirmed_per_student):
            offering = choose_unique_offering(student, by_campus, selected, rng, student_pairs)
            selected.add(offering["offeringId"])
            student_pairs.add((student["studentId"], offering["offeringId"]))
            offering_counts[offering["offeringId"]] += 1
            if offering["campus"] != student["campus"]:
                cross_campus_count += 1
            confirmed_documents.append(
                make_enrollment_document(
                    f"ENR-C-{enrollment_serial:08d}", student, offering, "CONFIRMED"
                )
            )
            enrollment_serial += 1
            if len(confirmed_documents) >= BATCH_SIZE:
                insert_batches(db.enrollments, confirmed_documents)
                confirmed_documents.clear()
    if confirmed_documents:
        insert_batches(db.enrollments, confirmed_documents)
    confirmed_total = student_count * confirmed_per_student
    cross_rate = (100.0 * cross_campus_count / confirmed_total) if confirmed_total else 0.0
    print(f"Loaded {confirmed_total:,} confirmed enrollments; {cross_campus_count:,} ({cross_rate:.2f}%) are cross-campus.")

    for offering in offerings:
        count = offering_counts[offering["offeringId"]]
        offering["enrolledCount"] = count
        offering["seedEnrolledCount"] = count
    insert_batches(db.courseOfferings, offerings)
    print(f"Loaded {len(offerings):,} course offerings.")

    pending_docs: list[dict[str, Any]] = []
    pending_serial = 1
    attempts = 0
    max_attempts = max(pending_count * 20, 100_000)
    while pending_serial <= pending_count and attempts < max_attempts:
        attempts += 1
        student = rng.choice(students)
        offering = rng.choice(offerings)
        pair = (student["studentId"], offering["offeringId"])
        if pair in student_pairs:
            continue
        student_pairs.add(pair)
        pending_docs.append(
            make_enrollment_document(
                f"ENR-P-{pending_serial:08d}",
                student,
                offering,
                "PENDING",
                benchmarkPool=True,
            )
        )
        pending_serial += 1
        if len(pending_docs) >= BATCH_SIZE:
            insert_batches(db.enrollments, pending_docs)
            pending_docs.clear()
    if pending_docs:
        insert_batches(db.enrollments, pending_docs)
    if pending_serial <= pending_count:
        raise RuntimeError(
            f"Could create only {pending_serial - 1:,} pending records; requested {pending_count:,}."
        )
    print(f"Loaded {pending_count:,} pending benchmark requests.")

    counts = {
        "students": db.students.count_documents({}),
        "courseOfferings": db.courseOfferings.count_documents({}),
        "enrollments": db.enrollments.count_documents({}),
    }
    counts["total"] = sum(counts.values())
    return counts


def choose_unique_offering(student: dict[str, Any], by_campus: dict[str, list[dict[str, Any]]], selected: set[str], rng: Random, pairs: set[tuple[str, str]]) -> dict[str, Any]:
    # Keep 95% of confirmed enrollments at the student's home campus and 5% cross-campus.
    from scripts.config import CAMPUSES

    if rng.random() < 0.05:
        target = rng.choice([campus for campus in CAMPUSES if campus != student["campus"]])
    else:
        target = student["campus"]
    candidates = by_campus[target]
    for _ in range(100):
        offering = rng.choice(candidates)
        pair = (student["studentId"], offering["offeringId"])
        if offering["offeringId"] not in selected and pair not in pairs:
            return offering
    # Deterministic fallback in the unlikely event of repeated random choices.
    for offering in candidates:
        pair = (student["studentId"], offering["offeringId"])
        if offering["offeringId"] not in selected and pair not in pairs:
            return offering
    raise RuntimeError(f"No unused offerings remain for {student['studentId']} at campus {target}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=MONGO_URI)
    parser.add_argument("--database", default=DATABASE_NAME)
    parser.add_argument("--seed", type=int, default=DATA_SEED)
    parser.add_argument("--students", type=int, default=STUDENT_COUNT)
    parser.add_argument("--offerings-per-campus", type=int, default=OFFERINGS_PER_CAMPUS)
    parser.add_argument("--confirmed-per-student", type=int, default=CONFIRMED_PER_STUDENT)
    parser.add_argument("--pending", type=int, default=BENCHMARK_PENDING_COUNT)
    parser.add_argument("--reset", action="store_true", help="Drop the three project collections before loading.")
    args = parser.parse_args()

    client = MongoClient(args.uri, serverSelectionTimeoutMS=10_000)
    try:
        client.admin.command("ping")
        db = client[args.database]
        existing = [name for name in ("students", "courseOfferings", "enrollments") if name in db.list_collection_names()]
        if existing and not args.reset:
            raise RuntimeError(
                f"Collections already exist: {existing}. Re-run with --reset to replace this synthetic dataset."
            )
        if args.reset:
            for name in ("students", "courseOfferings", "enrollments"):
                if name in db.list_collection_names():
                    db.drop_collection(name)
        create_collections_and_validators(db)
        create_indexes(db)
        counts = build_and_load(
            db,
            args.seed,
            args.students,
            args.offerings_per_campus,
            args.confirmed_per_student,
            args.pending,
        )
        print("\nDataset loaded successfully:")
        for name, count in counts.items():
            print(f"  {name}: {count:,}")
        if counts["total"] < 200_000:
            raise RuntimeError("Dataset does not meet the 200,000-document requirement.")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI reports setup failures clearly.
        print(f"Data loading failed: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
