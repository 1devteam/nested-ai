# COMPOSE-03 PRE-03 — structural challenge

Pinned subject 583f91cd321dd7fdf7816c53a714bcba17c78c6e. Nine additional probes executed against the exact Scheduler/request definitions extracted from simulations/design/sim03.mjs, candidate C; seven failed required behavior, two positive controls passed. Historical 30-case receipt remains unchanged. These are source-model executions, not application runtime or PostgreSQL evidence.

PC01–03: lost acknowledgement replay at cap, after pause, after deletion returns skipped despite existing command. PC04: equivalent UTC instants create two commands. PC05: unsupported trigger kind admitted. PC06: direct projection accepts success with boolean artifact and mutates command. PC07: projection accepts executing → queued with higher version absent authoritative recovery. PC08 unknown command rejected; PC09 ordinary duplicate returns same command.

## Design selection for next iteration (provisional)
- Separate authorized historical readback from new admission, enforce immutable occurrence/payload binding before returning an existing command. Never bypass tenant or principal authorization.
- Canonicalize timezone-aware scheduled instants and validate trigger kind; ambiguous local times require explicit disambiguation. Manual identity remains distinct.
- Scheduler owns configuration and occurrence records only. Canonical repository owns command transition, claim, effect and receipt truth. Scheduler reads committed versioned evidence, cannot write command state.
- Keep unique tenant/principal/idempotency binding alongside tenant/command identity. Use aggregate version plus legal transition and evidence predicates, not version alone.
- Lock schedule then command for joint admission; command-only operations must not acquire schedule locks in reverse order. Use post-lock database clock and bounded leases. Atomically commit occurrence, cap, command, inventory and event.
- Preserve separate historical model receipts and open SIM02-R01–R06. No production authority or paid effects. Real policy verification and complete state lifecycle remain outstanding.

Run node simulations/design/compose03_pre03.mjs. Exit success means reproduction of seven known failures and two controls, not qualification. No combined repository has been implemented or qualified.
