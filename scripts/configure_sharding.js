// Run this in mongosh connected to a mongos AFTER loading the dataset and adding two shards.
// The source collections must already have these supporting indexes:
//   courseOfferings: { offeringId: 1 }
//   enrollments: { studentId: 1 }
//   enrollments: unique { studentId: 1, offeringId: 1 }

const databaseName = "university_enrollment";
const namespaceCourseOfferings = `${databaseName}.courseOfferings`;
const namespaceEnrollments = `${databaseName}.enrollments`;

const shardDocs = db.getSiblingDB("config").shards.find().sort({ _id: 1 }).toArray();
if (shardDocs.length < 2) {
  throw new Error("Register at least two shards before running this script.");
}
const primaryShard = shardDocs[0]._id;
const secondaryShard = shardDocs[1]._id;

sh.enableSharding(databaseName);
sh.movePrimary(databaseName, primaryShard);

sh.shardCollection(namespaceCourseOfferings, { offeringId: 1 });
sh.shardCollection(namespaceEnrollments, { studentId: 1 });

function splitMedianAndMove(namespace, collectionName, shardKeyField) {
  const collection = db.getSiblingDB(databaseName).getCollection(collectionName);
  const count = collection.countDocuments({});
  if (count < 2) {
    throw new Error(`Not enough documents in ${namespace} to split.`);
  }
  const middle = collection
    .find({}, { _id: 0, [shardKeyField]: 1 })
    .sort({ [shardKeyField]: 1 })
    .skip(Math.floor(count / 2))
    .limit(1)
    .toArray()[0][shardKeyField];

  sh.splitAt(namespace, { [shardKeyField]: middle });
  sh.moveChunk(namespace, { [shardKeyField]: middle }, secondaryShard);
  print(`${namespace}: split at median ${shardKeyField} and moved upper range to ${secondaryShard}`);
}

splitMedianAndMove(namespaceCourseOfferings, "courseOfferings", "offeringId");
splitMedianAndMove(namespaceEnrollments, "enrollments", "studentId");

print("Sharding configuration complete. Run sh.status() to inspect the result.");
