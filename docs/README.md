# Nested AI — Documentation index

Start with the current engineering model, not a historical version label. **2026-12-26:** the selected guided SCALE-11 simulation is ahead of the recovered repository; implementation, test evidence, planned direction and deployment status must stay separate.

## Active documentation (one owner per purpose)

| Read | Owns |
|---|---|
| [README](../README.md) | Identity, entry point, safe source/test orientation |
| [PROJECT_SPEC](../PROJECT_SPEC.md) | Destination, source and evidence identities, current capability scope |
| [ARCHITECTURE](ARCHITECTURE.md) | Responsibility map, architectural decisions and future integration seams |
| [READINESS_PLAN](READINESS_PLAN.md) | Dependency-ordered progression and qualification boundaries |
| [RECOVERY_STATUS](RECOVERY_STATUS.md) | Recovered repository and draft integration/release distinction |
| [Native ILE integration](https://github.com/1devteam/nested-ai/blob/ef6ee15ab84a9441c725fa9ad5168313c5e52731/docs/NESTED-ILE-INTEGRATION.md) and [resource lifecycle](https://github.com/1devteam/nested-ai/blob/ef6ee15ab84a9441c725fa9ad5168313c5e52731/docs/ILE-RESOURCE-LIFECYCLE.md) | Exact PR #30 source-specific integration documentation |
| [Archive](archive/README.md) | Pre-SCALE-11 planning and evidence, preserved originals |

## Reference-only guides

These examples remain useful for understanding earlier interfaces, not as verified current runtime instructions. Each legacy page is marked accordingly. Confirm exact branch/API/configuration before use.

- [Developer guide](developer_guide/README.md), [user guide](user_guide/README.md), [operations runbooks](ops_runbooks/README.md)
- [API reference](api/README.md) (historical generated snapshot; live/current OpenAPI takes precedence)
- [Testing guide](TESTING_GUIDE.md), [environment setup](../ENV_SETUP_README.md), [secrets](SECRETS_MANAGEMENT_GUIDE.md)
- [LLM providers](LLM_PROVIDER_GUIDE.md), [multi-model strategy](MULTI_MODEL_LLM_GUIDE.md)
- [Examples](../examples/README.md), [alert runbooks](../monitoring/ALERT_RUNBOOKS.md), [phase-one testing](../tests/PHASE1_README.md)

[Changelog](../CHANGELOG.md), [PRIDE principles](../PRIDE_EVOLUTION.md) and [contribution conventions](../CONTRIBUTING.md) are retained as history/practice, not current capability declarations. Static artifacts under docs/api and architecture.png are historical snapshots.

## Keeping the model aligned

A selected checkpoint supersedes only the specific documented behavior and exact source it proves. In the same development packet, update **PROJECT_SPEC** source and capability statements; **ARCHITECTURE** for changed owners, shared mechanisms, downstream/future contracts and rationale; **READINESS_PLAN** for evidence-based progression. Update recovery status only after a change in actual repository or deployment. Update the Drive's existing target architecture/development road/ownership and forward-contract registers where applicable; keep the selected simulation evidence distinct. Do not introduce a second living specification. Preserve superseded documents in the archive instead of silently changing dated results.
