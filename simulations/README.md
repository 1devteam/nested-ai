# External bounded contract simulations

This is a Python standard-library reproduction of the 32-case source model in docs/development/evidence/s0/admission-contract-simulation.md, not the Nested runtime. No imports from backend, no provider or infrastructure calls. Current and narrow candidate are modeled; required invariants are proposed or domain-derived. Source/authority revisions are pinned in manifest.json. No claims of runtime reachability or qualification.

Run from repository root:

    python simulations/run.py --section SIM-01
    python simulations/run.py --all
    python simulations/run.py --reconcile
    python simulations/run.py --section SIM-08
    cd simulations && python -m unittest -v test_runner

Optional --output PATH isolates receipts. SIM-08 reads section receipts, checks exact scope, source and model fingerprints, detects missing/invalid receipts, and indexes shared contracts. It does not run section evaluators. Shared contracts are review candidates, not automatically proven conflicts. Individual model branches reproduce known facts; some are intentionally constant abstractions of unconditional writes. They are not independent tests of application code. The required invariant is the comparison target, not an implemented desired runtime. A successful runner exit means complete model receipts, not that the application satisfies the invariants.

Expected reproduction: 32 cases, current 3 matches, narrow 9 matches, 23 unresolved. Next phase: add independently executed real-source boundary probes and reviewed producer/consumer interface records, not simulated claims of actual effects.

## Active design qualification process

Before completing SIM-04, follow [progressive composition](COMPOSITION.md) and the [stage plan](composition-plan.json). This adds shared-state execution gates; the existing runner remains a historical source-model reproduction and does not implement those gates. SIM-04 completion is blocked until actual combined execution evidence exists.
