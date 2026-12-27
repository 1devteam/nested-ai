"""Delivery projection over canonical execution events using the existing NATS bus."""

import json
from nats.errors import TimeoutError as NATSTimeout


class ExecutionDelivery:
    def __init__(self, repo, application, bus, namespace):
        self.repo, self.application, self.bus, self.namespace = repo, application, bus, namespace
        self.stream = self.subject = self.subscription = None
        self.observed = []

    async def connect(self):
        self.stream, self.subject, self.subscription = await self.bus.execution_stream(
            self.namespace
        )

    async def publish_pending(self, *, stop_after_broker=False):
        count = 0
        for tenant in sorted(self.repo.tenants):
            for event_id, event in self.repo.pending_events(tenant):
                ack = await self.bus.publish_execution_hint(self.stream, self.subject, event_id)
                self.observed.append(
                    {"event": event_id, "seq": ack.seq, "duplicate": bool(ack.duplicate)}
                )
                if stop_after_broker:
                    return count
                self.repo.acknowledge_publication(tenant, event_id, ack.stream, ack.seq)
                count += 1
        return count

    async def consume(self, *, leave_unacked=False):
        messages = []
        while True:
            try:
                batch = await self.subscription.fetch(128, timeout=0.15)
            except NATSTimeout:
                break
            messages.extend(batch)
            if len(batch) < 128:
                break
        ids = []
        for message in messages:
            try:
                data = json.loads(message.data)
                event_id = data["event_id"]
                if isinstance(event_id, str) and len(event_id) < 4096:
                    ids.append(event_id)
            except (ValueError, KeyError, TypeError):
                pass
        if ids:
            result = await self.application.drain(mode="event", deliveries=ids)
        else:
            result = []
        if not leave_unacked:
            for message in messages:
                await message.ack_sync(timeout=2)
        return result

    async def tick(self):
        await self.publish_pending()
        return await self.consume()

    async def recover(self):
        # Broker loss must not prevent authoritative durable recovery.
        return await self.application.drain(mode="scan")
