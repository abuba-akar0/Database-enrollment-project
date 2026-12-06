"""Database operations shared by the benchmark and concurrency smoke test."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReadPreference
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern


class BusinessRejection(Exception):
    """Expected business-level rejection (full offering or no pending request)."""


def confirm_enrollment(db: Any, client: Any, enrollment_id: str, student_id: str, offering_id: str) -> str:
    """Atomically reserve a seat and confirm one pending enrollment.

    The course count and enrollment state change commit together. This function is
    compatible with a replica-set baseline and with a future sharded deployment.
    """
    confirmed_at = datetime.now(timezone.utc)

    def transaction_body(session: Any) -> str:
        seat = db.courseOfferings.update_one(
            {
                "_id": offering_id,
                "offeringId": offering_id,
                "$expr": {"$lt": ["$enrolledCount", "$capacity"]},
            },
            {"$inc": {"enrolledCount": 1}},
            session=session,
        )
        if seat.matched_count != 1:
            raise BusinessRejection("CAPACITY_FULL")

        enrollment = db.enrollments.update_one(
            {
                "_id": enrollment_id,
                "studentId": student_id,
                "offeringId": offering_id,
                "status": "PENDING",
            },
            {
                "$set": {
                    "status": "CONFIRMED",
                    "confirmedAt": confirmed_at,
                }
            },
            session=session,
        )
        if enrollment.matched_count != 1:
            raise BusinessRejection("NOT_PENDING_OR_ALREADY_PROCESSED")
        return "CONFIRMED"

    with client.start_session() as session:
        return session.with_transaction(
            transaction_body,
            read_concern=ReadConcern("snapshot"),
            write_concern=WriteConcern(w="majority", j=True),
            read_preference=ReadPreference.PRIMARY,
            max_commit_time_ms=10_000,
        )
