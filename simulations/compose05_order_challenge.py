"""Exercise the same ordered saga contracts against actual PostgreSQL."""
import argparse
import os
from pathlib import Path
import unittest
from compose03_relational import initialize as init_base
from compose04_relational import WorkforceRelationalRepository, initialize
from compose03 import Admission, Lifecycle
from compose05 import Saga
from test_compose05 import OrderedSagaCases
from empirical_observer import write_receipt


class RelationalOrderCases(OrderedSagaCases):
    def setUp(self):
        # Each fixture has its own disposable schema, never a live database.
        from compose03_postgres import connect
        with connect() as conn:
            conn.execute("DROP SCHEMA IF EXISTS compose03_relational CASCADE")
        init_base()
        initialize()
        self.repo=WorkforceRelationalRepository()
        self.life=Lifecycle(self.repo)
        self.saga=Saga(self.repo)
        self.intent={"paid":False,"deadline":40,
            "effects":{k:{"id":k} for k in ("a","b","c","d")},
            "compensations":{k:{"undo":k} for k in ("a","b","c","d")},
            "effect_dependencies":{"a":[],"b":["a"],"c":["a"],"d":["b","c"]}}
        self.source=self.admit(self.intent,"forward")
        self.assertEqual(1,self.life.claim(self.source,"t","w"))

    def test_parallel_siblings(self):
        from concurrent.futures import ThreadPoolExecutor
        for key in ("a","b","c","d"):
            self.forward(key)
        self.stop()
        self.undo("d")
        with ThreadPoolExecutor(max_workers=2) as pool:
            children=list(pool.map(self.undo,("b","c")))
        self.assertEqual(2,len(set(children)))
        self.undo("a")
        self.assertEqual("resolved",Saga(WorkforceRelationalRepository()).aggregate(
            self.source,"t","p")["status"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(RelationalOrderCases)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    write_receipt(args.output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
        "evidence_class":"disposable_postgresql","tests":result.testsRun,
        "failures":[[str(t),e] for t,e in result.failures],
        "errors":[[str(t),e] for t,e in result.errors],"passed":result.wasSuccessful(),
        "limitations":["Synthetic effects and clock.","No actual process kill or provider proof.",
                       "Bounded four-node DAG; not cross-command saga ordering."]})
    raise SystemExit(0 if result.wasSuccessful() else 1)
