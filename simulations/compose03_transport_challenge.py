"""Actual NATS JetStream and Redis transport challenge with disposable services."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import platform
import subprocess
from time import perf_counter_ns

import nats
from nats.js.api import ConsumerConfig, AckPolicy, StorageType
import redis

from compose03 import Admission, Grant, Lifecycle, Scheduling, fingerprint
from compose03_postgres import connect
from compose03_relational import RelationalRepository, initialize as init_relational
from compose03_transport import (initialize,pending,publish,apply,cursor,refresh_cache,
                                 cache_key,inspect,STREAM,SUBJECT,CONSUMER)
from empirical_observer import write_receipt
from composition_helper import canonical


async def run(output: Path) -> int:
    init_relational()
    initialize()
    repo=RelationalRepository()
    a,l=Admission(repo),Lifecycle(repo)
    s=Scheduling(repo,a)
    checks,observations=[],[]
    def check(name,expected,actual):
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":expected==actual})
        print(f"CHECK {name} passed={expected==actual}",flush=True)
    async def timed(name,operation):
        start=perf_counter_ns()
        try:
            result=await operation()
        except Exception as exc:
            observations.append({"operation":name,"elapsed_ns":perf_counter_ns()-start,
                                 "result":None,"error":{"type":type(exc).__name__,"message":str(exc)}})
            raise
        observations.append({"operation":name,"elapsed_ns":perf_counter_ns()-start,"result":result,"error":None})
        return result
    async def docker(action,name):
        await asyncio.to_thread(subprocess.run,["docker",action,name],check=True,
                                stdout=subprocess.DEVNULL,timeout=30)
    async def open_nats():
        # A client connect_timeout bounds a socket attempt, not the whole retry loop.
        # Keep ownership of the client so timeout cleanup is explicit.
        client=nats.NATS()
        try:
            await asyncio.wait_for(client.connect("nats://127.0.0.1:4222",connect_timeout=1,
                allow_reconnect=False,max_reconnect_attempts=1,reconnect_time_wait=.1),timeout=3)
            return client
        except BaseException as original:
            # nats-py 2.9 can raise AttributeError on close after failed TCP setup.
            # Preserve the original error while reporting cleanup failure.
            try:
                await asyncio.wait_for(client.close(),timeout=1)
            except Exception as cleanup:
                original.add_note(f"NATS failed-connect cleanup: {type(cleanup).__name__}: {cleanup}")
                print(f"NATS failed-connect cleanup: {type(cleanup).__name__}: {cleanup}",flush=True)
            raise
    async def retry_connect():
        async with asyncio.timeout(15):
            while True:
                try:
                    return await open_nats()
                except (OSError,nats.errors.Error,TimeoutError):
                    await asyncio.sleep(.25)
    async def nats_unreachable():
        # Verify intentional outage without invoking an unbounded reconnecting client.
        try:
            _,writer=await asyncio.wait_for(asyncio.open_connection("127.0.0.1",4222),timeout=1)
        except (OSError,TimeoutError):
            return True
        writer.close()
        await writer.wait_closed()
        return False
    cache=redis.Redis(host="127.0.0.1",port=6379,socket_connect_timeout=1,socket_timeout=1,decode_responses=True)
    nc=None
    environment={}
    try:
        nc=await retry_connect()
        js=nc.jetstream()
        await js.add_stream(name=STREAM,subjects=[SUBJECT],storage=StorageType.FILE)
        sub=await js.pull_subscribe(SUBJECT,durable=CONSUMER,stream=STREAM,
            config=ConsumerConfig(durable_name=CONSUMER,ack_policy=AckPolicy.EXPLICIT,ack_wait=.5,max_deliver=20))
        environment={"python":platform.python_version(),"redis":cache.info("server")["redis_version"],
                     "nats":nc.connected_url.hostname}
        with connect() as conn:
            environment["postgres"]=conn.execute("SHOW server_version").fetchone()[0]
        intent={"paid":False,"deadline":40,"effects":{"e":{"target":"synthetic"}}}
        tenant="transport"
        grant=Grant(tenant,"p",fingerprint(intent),30)
        check("schedule_configured",True,s.configure(tenant,"job","p",1,intent))
        check("rollback_admission",None,s.submit(tenant,"job","p","manual","rolled",1,intent,grant,fault=True))
        check("rollback_no_outbox",[],pending())
        key=s.submit(tenant,"job","p","manual","slot",1,intent,grant)
        check("admission",True,key is not None)
        check("claim",1,l.claim(key,tenant,"w"))
        check("effect",True,l.effect(key,"w",1,"e",{"target":"synthetic"}))
        check("receipt",True,l.receipt(key,"w",1,"e","r","SUCCESS","digest"))
        check("finish",True,l.finish(key,"w",1,"artifact",True))
        domain_before=repo.snapshot()
        events=pending()
        check("outbox_versions",[1,2,3,4,5],[e["version"] for e in events])
        # Send a later version before the earlier one. Consumer must not advance.
        async def consume(*,ack=True):
            msg=(await sub.fetch(1,timeout=4))[0]
            envelope=json.loads(msg.data)
            result=apply(envelope)
            if ack:
                await msg.ack_sync(timeout=2)
            return {"event":envelope,"disposition":result,"deliveries":msg.metadata.num_delivered,
                    "stream_sequence":msg.metadata.sequence.stream}
        await timed("out_of_order_publish",lambda:publish(js,events[1],persist_ack=False,delivery_id="gap-probe"))
        row=await timed("out_of_order_receive",consume)
        check("gap_rejected","gap",row["disposition"])
        check("gap_cursor_unchanged",0,cursor(tenant,key))
        # Publication succeeds but acknowledgement is not recorded locally.
        first=await timed("publish_lost_local_ack",lambda:publish(js,events[0],persist_ack=False))
        check("still_pending_after_lost_ack",True,events[0] in pending())
        again=await timed("publish_retry",lambda:publish(js,events[0]))
        check("broker_duplicate_ack",True,again["duplicate"])
        check("broker_same_sequence",first["sequence"],again["sequence"])
        row=await timed("consume_without_ack",lambda:consume(ack=False))
        check("first_apply","applied",row["disposition"])
        row=await timed("redelivery_after_ack_timeout",consume)
        check("actual_redelivery",True,row["deliveries"]>=2)
        check("consumer_dedup","duplicate",row["disposition"])
        check("cursor_once",1,cursor(tenant,key))
        # A new transport message with the same domain identity must still deduplicate.
        await timed("force_duplicate_publish",lambda:publish(js,events[0],persist_ack=False,delivery_id="forced-duplicate"))
        row=await timed("force_duplicate_consume",consume)
        check("forced_duplicate_rejected","duplicate",row["disposition"])
        forged={**events[1],"kind":"forged"}
        await timed("forged_publish",lambda:js_publish_raw(js,forged))
        row=await timed("forged_consume",consume)
        check("forged_event_rejected","invalid",row["disposition"])
        # Stop NATS, commit new work, observe inability to connect, then restart.
        await nc.close()
        nc=None
        await docker("stop","compose03-nats")
        check("nats_unavailable",True,await nats_unreachable())
        start=perf_counter_ns()
        try:
            unexpected=await open_nats()
        except (OSError,nats.errors.Error,TimeoutError):
            unavailable=True
        else:
            unavailable=False
            await unexpected.close()
        elapsed=perf_counter_ns()-start
        observations.append({"operation":"bounded_failed_connect","elapsed_ns":elapsed,
                             "result":unavailable,"error":None})
        check("nats_client_fails_bounded",True,unavailable and elapsed<5_000_000_000)
        other=a.submit(tenant,"p","during-outage",intent,grant)
        check("domain_admission_during_nats_loss",True,other is not None)
        check("outage_event_pending",True,any(e["command"]==other for e in pending()))
        await docker("start","compose03-nats")
        start=perf_counter_ns()
        nc=await retry_connect()
        observations.append({"operation":"nats_reconnect","elapsed_ns":perf_counter_ns()-start,"result":True,"error":None})
        js=nc.jetstream()
        sub=await js.pull_subscribe(SUBJECT,durable=CONSUMER,stream=STREAM)
        check("durable_stream_survives_restart",True,(await js.stream_info(STREAM)).state.messages>=4)
        check("durable_consumer_cursor_survives",1,cursor(tenant,key))
        # Replay the complete committed backlog in per-command version order.
        for e in pending():
            await timed("backlog_publish",lambda e=e:publish(js,e))
            row=await timed("backlog_consume",consume)
            check("backlog_applied:"+e["event_id"],"applied",row["disposition"])
        check("outbox_drained",[],pending())
        check("primary_cursor",5,cursor(tenant,key))
        check("outage_cursor",1,cursor(tenant,other))
        check("cache_rebuild",5,refresh_cache(cache,tenant,key))
        check("cache_value","5",cache.get(cache_key(tenant,key)))
        # Redis loss cannot prevent a canonical command or durable consumer progress.
        await docker("stop","compose03-redis")
        try:
            cache.ping()
        except redis.RedisError:
            redis_unavailable=True
        else:
            redis_unavailable=False
        check("redis_unavailable",True,redis_unavailable)
        check("claim_during_cache_loss",1,l.claim(other,tenant,"w"))
        for e in pending():
            await timed("cache_loss_publish",lambda e=e:publish(js,e))
            row=await timed("cache_loss_consume",consume)
            check("cache_loss_apply","applied",row["disposition"])
        check("durable_cursor_without_redis",2,cursor(tenant,other))
        await docker("start","compose03-redis")
        start=perf_counter_ns()
        for _ in range(40):
            try:
                if cache.ping():
                    break
            except redis.RedisError:
                pass
            await asyncio.sleep(.25)
        else:
            raise RuntimeError("Redis did not recover")
        observations.append({"operation":"redis_reconnect","elapsed_ns":perf_counter_ns()-start,"result":True,"error":None})
        cache.delete(cache_key(tenant,key),cache_key(tenant,other))
        check("cache_missing_after_eviction",None,cache.get(cache_key(tenant,key)))
        check("cache_rebuilt_from_durable_cursor",5,refresh_cache(cache,tenant,key))
        check("outage_cache_rebuilt",2,refresh_cache(cache,tenant,other))
        final=repo.snapshot()
        check("transport_no_primary_mutation",True,all(final[t].get(k)==v for t in domain_before for k,v in domain_before[t].items()))
        durable=inspect()
        check("publication_count",len(final["events"]),len(durable["publication"]))
        check("inbox_count",len(final["events"]),len(durable["inbox"]))
        check("outbox_empty",[],pending())
        check("no_unexpected_errors",0,sum(r["error"] is not None for r in observations))
        body={"schema_version":1,"evidence_class":"disposable_postgresql_redis_nats",
              "revision":os.environ.get("SUBJECT_SHA","local-unpinned"),"environment":environment,
              "checks":checks,"observations":observations,"domain_state":final,"transport_state":durable,
              "limitations":["Single relay and consumer; no multi-relay contention proof.",
                 "File-backed broker restart, not host loss or cluster failover.",
                 "Synthetic event payload and logical clock; cursor projection, not full business read model.",
                 "No application integration or production authorization qualification."],
              "passed":all(c["passed"] for c in checks)}
        write_receipt(output,body)
        print(f"TRANSPORT checks={len(checks)} passed={sum(c['passed'] for c in checks)} observations={len(observations)}")
        for row in observations:
            print(f"TRANSPORT operation={row['operation']} elapsed_ms={row['elapsed_ns']/1e6:.3f}")
        return 0 if body["passed"] else 1
    except Exception as exc:
        write_receipt(output,{"schema_version":1,"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "evidence_class":"disposable_postgresql_redis_nats","environment":environment,
            "checks":checks,"observations":observations,"failure":{"type":type(exc).__name__,"message":str(exc)},
            "passed":False})
        raise
    finally:
        cache.close()
        if nc is not None:
            await nc.close()


async def js_publish_raw(js,envelope):
    ack=await js.publish(SUBJECT,canonical(envelope).encode(),timeout=2)
    return {"stream":ack.stream,"sequence":ack.seq}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    raise SystemExit(asyncio.run(run(p.parse_args().output)))
