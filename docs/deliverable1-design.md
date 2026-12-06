# Riphah University Student Enrollment System
## Deliverable 1: Design & Baseline

### 1. Scenario and objective

We design a database for student profiles, course offerings, and semester enrollments across Main (M), Lahore (L), and Faisalabad (F). Students read transcripts, inspect offerings, and submit enrollment requests. Our critical operation confirms a pending enrollment while reserving one course seat. We have no user interface requirement; the objective is reproducible database design, baseline measurement, and a defensible distributed design.

### 2. MongoDB data model

We use three collections:

- `students`: `_id`/`studentId`, name, email, campus, program, currentSemester, status.
- `courseOfferings`: `_id`/`offeringId`, courseId, courseCode, title, department, campus, semester, credits, capacity, enrolledCount, instructorId.
- `enrollments`: `_id`, studentId, offeringId, courseId, semester, status, requestedAt, confirmedAt, and small student/course snapshots for transcript and roster display.

We generate deterministic UUID-like student and offering identifiers so ranged shard keys do not cluster by campus prefix or sequential ID. We enforce one enrollment pair per student and offering with a unique compound index `{studentId: 1, offeringId: 1}`. Supporting indexes include `{studentId: 1, status: 1, semester: 1}` for transcripts and `{offeringId: 1, status: 1, studentId: 1}` for rosters. We keep student profiles separate from enrollment documents; snapshots avoid repeated lookups for common display fields.

### 3. Synthetic data and reproducibility

Our deterministic generator uses seed `20261206` and creates 262,400 documents:

| Collection/content | Documents |
|---|---:|
| Students | 30,000 |
| Course offerings | 2,400 (800 per campus) |
| Confirmed enrollments | 180,000 (six per student) |
| Pending benchmark requests | 50,000 |
| **Total** | **262,400** |

Students are distributed 50% Main, 30% Lahore, and 20% Faisalabad. For confirmed enrollments, 95% are assigned to the student's home campus and 5% to another campus. Course offerings have a capacity of 200; `enrolledCount` is initialized from the generated confirmed enrollment records. Pending benchmark requests do not reserve seats until confirmation. The generator avoids duplicate `(studentId, offeringId)` pairs.

### 4. Workload

We use the same load-generator script and operation mix for the baseline and later distributed cluster:

| Operation | Mix | Access pattern |
|---|---:|---|
| Transcript read | 50% | Find confirmed enrollments by studentId |
| Offering read | 10% | Find course offering by offeringId |
| Roster read | 10% | Find confirmed enrollments by offeringId |
| Submit request | 20% | Insert a PENDING enrollment |
| Confirm enrollment | 10% | Multi-document critical transaction |
| **Total** | **100%** | **70% reads / 20% inserts / 10% critical** |

We justify the mix by treating transcript retrieval as the most frequent user read, while offering and roster reads represent course discovery and class-list access. Request submission is a regular insert. Confirmation is a smaller but correctness-critical operation.

### 5. Critical operation and consistency

To confirm enrollment, we execute one transaction that (1) conditionally increments a course offering only when `enrolledCount < capacity`, and (2) changes exactly one matching enrollment from `PENDING` to `CONFIRMED`. If either step fails, we abort. A unique compound index prevents duplicate student/offering pairs. We use transaction-level snapshot read concern and `{w: "majority", j: true}` write concern in the future replicated deployment. The baseline runs on a one-member replica set so that the same transaction logic can be measured; the single member does not provide failover.

### 6. Baseline methodology

We load at least 200,000 documents (our target is 262,400) into a single-node MongoDB container running as a one-member replica set. We execute the same fixed workload with 1, 4, 8, and 16 concurrent clients, for 60 seconds per configuration. We collect completed logical operations, throughput (ops/sec), mean latency, P95 latency, operation counts, business rejections, and database errors. We save a CSV and generate throughput and latency charts. We do not pre-fill results; measurements must be captured on the team's actual machine. We record machine CPU/RAM, OS, Docker version, MongoDB image version, and test conditions.

### 7. Distributed design on paper

We propose two shards. Each shard is a three-member replica set. The config server is a three-member replica set, and the application connects through two `mongos` routers. This is 11 MongoDB containers in total.

- `enrollments`: range shard key `{studentId: 1}`. This targets transcript reads and groups each student's enrollment records. The unique `{studentId: 1, offeringId: 1}` index includes the shard key as its prefix. Roster queries by `offeringId` do not include the shard key and therefore require scatter-gather across enrollment shards.
- `courseOfferings`: range shard key `{offeringId: 1}` to distribute offering lookups and capacity writes.
- `students`: unsharded reference collection for the initial cluster design.

We reject `{offeringId: 1}` as the enrollment shard key because it would optimize rosters but distribute a student's transcript across shards. Transcript reads are the dominant 50% workload operation, so we prioritize `studentId`.

### 8. Targets and partition behavior

Our proposed targets are RPO 0 for acknowledged critical confirmations and RTO at most 30 seconds following one replica-member failure. These are targets to test, not claimed measurements. With three voting members, a majority is two. Our CAP stance for critical confirmations is CP: during a network partition, we prefer consistency over availability. A side without a majority cannot acknowledge majority writes. If a required participant in the cross-shard confirmation transaction cannot commit, we return an unavailable/retryable result and never report the confirmation as successful.

### 9. Implementation sequence

We use Docker Compose for MongoDB and the Python tools container. We initialize the one-member baseline replica set, generate and load the dataset, run the final-seat concurrency smoke test, execute the four baseline runs, export CSV, and generate charts. The paper distributed architecture is implemented in Deliverable 2; deliberate failover and partition tests are part of Deliverable 3.
