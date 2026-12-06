"""Concurrency smoke test: only one of two requests can reserve the final seat."""
from __future__ import annotations

import argparse
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from pymongo import MongoClient

from scripts.config import DATABASE_NAME, MONGO_URI
from scripts.db_ops import BusinessRejection, confirm_enrollment


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=MONGO_URI)
    parser.add_argument("--database", default=DATABASE_NAME)
    args = parser.parse_args()

    client = MongoClient(args.uri, serverSelectionTimeoutMS=10_000)
    db = client[args.database]
    offering_id = f"SMOKE-{uuid.uuid4().hex}"
    students = list(db.students.find({}, {"_id": 1, "studentId": 1}).limit(2))
    if len(students) != 2:
        raise SystemExit("At least two seeded students are required.")
    enrollment_ids = [f"SMOKE-ENR-{uuid.uuid4().hex}" for _ in range(2)]

    try:
        db.courseOfferings.insert_one(
            {
                "_id": offering_id,
                "offeringId": offering_id,
                "courseId": offering_id,
                "courseCode": "SMOKE",
                "title": "Concurrency Smoke Test",
                "department": "Computer Science",
                "campus": "M",
                "semester": "TEST",
                "credits": 3,
                "capacity": 1,
                "enrolledCount": 0,
                "seedEnrolledCount": 0,
                "instructorId": "SMOKE-INSTRUCTOR",
            }
        )
        for enrollment_id, student in zip(enrollment_ids, students):
            db.enrollments.insert_one(
                {
                    "_id": enrollment_id,
                    "studentId": student["studentId"],
                    "offeringId": offering_id,
                    "courseId": offering_id,
                    "semester": "TEST",
                    "status": "PENDING",
                    "requestedAt": datetime.now(timezone.utc),
                    "confirmedAt": None,
                    "studentSnapshot": {"name": "Smoke Test", "program": "BSCS", "campus": "M"},
                    "courseSnapshot": {"courseCode": "SMOKE", "title": "Concurrency Smoke Test", "credits": 3, "campus": "M"},
                }
            )

        def attempt(pair: tuple[str, str]) -> str:
            enrollment_id, student_id = pair
            try:
                return confirm_enrollment(db, client, enrollment_id, student_id, offering_id)
            except BusinessRejection as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(attempt, zip(enrollment_ids, [s["studentId"] for s in students])))
        count = db.courseOfferings.find_one({"_id": offering_id})["enrolledCount"]
        confirmed = db.enrollments.count_documents({"offeringId": offering_id, "status": "CONFIRMED"})
        assert count == 1, f"Expected enrolledCount=1; got {count}"
        assert confirmed == 1, f"Expected one confirmed enrollment; got {confirmed}"
        assert outcomes.count("CONFIRMED") == 1, f"Unexpected outcomes: {outcomes}"
        print(f"PASS: outcomes={outcomes}; enrolledCount={count}; confirmed={confirmed}")
        return 0
    finally:
        db.enrollments.delete_many({"offeringId": offering_id})
        db.courseOfferings.delete_one({"_id": offering_id})
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
