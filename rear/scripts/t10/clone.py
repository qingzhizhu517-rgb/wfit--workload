"""Clone the T09 acceptance schema on the dedicated 13306 MySQL instance."""
import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


def clone(connection, destination):
    if not __debug__:
        raise RuntimeError("Run the isolated clone script with assertions enabled")
    source = "wfit_t09_20261119"
    assert re.fullmatch(r"wfit_t10_\d{8}(?:_r\d+)?", destination)
    config = json.loads(connection.read_text())
    assert (config["host"], config["port"]) == ("127.0.0.1", 13306)
    environment = dict(os.environ, MYSQL_PWD=config["password"])
    flags = ["--no-defaults", "--protocol=TCP", "-h127.0.0.1", "-P13306",
             "-u" + config["user"]]

    def query(database, statement):
        return subprocess.run(["mysql", *flags, "-NBr", database], input=statement,
                              text=True, env=environment, capture_output=True,
                              check=True, timeout=30).stdout.strip()

    def dump(database):
        return subprocess.run(["mysqldump", *flags, "--single-transaction", "--skip-lock-tables",
                               "--no-tablespaces", "--set-gtid-purged=OFF", "--skip-dump-date",
                               "--order-by-primary", database], env=environment, capture_output=True,
                              check=True, timeout=60).stdout

    port, version, directory, current = query(source, "SELECT @@port,@@version,@@datadir,DATABASE()").split("\t")
    assert port == "13306" and current == source
    assert Path(directory).resolve() == Path(config["datadir"]).resolve()
    assert not query(source, f"SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='{destination}'")
    collation = query(source, "SELECT DEFAULT_COLLATION_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=DATABASE()")
    assert re.fullmatch(r"utf8mb4_\w+", collation)
    content = dump(source)
    assert not re.search(rb"(?im)^\s*(USE\b|CREATE DATABASE\b|DROP DATABASE\b)", content)
    query(source, f"CREATE DATABASE `{destination}` CHARACTER SET utf8mb4 COLLATE {collation}")
    assert query(destination, "SELECT CONCAT(@@port,':',DATABASE())") == f"13306:{destination}"
    subprocess.run(["mysql", *flags, destination], input=content, env=environment,
                   capture_output=True, check=True, timeout=60)

    def fingerprint(sql):
        normalized = re.sub(rb"(?m)^-- Host:[^\r\n]*", b"-- Host: local", sql)
        return hashlib.sha256(normalized).hexdigest()

    before, after, target = map(fingerprint, (content, dump(source), dump(destination)))
    assert before == after == target
    table_count = int(query(destination, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()"))
    return dict(source=source, target=destination, mysql_version=version, port=int(port),
                table_count=table_count, source_before=before, source_after=after, target_before=target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connection", type=Path, required=True)
    parser.add_argument("--destination", required=True)
    args = parser.parse_args()
    print(json.dumps(clone(args.connection, args.destination), indent=2))
