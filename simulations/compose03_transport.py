"""Bounded transport composition: PostgreSQL truth, JetStream delivery, Redis cache."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from compose03 import fingerprint, identity
from compose03_postgres import connect
from composition_helper import canonical

SUBJECT="compose03.events"
STREAM="COMPOSE03"
CONSUMER="observer-v1"


def initialize() -> None:
    with connect() as conn:
        conn.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def event(row: tuple) -> dict:
    return dict(zip(("event_id","tenant","command","version","kind"),row,strict=True))


def pending() -> list[dict]:
    with connect() as conn:
        rows=conn.execute("""SELECT e.key,e.tenant_id,e.command,e.version,e.kind
          FROM compose03_relational.events e LEFT JOIN compose03_transport.publication p ON p.event_key=e.key
          WHERE p.event_key IS NULL ORDER BY e.tenant_id,e.command,e.version""").fetchall()
    return [event(row) for row in rows]


async def publish(js, envelope: dict, *, persist_ack: bool=True, delivery_id: str|None=None) -> dict:
    """No acknowledgement record is written until JetStream acknowledges publication."""
    ack=await js.publish(SUBJECT,canonical(envelope).encode(),
                         headers={"Nats-Msg-Id":delivery_id or fingerprint(envelope)},timeout=2)
    if ack.stream!=STREAM or ack.seq<1:
        raise RuntimeError("Unexpected publication acknowledgement")
    if persist_ack:
        with connect() as conn:
            conn.execute("""INSERT INTO compose03_transport.publication(event_key,stream,stream_sequence)
              VALUES (%s,%s,%s) ON CONFLICT(event_key) DO NOTHING""",
              (envelope["event_id"],ack.stream,ack.seq))
    return {"stream":ack.stream,"sequence":ack.seq,"duplicate":bool(ack.duplicate)}


def apply(envelope: dict, *, delivery_attempt: int | None = None,
          max_deliver: int = 20) -> str:
    """Validate exact committed event and advance a contiguous consumer cursor atomically."""
    if delivery_attempt is not None and (
            type(delivery_attempt) is not int or delivery_attempt < 1
            or type(max_deliver) is not int or max_deliver < 1):
        raise ValueError("Positive delivery attempt and retry limit required")
    if not isinstance(envelope,dict) or set(envelope)!={"event_id","tenant","command","version","kind"}:
        return "invalid"
    if type(envelope["version"]) is not int or not all(isinstance(envelope[k],str) for k in
                                                        ("event_id","tenant","command","kind")):
        return "invalid"
    with connect() as conn:
        row=conn.execute("""SELECT key,tenant_id,command,version,kind
          FROM compose03_relational.events WHERE key=%s""",(envelope["event_id"],)).fetchone()
        if row is None or event(row)!=envelope:
            return "invalid"
        tenant,command,version=envelope["tenant"],envelope["command"],envelope["version"]
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                     (identity("transport",CONSUMER,tenant,command),))
        seen=conn.execute("SELECT 1 FROM compose03_transport.inbox WHERE consumer=%s AND event_key=%s",
                          (CONSUMER,envelope["event_id"])).fetchone()
        if seen:
            return "duplicate"
        previous=conn.execute("""SELECT version FROM compose03_transport.cursor
          WHERE consumer=%s AND tenant=%s AND command=%s""",(CONSUMER,tenant,command)).fetchone()
        if version!=(previous[0] if previous else 0)+1:
            if delivery_attempt is not None:
                conn.execute("""INSERT INTO compose03_transport.delivery_gap AS g
                  (consumer,event_key,attempts,status) VALUES (%s,%s,%s,%s)
                  ON CONFLICT(consumer,event_key) DO UPDATE SET
                    attempts=GREATEST(g.attempts,EXCLUDED.attempts),
                    status=CASE WHEN g.status='exhausted' THEN g.status ELSE EXCLUDED.status END""",
                  (CONSUMER,envelope["event_id"],delivery_attempt,
                   "exhausted" if delivery_attempt>=max_deliver else "deferred"))
            return "gap"
        conn.execute("INSERT INTO compose03_transport.inbox VALUES (%s,%s)",(CONSUMER,envelope["event_id"]))
        conn.execute("""INSERT INTO compose03_transport.cursor VALUES (%s,%s,%s,%s)
          ON CONFLICT(consumer,tenant,command) DO UPDATE SET version=EXCLUDED.version""",
          (CONSUMER,tenant,command,version))
        conn.execute("""UPDATE compose03_transport.delivery_gap SET status='resolved'
          WHERE consumer=%s AND event_key=%s""",(CONSUMER,envelope["event_id"]))
        return "applied"


async def consume_delivery(msg, *, max_deliver: int, delay: float = .25) -> dict:
    """Acknowledge only definitive outcomes; defer a gap after durable recording.

    The caller must configure the broker with the same max_deliver.
    Exhaustion is explicit and recoverable from committed PostgreSQL events.
    """
    if type(max_deliver) is not int or max_deliver < 1 or not 0 < delay <= 60:
        raise ValueError("Invalid bounded delivery policy")
    attempt=msg.metadata.num_delivered
    try:
        envelope=json.loads(msg.data)
    except (ValueError,UnicodeError):
        envelope=None
    result=apply(envelope,delivery_attempt=attempt,max_deliver=max_deliver)
    if result=="gap":
        if attempt>=max_deliver:
            await msg.term()
            action="exhausted"
        else:
            await msg.nak(delay=delay)
            action="deferred"
    else:
        await msg.ack_sync(timeout=2)
        action="acknowledged"
    return {"event":envelope,"disposition":result,"action":action,
            "deliveries":attempt,"stream_sequence":msg.metadata.sequence.stream}


def inspect_gaps() -> list[dict]:
    """Read-only gap evidence, including retained resolved/exhausted history."""
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        rows=conn.execute("""SELECT event_key,attempts,status FROM compose03_transport.delivery_gap
          WHERE consumer=%s ORDER BY event_key""",(CONSUMER,)).fetchall()
    return [dict(zip(("event_id","attempts","status"),r,strict=True)) for r in rows]


def reconcile_exhausted(*, limit: int = 100) -> list[str]:
    """Bounded replay of already received, exhausted events from durable truth.

    Invoke on restart and periodically. The normal apply transaction revalidates
    identity, deduplicates and serializes progress; no broker republication.
    """
    if type(limit) is not int or not 1<=limit<=1000:
        raise ValueError("Invalid reconciliation limit")
    with connect() as conn:
        rows=conn.execute("""SELECT e.key,e.tenant_id,e.command,e.version,e.kind
          FROM compose03_transport.delivery_gap g
          JOIN compose03_relational.events e ON e.key=g.event_key
          LEFT JOIN compose03_transport.cursor c ON c.consumer=g.consumer
            AND c.tenant=e.tenant_id AND c.command=e.command
          WHERE g.consumer=%s AND g.status='exhausted'
            AND e.version=COALESCE(c.version,0)+1
          ORDER BY e.tenant_id,e.command,e.version LIMIT %s""",(CONSUMER,limit)).fetchall()
    return [r[0] for r in rows if apply(event(r))=="applied"]


def cursor(tenant: str,command: str) -> int:
    with connect() as conn:
        row=conn.execute("""SELECT version FROM compose03_transport.cursor
          WHERE consumer=%s AND tenant=%s AND command=%s""",(CONSUMER,tenant,command)).fetchone()
        return row[0] if row else 0


def cache_key(tenant: str,command: str) -> str:
    return "compose03:cursor:"+fingerprint([CONSUMER,tenant,command])


def refresh_cache(client,tenant: str,command: str) -> int:
    """Rebuild from durable consumer progress. Cache never controls admission or execution."""
    version=cursor(tenant,command)
    # Serialize only cache publication; a delayed writer cannot overwrite a newer cursor.
    return int(client.eval("""local old=tonumber(redis.call('GET',KEYS[1]) or '0')
      local new=tonumber(ARGV[1])
      if new>old then redis.call('SET',KEYS[1],new) return new end
      return old""",1,cache_key(tenant,command),version))


def inspect() -> dict:
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        published=conn.execute("SELECT event_key,stream,stream_sequence FROM compose03_transport.publication ORDER BY event_key").fetchall()
        inbox=conn.execute("SELECT consumer,event_key FROM compose03_transport.inbox ORDER BY consumer,event_key").fetchall()
        cursors=conn.execute("SELECT consumer,tenant,command,version FROM compose03_transport.cursor ORDER BY consumer,tenant,command").fetchall()
    return {"publication":[list(r) for r in published],"inbox":[list(r) for r in inbox],
            "cursors":[list(r) for r in cursors]}
