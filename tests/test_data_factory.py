from __future__ import annotations

import random
import unittest

from scripts.data_factory import choose_offering, make_enrollment_document, make_offerings, make_students


class DataFactoryTests(unittest.TestCase):
    def test_student_distribution_is_exact_for_standard_shape(self) -> None:
        students = make_students(100, random.Random(7))
        counts = {campus: sum(1 for doc in students if doc["campus"] == campus) for campus in ("M", "L", "F")}
        self.assertEqual(counts, {"M": 50, "L": 30, "F": 20})

    def test_student_ids_are_deterministic_and_not_campus_prefixed(self) -> None:
        first = make_students(100, random.Random(11))
        second = make_students(100, random.Random(11))
        self.assertEqual([x["studentId"] for x in first], [x["studentId"] for x in second])
        self.assertEqual(len({x["studentId"] for x in first}), 100)
        self.assertTrue(all(x["studentId"].startswith("STU-") for x in first))

    def test_offering_ids_are_unique_and_campus_scoped(self) -> None:
        offerings, by_campus = make_offerings(10)
        self.assertEqual(len(offerings), 30)
        self.assertEqual(len({doc["offeringId"] for doc in offerings}), 30)
        for campus, items in by_campus.items():
            self.assertEqual(len(items), 10)
            self.assertTrue(all(item["campus"] == campus for item in items))

    def test_cross_campus_rate_is_approximately_five_percent(self) -> None:
        rng = random.Random(99)
        students = make_students(300, random.Random(5))
        offerings, by_campus = make_offerings(100, random.Random(7))
        total = 10_000
        remote = 0
        for index in range(total):
            student = students[index % len(students)]
            offering = choose_offering(student["campus"], by_campus, rng, 0.05)
            remote += offering["campus"] != student["campus"]
        rate = remote / total
        self.assertGreater(rate, 0.045)
        self.assertLess(rate, 0.055)

    def test_enrollment_document_carries_unique_pair_fields(self) -> None:
        student = make_students(10, random.Random(1))[0]
        offerings, _ = make_offerings(3)
        document = make_enrollment_document("E1", student, offerings[0], "PENDING")
        self.assertEqual(document["_id"], "E1")
        self.assertEqual(document["studentId"], student["studentId"])
        self.assertEqual(document["offeringId"], offerings[0]["offeringId"])
        self.assertEqual(document["status"], "PENDING")


if __name__ == "__main__":
    unittest.main()
