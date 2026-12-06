"""Initialize the one-member replica set used by the baseline MongoDB node."""
from __future__ import annotations

import os
import sys
import time

from pymongo import MongoClient
from pymongo.errors import PyMongoError

DIRECT_URI = os.getenv("MONGO_DIRECT_URI", "mongodb://localhost:27017/?directConnection=true")
REPLICA_HOST = os.getenv("REPLICA_HOST", "mongodb:27017")
REPLICA_SET = os.getenv("REPLICA_SET", "rs0")


def main() -> int:
    client = MongoClient(DIRECT_URI, serverSelectionTimeoutMS=5_000)
    try:
        client.admin.command("ping")
        hello = client.admin.command("hello")
        if hello.get("setName") == REPLICA_SET:
            print(f"Replica set {REPLICA_SET} is already initialized.")
        else:
            try:
                result = client.admin.command(
                    "replSetInitiate",
                    {
                        "_id": REPLICA_SET,
                        "members": [{"_id": 0, "host": REPLICA_HOST}],
                    },
                )
                print(f"Replica-set initiation requested: {result}")
            except PyMongoError as exc:
                # A simultaneous/repeated initialization can report AlreadyInitialized.
                refreshed = client.admin.command("hello")
                if refreshed.get("setName") != REPLICA_SET:
                    raise exc
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                status = client.admin.command("hello")
                if status.get("isWritablePrimary"):
                    print(f"{REPLICA_SET} is PRIMARY at {REPLICA_HOST}.")
                    return 0
            except PyMongoError:
                pass
            time.sleep(1)
        raise TimeoutError("Replica set did not elect a primary within 60 seconds.")
    except Exception as exc:  # noqa: BLE001 - CLI should report actionable startup errors.
        print(f"Replica-set initialization failed: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
