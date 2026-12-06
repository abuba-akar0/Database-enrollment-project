# Distributed MongoDB Architecture (Deliverable 2 design carried forward from Deliverable 1)

## Components

- Two shards, each configured as a three-member replica set.
- One three-member config-server replica set (CSRS).
- Two `mongos` query routers.
- One unsharded `students` reference collection.
- `courseOfferings` range-sharded by `{ offeringId: 1 }`.
- `enrollments` range-sharded by `{ studentId: 1 }`.

This is an 11-container MongoDB topology: six shard members, three config-server members, and two routers. A local Docker deployment is a failure-test environment, not independent physical fault domains.

## Shard-key rationale

We use deterministic, UUID-like random string identifiers for `studentId` and `offeringId`. They have high cardinality and are not monotonic counters or campus-prefixed ranges. This avoids concentrating inserts at one end of a ranged keyspace.

The enrollment shard key is `studentId` because transcript reads are 50% of our logical workload and should target the shard containing a student's enrollments. The unique pair index `{ studentId: 1, offeringId: 1 }` includes the shard key as its prefix, so MongoDB can enforce the pair uniqueness constraint across shards.

The course-offering shard key is `offeringId`, which targets offering lookups and capacity updates. Roster reads on `enrollments` filter by `offeringId` without `studentId`; these are expected to scatter-gather across enrollment shards. We accept that cost because transcript access is the largest individual operation class.

## Initial range distribution

After loading the deterministic dataset through `mongos`, run `scripts/configure_sharding.js` in `mongosh`. The script registers the two collections as sharded, chooses a median shard-key value for each, splits the initial range, and moves the upper range to the second shard. This avoids leaving the full initial dataset on one shard until later balancing activity.

Before sharding, the following indexes must exist:

- `courseOfferings`: `{ offeringId: 1 }` (unique)
- `enrollments`: `{ studentId: 1 }`
- `enrollments`: `{ studentId: 1, offeringId: 1 }` (unique)

The seeding script creates these indexes.

## Critical transaction impact

The confirmation transaction updates one `courseOfferings` document routed by `offeringId` and one `enrollments` document routed by `studentId`. These keys can map to different shards, so confirmation becomes a cross-shard transaction in Deliverable 2. We retain snapshot transaction read concern and majority+journaled commit write concern. We will measure the latency cost relative to the one-member replica-set baseline.

## Documentation references

- MongoDB Manual, Sharded Cluster Components: https://www.mongodb.com/docs/manual/core/sharded-cluster-components/
- MongoDB Manual, Choose a Shard Key: https://www.mongodb.com/docs/manual/core/sharding-choose-a-shard-key/
- MongoDB Manual, Shard Key Indexes: https://www.mongodb.com/docs/manual/core/sharding-shard-key-indexes/
- MongoDB Manual, Maintain Uniqueness in Sharded Clusters: https://www.mongodb.com/docs/manual/tutorial/maintain-uniqueness-in-sharded-clusters/
- MongoDB Manual, Transactions: https://www.mongodb.com/docs/manual/core/transactions/
