"""Shared configuration for the Riphah enrollment database project."""
from __future__ import annotations

import os

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/?replicaSet=rs0")
MONGO_DIRECT_URI = os.getenv(
    "MONGO_DIRECT_URI", "mongodb://localhost:27017/?directConnection=true"
)
DATABASE_NAME = os.getenv("MONGO_DATABASE", "university_enrollment")

CAMPUSES = ("M", "L", "F")
CAMPUS_WEIGHTS = (0.50, 0.30, 0.20)
PROGRAMS = ("BSCS", "BSSE", "BSIT", "BBA", "BSCE")
STATUSES = ("ACTIVE", "GRADUATED", "SUSPENDED")
SEMESTER = "2026-FALL"

STUDENT_COUNT = 30_000
OFFERINGS_PER_CAMPUS = 800
CONFIRMED_PER_STUDENT = 6
BENCHMARK_PENDING_COUNT = 50_000
COURSE_CAPACITY = 200
DATA_SEED = 20261206

READ_TRANSCRIPT_WEIGHT = 50
READ_OFFERING_WEIGHT = 10
READ_ROSTER_WEIGHT = 10
INSERT_REQUEST_WEIGHT = 20
CONFIRM_WEIGHT = 10
