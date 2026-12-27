"""SIGKILL probes of the real repository commit, not simulated exceptions."""

import os, signal, subprocess, sys, tempfile, json, argparse
from pathlib import Path
from backend.core.execution.lifecycle import Admission, Grant, fingerprint
from backend.core.execution.repository import SQLiteCandidate
from backend.economy.treasury.paper import PaperTreasury
from .provider import FixtureProvider


class CommitInterruption:
    def __init__(self, connection, boundary):
        self.connection, self.boundary = connection, boundary

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def commit(self):
        if self.boundary == "after":
            self.connection.commit()
        print("commit-boundary:" + self.boundary, flush=True)
        os.kill(os.getpid(), signal.SIGKILL)


def intent():
    return {
        "paid": False,
        "deadline": 90,
        "effects": {"work": {"goal": "crash fixture"}},
        "paper_quote": {"book": "paper:USD", "max_cost_cents": 100},
    }


def child(path, mode, boundary):
    repo = SQLiteCandidate(path / "state.sqlite", mode, FixtureProvider(path / "provider.sqlite"))
    orig = repo.connect
    repo.connect = lambda: CommitInterruption(orig(), boundary)
    i = intent()
    Admission(repo).submit("a", "user", "task", i, Grant("a", "user", fingerprint(i), 99))


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    results = []
    for mode in ("aggregate", "partitioned"):
        for boundary in ("before", "after"):
            path = out / mode / boundary
            path.mkdir(parents=True)
            provider = FixtureProvider(path / "provider.sqlite")
            repo = SQLiteCandidate(path / "state.sqlite", mode, provider)
            assert repo.transact(
                lambda db: PaperTreasury.genesis(db, "a", 1000), scope=("paper", "a")
            )
            p = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "simulations.scale01.crash_probe",
                    "--child",
                    str(path.resolve()),
                    mode,
                    boundary,
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert p.returncode == -signal.SIGKILL and "commit-boundary:" + boundary in p.stdout, (
                p.returncode,
                p.stderr,
                p.stdout,
            )
            reopened = SQLiteCandidate(
                path / "state.sqlite", mode, FixtureProvider(path / "provider.sqlite")
            )
            s = reopened.snapshot()
            expected = int(boundary == "after")
            assert len(s["commands"]) == expected
            assert PaperTreasury.reserved(s, "a") == 100 * expected
            i = intent()
            g = Grant("a", "user", fingerprint(i), 99)
            k = Admission(reopened).submit("a", "user", "task", i, g)
            assert Admission(reopened).submit("a", "user", "task", i, g) == k
            assert (
                len(reopened.snapshot()["commands"]) == 1
                and PaperTreasury.reserved(reopened.snapshot(), "a") == 100
            )
            row = {
                "mode": mode,
                "boundary": boundary,
                "exit": p.returncode,
                "before_retry_commands": expected,
                "before_retry_reserve": 100 * expected,
                "after_retry_commands": 1,
                "after_retry_reserve": 100,
                "status": "PASS",
            }
            results.append(row)
            print(row, flush=True)
    (out / "receipt.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path)
    p.add_argument("--child", nargs=3)
    a = p.parse_args()
    if a.child:
        child(Path(a.child[0]), a.child[1], a.child[2])
    else:
        run(a.out)
