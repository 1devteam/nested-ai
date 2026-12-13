"""Bounded process-kill and graph scaling qualification on disposable PostgreSQL."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import multiprocessing as mp
import os
from pathlib import Path
import signal
from time import perf_counter_ns

from compose03 import Admission, Grant, Lifecycle, fingerprint, identity
from compose03_relational import initialize as init_base
from compose04_relational import WorkforceRelationalRepository, initialize
from compose05 import Saga
from empirical_observer import measure, summarize, write_receipt


def crash_worker(source, phase, pipe):
    """Kill the actual client at a witnessed transaction or execution boundary."""
    import compose03_relational as relational

    repo = WorkforceRelationalRepository()
    repo.now = 5
    saga, life = Saga(repo), Lifecycle(repo)
    intent = saga.proposal(source, "a", "crash", "p", 100)
    grant = Grant("crash", "p", fingerprint(intent), 90)

    def stop():
        pipe.send(("boundary", phase))
        # Parent terminates this process, not a simulated exception.
        signal.pause()

    if phase == "uncommitted_admission":
        original = relational.insert

        def insert(conn, table, row):
            original(conn, table, row)
            if table == "events":
                stop()

        relational.insert = insert

    child = saga.dispatch(source, "a", "crash", "p", 100, grant)
    if not child:
        raise RuntimeError("Compensation admission failed")
    if phase == "committed_admission":
        stop()
    if life.claim(child, "crash", "undo") != 1:
        raise RuntimeError("Claim failed")
    if phase == "committed_claim":
        stop()
    if not life.effect(child, "undo", 1, "compensate", intent["effects"]["compensate"]):
        raise RuntimeError("Effect intent failed")
    if phase == "committed_effect":
        stop()
    if phase == "uncommitted_receipt":
        original = relational.insert

        def insert_receipt(conn, table, row):
            original(conn, table, row)
            if table == "receipts":
                stop()

        relational.insert = insert_receipt
    if not life.receipt(child, "undo", 1, "compensate", "undo-" + source, "SUCCESS", "proof"):
        raise RuntimeError("Receipt failed")
    if phase == "committed_receipt":
        stop()
    if not life.finish(child, "undo", 1, "artifact", True):
        raise RuntimeError("Finish failed")
    if phase == "committed_finish":
        stop()
    raise RuntimeError("Unrecognized crash boundary")


def run(output):
    checks, observations, phases = [], [], []

    def check(name, expected, actual):
        passed = expected == actual
        checks.append({"id": name, "expected": expected, "actual": actual, "passed": passed})
        print(f"CHECK {name} passed={passed}", flush=True)
        if not passed:
            raise AssertionError(name)

    try:
        init_base()
        initialize()
        repo = WorkforceRelationalRepository()
        life, saga = Lifecycle(repo), Saga(repo)

        def prepare(tenant, token, graph):
            repo.now = 0
            intent = {"paid": False, "deadline": 100,
                      "effects": {key: {"id": key} for key in graph},
                      "compensations": {key: {"undo": key} for key in graph},
                      "effect_dependencies": graph}
            source = Admission(repo).submit(tenant, "p", token, intent,
                Grant(tenant, "p", fingerprint(intent), 90))
            check(token + ":admit", True, source is not None)
            check(token + ":claim", 1, life.claim(source, tenant, "forward"))
            for key in graph:  # fixtures are constructed in topological order
                check(token + ":effect:" + key, True,
                      life.effect(source, "forward", 1, key, {"id": key}))
                check(token + ":receipt:" + key, True,
                      life.receipt(source, "forward", 1, key, token + ":" + key, "SUCCESS", "proof"))
            check(token + ":cancel", True, life.cancel(source, tenant, "p", "stop"))
            repo.now = 5
            check(token + ":recover", True, life.recover(source))
            return source

        for phase in ("uncommitted_admission", "committed_admission", "committed_claim",
                      "committed_effect", "uncommitted_receipt", "committed_receipt", "committed_finish"):
            source = prepare("crash", phase, {"a": []})
            before = repo.snapshot()
            context = mp.get_context("spawn")
            parent, child_pipe = context.Pipe(duplex=False)
            process = context.Process(target=crash_worker, args=(source, phase, child_pipe))
            process.start()
            child_pipe.close()
            try:
                check(phase + ":signal", True, parent.poll(20))
                check(phase + ":boundary", ["boundary", phase], list(parent.recv()))
            finally:
                if process.is_alive():
                    process.kill()
                process.join(10)
                parent.close()
            check(phase + ":sigkill", -signal.SIGKILL, process.exitcode)
            reopened = WorkforceRelationalRepository()
            reopened.now = 5
            fresh = Saga(reopened)
            fresh_life = Lifecycle(reopened)
            token = identity("crash", "p", identity("saga-compensation", source, "a"))
            snapshot = reopened.snapshot()
            key = snapshot["keys"].get(token)
            check(phase + ":original_unchanged", before["commands"][source], snapshot["commands"][source])
            if phase == "uncommitted_admission":
                check(phase + ":rollback", before, snapshot)
            else:
                check(phase + ":committed_key", True, key is not None)
            intent = fresh.proposal(source, "a", "crash", "p", 100)
            grant = Grant("crash", "p", fingerprint(intent), 90)
            replay = fresh.dispatch(source, "a", "crash", "p", 100, grant)
            check(phase + ":replay", True, replay is not None and (key is None or replay == key))
            if phase in {"committed_claim", "committed_effect", "uncommitted_receipt", "committed_receipt"}:
                reopened.now = 10
                check(phase + ":recover", True, fresh_life.recover(replay))
            expected = {
                "uncommitted_admission": "compensation_pending",
                "committed_admission": "compensation_pending",
                "committed_claim": "compensation_pending",
                "committed_effect": "reconciliation_required",
                "uncommitted_receipt": "reconciliation_required",
                "committed_receipt": "compensation_pending",
                "committed_finish": "compensated",
            }[phase]
            check(phase + ":observation", expected, fresh.observe(source, "a", "crash", "p"))
            evidence = reopened.snapshot()
            undo_receipts = [r for r in evidence["receipts"].values() if r["command"] == replay]
            check(phase + ":receipt_count", int(phase in {"committed_receipt", "committed_finish"}),
                  len(undo_receipts))
            if phase == "committed_receipt":
                # The first process is dead. A replacement must reuse the
                # definitive receipt, not repeat the external effect.
                check(phase + ":replacement_generation", 2,
                      fresh_life.claim(replay, "crash", "replacement"))
                check(phase + ":stale_finish", False,
                      fresh_life.finish(replay, "undo", 1, "artifact", True))
                check(phase + ":duplicate_effect", False, fresh_life.effect(
                    replay, "replacement", 2, "compensate", intent["effects"]["compensate"]))
                check(phase + ":rewrite_receipt", False, fresh_life.receipt(
                    replay, "replacement", 2, "compensate", "undo-" + source, "SUCCESS", "proof"))
                check(phase + ":replacement_finish", True,
                      fresh_life.finish(replay, "replacement", 2, "artifact", True))
                check(phase + ":resolved_after_replacement", "compensated",
                      Saga(WorkforceRelationalRepository()).observe(source, "a", "crash", "p"))
                final = reopened.snapshot()
                check(phase + ":effects_immutable", evidence["effects"], final["effects"])
                check(phase + ":receipts_immutable", evidence["receipts"], final["receipts"])

        # Matched topology sizes, fixed logical clock, actual client round trips.
        # Wide fan-out permits parallel leaf compensation, then root reversal.
        for size in (8, 32, 64):
            for clients in (1, 8, 16):
                tenant = f"scale-{size}-{clients}"
                graph = {"root": [], **{f"leaf-{i}": ["root"] for i in range(size - 1)}}
                source = prepare(tenant, tenant, graph)
                check(tenant + ":root_blocked", None, saga.proposal(source, "root", tenant, "p", 100))

                def execute(effect):
                    intent = saga.proposal(source, effect, tenant, "p", 100)
                    if intent is None:
                        raise RuntimeError("Missing proposal")
                    key = saga.dispatch(source, effect, tenant, "p", 100,
                        Grant(tenant, "p", fingerprint(intent), 90))
                    if key is None or life.claim(key, tenant, "undo") != 1:
                        raise RuntimeError("Admission or claim")
                    if not life.effect(key, "undo", 1, "compensate", intent["effects"]["compensate"]):
                        raise RuntimeError("Effect")
                    if not life.receipt(key, "undo", 1, "compensate", "undo-" + effect, "SUCCESS", "proof"):
                        raise RuntimeError("Receipt")
                    if not life.finish(key, "undo", 1, "artifact", True):
                        raise RuntimeError("Finish")
                    return key

                start = perf_counter_ns()
                with ThreadPoolExecutor(max_workers=clients) as pool:
                    rows = list(pool.map(lambda e: measure("compensation", tenant + ":" + e,
                        lambda: execute(e)), list(graph)[1:]))
                rows.append(measure("compensation", tenant + ":root", lambda: execute("root")))
                elapsed = perf_counter_ns() - start
                observations.extend(rows)
                check(tenant + ":errors", 0, sum(r["error"] is not None for r in rows))
                check(tenant + ":unique", size, len({r["result"] for r in rows}))
                check(tenant + ":resolved", "resolved", saga.aggregate(source, tenant, "p")["status"])
                phases.append({"nodes": size, "clients": clients, "elapsed_ns": elapsed,
                               "effects_per_second": size * 1e9 / elapsed, "latency": summarize(rows)})
        write_receipt(output, {"revision": os.environ.get("SUBJECT_SHA", "local-unpinned"),
            "evidence_class": "disposable_postgresql", "checks": checks, "observations": observations,
            "phases": phases, "passed": True, "limitations": [
                "Actual client SIGKILL, not database server failure.",
                "Synthetic provider evidence and logical clock; no external effect.",
                "Single fan-out topology and one repetition per phase; no capacity claim.",
                "Committed receipt recovery includes replacement-worker continuation; synthetic verification remains bounded.",
                "Cross-command saga ordering and independent artifact verification outstanding."]})
        return 0
    except Exception as exc:
        write_receipt(output, {"revision": os.environ.get("SUBJECT_SHA", "local-unpinned"),
            "checks": checks, "observations": observations, "phases": phases, "passed": False,
            "failure": {"type": type(exc).__name__, "message": str(exc)}})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(run(parser.parse_args().output))
