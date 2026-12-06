"""Deterministic document builders and pure helpers used by seeding and tests."""
from __future__ import annotations

from datetime import datetime, timezone
from random import Random
from typing import Any

from scripts.config import (
    CAMPUSES,
    CAMPUS_WEIGHTS,
    COURSE_CAPACITY,
    OFFERINGS_PER_CAMPUS,
    PROGRAMS,
    SEMESTER,
    STATUSES,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def make_students(count: int, rng: Random) -> list[dict[str, Any]]:
    """Create an exact 50/30/20 campus distribution for the standard 30k dataset."""
    if count <= 0:
        raise ValueError("student count must be positive")
    # Largest-remainder allocation keeps arbitrary test sizes summing to count.
    raw = [count * weight for weight in CAMPUS_WEIGHTS]
    sizes = [int(value) for value in raw]
    for index in sorted(range(3), key=lambda i: raw[i] - sizes[i], reverse=True)[: count - sum(sizes)]:
        sizes[index] += 1

    students: list[dict[str, Any]] = []
    serial = 1
    for campus, size in zip(CAMPUSES, sizes):
        for _ in range(size):
            # Seeded UUID-like identifiers avoid campus-prefix and sequential-range skew when sharded.
            student_id = f"STU-{rng.getrandbits(128):032x}"
            students.append(
                {
                    "_id": student_id,
                    "studentId": student_id,
                    "name": f"Student {serial:06d}",
                    "email": f"{student_id.lower()}@students.riphah.edu.pk",
                    "campus": campus,
                    "program": rng.choice(PROGRAMS),
                    "currentSemester": rng.randint(1, 8),
                    "status": rng.choices(STATUSES, weights=(0.88, 0.09, 0.03), k=1)[0],
                }
            )
            serial += 1
    rng.shuffle(students)
    return students


def make_offerings(offerings_per_campus: int, rng: Random | None = None) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    if offerings_per_campus <= 0:
        raise ValueError("offerings_per_campus must be positive")
    rng = rng or Random(20261206)
    offerings: list[dict[str, Any]] = []
    by_campus: dict[str, list[dict[str, Any]]] = {campus: [] for campus in CAMPUSES}
    departments = ("Computer Science", "Software Engineering", "Information Technology", "Business")
    for campus in CAMPUSES:
        for number in range(1, offerings_per_campus + 1):
            # Uniformly distributed, deterministic identifiers reduce range-shard hotspots.
            offering_id = f"OFF-{rng.getrandbits(128):032x}"
            course_code = f"{campus}-CS-{number:04d}"
            course = {
                "_id": offering_id,
                "offeringId": offering_id,
                "courseId": course_code,
                "courseCode": course_code,
                "title": f"Course {number:04d} ({campus})",
                "department": departments[(number - 1) % len(departments)],
                "campus": campus,
                "semester": SEMESTER,
                "credits": (2, 3, 4)[number % 3],
                "capacity": COURSE_CAPACITY,
                "enrolledCount": 0,
                "seedEnrolledCount": 0,
                "instructorId": f"FAC-{((number - 1) % 300) + 1:04d}",
            }
            offerings.append(course)
            by_campus[campus].append(course)
    return offerings, by_campus


def choose_offering(
    student_campus: str,
    by_campus: dict[str, list[dict[str, Any]]],
    rng: Random,
    cross_campus_rate: float = 0.05,
) -> dict[str, Any]:
    if not 0.0 <= cross_campus_rate <= 1.0:
        raise ValueError("cross_campus_rate must be between 0 and 1")
    if rng.random() < cross_campus_rate:
        remote = [campus for campus in CAMPUSES if campus != student_campus]
        target_campus = rng.choice(remote)
    else:
        target_campus = student_campus
    return rng.choice(by_campus[target_campus])


def make_enrollment_document(
    enrollment_id: str,
    student: dict[str, Any],
    offering: dict[str, Any],
    status: str,
    **extra: Any,
) -> dict[str, Any]:
    created_at = datetime(2026, 9, 1, tzinfo=timezone.utc)
    confirmed_at = created_at if status == "CONFIRMED" else None
    document: dict[str, Any] = {
        "_id": enrollment_id,
        "studentId": student["studentId"],
        "offeringId": offering["offeringId"],
        "courseId": offering["courseId"],
        "semester": offering["semester"],
        "status": status,
        "requestedAt": created_at,
        "confirmedAt": confirmed_at,
        "studentSnapshot": {
            "name": student["name"],
            "program": student["program"],
            "campus": student["campus"],
        },
        "courseSnapshot": {
            "courseCode": offering["courseCode"],
            "title": offering["title"],
            "credits": offering["credits"],
            "campus": offering["campus"],
        },
    }
    document.update(extra)
    return document
