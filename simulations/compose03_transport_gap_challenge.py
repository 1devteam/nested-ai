"""T4: real persisted-publication gap, bounded retry and exhaustion recovery."""
from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

import nats
from nats.js.api import AckPolicy, ConsumerConfig, StorageType

from compose03 import Admission, Grant, Lifecycle, fingerprint
from compose03_relational import RelationalRepository, initialize as init_relational
from compose03_transport import (
    CONSUMER, STREAM, SUBJECT, consume_delivery, cursor, initialize,
    inspect, inspect_gaps, pending, publish, reconcile_exhausted,
)
from empirical_observer import write_receipt


async def run(output: Path) -> int:
    checks: list[dict] = []
    deliveries: list[dict] = []
    nc = None
    def check(name, expected, actual):
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":expected==actual})
        print(f"CHECK {name} passed={expected==actual}",flush=True)
        if expected != actual:
            raise AssertionError(name)
    try:
        init_relational()
        initialize()
        repo=RelationalRepository()
        admission, lifecycle=Admission(repo), Lifecycle(repo)
        intent={"paid":False,"deadline":40,"effects":{}}
        tenant="gap-proof"
        grant=Grant(tenant,"p",fingerprint(intent),30)
        nc=await asyncio.wait_for(nats.connect("nats://127.0.0.1:4222",
            connect_timeout=1,allow_reconnect=False,max_reconnect_attempts=1),timeout=5)
        js=nc.jetstream()
        await js.add_stream(name=STREAM,subjects=[SUBJECT],storage=StorageType.FILE)
        sub=await js.pull_subscribe(SUBJECT,durable=CONSUMER,stream=STREAM,
            config=ConsumerConfig(durable_name=CONSUMER,ack_policy=AckPolicy.EXPLICIT,
                                  ack_wait=2,max_deliver=3))
        async def receive():
            message=(await sub.fetch(1,timeout=5))[0]
            row=await consume_delivery(message,max_deliver=3,delay=1)
            deliveries.append(row)
            return row
        def new_command(token):
            key=admission.submit(tenant,"p",token,intent,grant)
            check(token+":admitted",True,key is not None)
            check(token+":claimed",1,lifecycle.claim(key,tenant,"worker"))
            return key,sorted((e for e in pending() if e["command"]==key),key=lambda e:e["version"])
        key, events=new_command("redelivery")
        before=repo.snapshot()
        original=await publish(js,events[1])
        check("gap_publication_recorded",True,events[1]["event_id"] in [r[0] for r in inspect()["publication"]])
        check("gap_not_pending",False,events[1] in pending())
        row=await receive()
        check("gap_disposition","gap",row["disposition"])
        check("gap_deferred","deferred",row["action"])
        check("gap_no_cursor_advance",0,cursor(tenant,key))
        check("gap_durable", [{"event_id":events[1]["event_id"],"attempts":1,"status":"deferred"}],inspect_gaps())
        await publish(js,events[0])
        # The first event has a full second to arrive before the delayed NAK.
        # Accept either delivery order, provided no cursor skips and original seq is reused.
        recovered=None
        for _ in range(4):
            row=await receive()
            if row["event"]==events[1] and row["disposition"]=="applied":
                recovered=row
                break
        check("gap_recovered",True,recovered is not None)
        check("original_stream_sequence",original["sequence"],recovered["stream_sequence"])
        check("actual_redelivery",True,recovered["deliveries"]>=2)
        check("contiguous_cursor",2,cursor(tenant,key))
        check("no_republication",2,(await js.stream_info(STREAM)).state.messages)
        check("gap_resolution_retained","resolved",inspect_gaps()[0]["status"])
        check("domain_unchanged",before,repo.snapshot())

        other, later=new_command("exhaustion")
        before=repo.snapshot()
        original2=await publish(js,later[1])
        for attempt in range(1,4):
            row=await receive()
            check(f"exhaustion_attempt_{attempt}",attempt,row["deliveries"])
            check(f"exhaustion_sequence_{attempt}",original2["sequence"],row["stream_sequence"])
            check(f"exhaustion_disposition_{attempt}","gap",row["disposition"])
            check(f"exhaustion_action_{attempt}","exhausted" if attempt==3 else "deferred",row["action"])
        check("exhausted_cursor_unchanged",0,cursor(tenant,other))
        gap=next(g for g in inspect_gaps() if g["event_id"]==later[1]["event_id"])
        check("exhaustion_durable",{"event_id":later[1]["event_id"],"attempts":3,"status":"exhausted"},gap)
        check("reconciliation_cannot_skip",[],reconcile_exhausted())
        await publish(js,later[0])
        row=await receive()
        check("predecessor_applied","applied",row["disposition"])
        check("predecessor_cursor",1,cursor(tenant,other))
        check("reconcile_original",[later[1]["event_id"]],reconcile_exhausted())
        check("reconcile_idempotent",[],reconcile_exhausted())
        check("exhausted_recovered_cursor",2,cursor(tenant,other))
        check("no_republication_after_exhaustion",4,(await js.stream_info(STREAM)).state.messages)
        check("both_gap_records_resolved",["resolved","resolved"],[r["status"] for r in inspect_gaps()])
        check("domain_unchanged_after_recovery",before,repo.snapshot())
        check("outbox_empty",[],pending())
        durable=inspect()
        check("all_publications",4,len(durable["publication"]))
        check("all_inbox",4,len(durable["inbox"]))
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "evidence_class":"disposable_postgresql_nats","checks":checks,"deliveries":deliveries,
            "transport_state":durable,"gaps":inspect_gaps(),"domain_state":repo.snapshot(),
            "limitations":["Single consumer, bounded test policy, synthetic domain effects.",
                "Periodic exhausted-gap reconciliation requires an external invocation.",
                "No production runtime or application authorization proof."],"passed":True})
        return 0
    except Exception as exc:
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "checks":checks,"deliveries":deliveries,"passed":False,
            "failure":{"type":type(exc).__name__,"message":str(exc)}})
        raise
    finally:
        if nc is not None:
            await nc.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    raise SystemExit(asyncio.run(run(parser.parse_args().output)))
