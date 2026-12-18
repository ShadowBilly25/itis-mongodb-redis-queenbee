"""Dump, restore into an isolated temporary database, compare counts, then remove the copy."""
import argparse
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from pymongo import MongoClient


COLLECTIONS = ("hives", "inspections", "measures")


def counts(client, database):
    db = client[database]
    return {name: db[name].count_documents({}) for name in COLLECTIONS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore-db", default="queenbee_restore",
                        help="isolated target database; must not be the source database")
    parser.add_argument("--uri", default=os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"))
    parser.add_argument("--container", help="run mongodump/mongorestore with docker exec in this container")
    parser.add_argument("--container-uri", default="mongodb://127.0.0.1:27017",
                        help="MongoDB URI as seen from inside the container")
    args = parser.parse_args()
    if args.restore_db in {"admin", "config", "local", "queenbee"}:
        parser.error("--restore-db must name an isolated database, not the source/system database")

    client = MongoClient(args.uri, serverSelectionTimeoutMS=4000)
    if args.restore_db in client.list_database_names():
        parser.error(f"--restore-db already exists; choose an unused isolated database: {args.restore_db}")

    source_counts = counts(client, "queenbee")
    restore_attempted = False
    try:
        with tempfile.TemporaryDirectory(prefix="queenbee-mongodump-") as workdir:
            if args.container:
                archive = f"/tmp/queenbee-{uuid.uuid4().hex}.archive.gz"
                prefix = ["docker", "exec", args.container]
                source_uri = f"{args.container_uri.rstrip('/')}/queenbee"
                restore_uri = args.container_uri.rstrip("/")
            else:
                archive = str(Path(workdir) / "queenbee.archive.gz")
                prefix = []
                source_uri = f"{args.uri.rstrip('/')}/queenbee"
                restore_uri = args.uri.rstrip("/")

            try:
                subprocess.run([*prefix, "mongodump", f"--uri={source_uri}",
                                f"--archive={archive}", "--gzip"], check=True)
                restore_attempted = True
                subprocess.run([*prefix, "mongorestore", f"--uri={restore_uri}", f"--archive={archive}",
                                "--gzip", "--drop", "--nsFrom=queenbee.*",
                                f"--nsTo={args.restore_db}.*"], check=True)
                restored = counts(client, args.restore_db)
            finally:
                if args.container:
                    subprocess.run(["docker", "exec", args.container, "rm", "-f", archive], check=False)

        report = {"source_database": "queenbee", "restore_database": args.restore_db,
                  "mongodump": "ok", "mongorestore": "ok", "source_counts": source_counts,
                  "restored_counts": restored, "counts_match": source_counts == restored,
                  "verification_database_removed": True}
        print(report)
        if not report["counts_match"]:
            raise SystemExit("Restore verification failed: collection counts differ")
    finally:
        if restore_attempted:
            client.drop_database(args.restore_db)
        client.close()


if __name__ == "__main__":
    main()
