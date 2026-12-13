"""Actual database interruption and lock-wait probes for the coarse adapter."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import perf_counter_ns, sleep
import os
import argparse

import psycopg
from psycopg.types.json import Jsonb

from compose03 import Admission, Grant, fingerprint
from compose03_postgres import connect, initialize, PostgresRepository
from empirical_observer import measure, write_receipt


def run(output: Path) -> int:
    initialize()
    repo = PostgresRepository()
    a = Admission(repo)
    intent = {"paid":False,"deadline":40,"effects":{}}
    grant = Grant("t","p",fingerprint(intent),30)
    checks = []
    observations = []
    def check(name, expected, actual):
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":expected==actual})
    initial = repo.snapshot()
    # Real backend termination after a write and before commit.
    victim = connect()
    try:
        pid = victim.execute("SELECT pg_backend_pid()").fetchone()[0]
        staged = victim.execute("SELECT body FROM compose03_empirical.aggregate WHERE id=1 FOR UPDATE").fetchone()[0]
        key = a.stage(staged,"t","p","aborted",intent,grant)
        victim.execute("UPDATE compose03_empirical.aggregate SET body=%s WHERE id=1",(Jsonb(staged),))
        check("uncommitted_write_invisible",initial,repo.snapshot())
        with connect() as observer:
            termination = measure("terminate_backend","uncommitted",
                lambda:observer.execute("SELECT pg_terminate_backend(%s)",(pid,)).fetchone()[0])
        observations.append(termination)
        check("backend_terminated",True,termination["result"])
        try:
            victim.commit()
            rejected = False
        except psycopg.Error:
            rejected = True
        check("commit_rejected",True,rejected)
    finally:
        victim.close()
    recovery = measure("read_after_termination","uncommitted",repo.snapshot)
    observations.append(recovery)
    check("rollback_after_termination",initial,recovery["result"])
    # Actual committed state survives connection termination.
    victim = connect()
    try:
        pid = victim.execute("SELECT pg_backend_pid()").fetchone()[0]
        staged = victim.execute("SELECT body FROM compose03_empirical.aggregate WHERE id=1 FOR UPDATE").fetchone()[0]
        key = a.stage(staged,"t","p","committed",intent,grant)
        victim.execute("UPDATE compose03_empirical.aggregate SET body=%s WHERE id=1",(Jsonb(staged),))
        victim.commit()
        with connect() as observer:
            check("committed_backend_terminated",True,
                observer.execute("SELECT pg_terminate_backend(%s)",(pid,)).fetchone()[0])
    finally:
        victim.close()
    replay = measure("replay_after_termination","committed",
        lambda:a.submit("t","p","committed",intent,grant))
    observations.append(replay)
    check("committed_identity_preserved",key,replay["result"])
    check("one_committed_command",1,len(repo.snapshot()["commands"]))
    # Measure observed lock wait separately from connection establishment.
    locked, started = Event(), Event()
    def contender():
        with connect() as conn:
            pid = conn.execute("SELECT pg_backend_pid()").fetchone()[0]
            contender.pid = pid
            started.set()
            return measure("select_for_update","contender",
                lambda:bool(conn.execute("SELECT id FROM compose03_empirical.aggregate WHERE id=1 FOR UPDATE").fetchone()))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect() as holder:
            holder.execute("SELECT id FROM compose03_empirical.aggregate WHERE id=1 FOR UPDATE")
            future = pool.submit(contender)
            if not started.wait(5):
                raise TimeoutError("contender failed to start")
            # Confirm the server actually reports a blocked contender, not just a sleeping client.
            blocked = False
            with connect() as observer:
                for _ in range(100):
                    if holder.info.backend_pid in observer.execute(
                        "SELECT pg_blocking_pids(%s)",(contender.pid,)).fetchone()[0]:
                        blocked = True
                        break
                    sleep(.01)
            check("server_confirmed_lock_contention",True,blocked)
            holder.commit()
        row = future.result(timeout=15)
        observations.append(row)
        check("contender_acquired_lock",True,row["result"])
    check("unexpected_errors",0,sum(row["error"] is not None for row in observations))
    body={"schema_version":1,"evidence_class":"disposable_postgresql",
          "qualification":"BOUNDED_INTERRUPTION_PROBE","revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
          "checks":checks,"observations":observations,
          "limitations":["Coarse JSONB aggregate, not normalized storage.",
                         "Backend termination, not database server or host crash.",
                         "Read/replay timing includes connection establishment; lock query timing excludes it.",
                         "No provider, transport, or production operations."],
          "passed":all(c["passed"] for c in checks)}
    write_receipt(output,body)
    print(f"INTERRUPTION checks={len(checks)} passed={sum(c['passed'] for c in checks)}")
    for row in observations:
        print(f"INTERRUPTION operation={row['operation']} case={row['case_id']} elapsed_ms={row['elapsed_ns']/1e6:.3f}")
    return 0 if body["passed"] else 1


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    raise SystemExit(run(parser.parse_args().output))
