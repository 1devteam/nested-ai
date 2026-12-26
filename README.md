# Nested AI

**An artificial enterprise under development · 1DevTeam**

Nested repurposes the recovered OmniPath multi-agent codebase into an organization that can understand objectives, identify feasible work, allocate limited resources, execute authorized work, observe actual outcomes and improve its subsequent decisions. The goal is a self-financing enterprise with persistent organizational intelligence, not simply a collection of agents or a wrapper around an LLM.

## Where development stands

The recovered repository declares version 6.6.0. The native ILE integration is in [draft PR #30](https://github.com/1devteam/nested-ai/pull/30). The current engineering design and selected **guided TGSE SCALE-11** simulation are further ahead than that repository branch. They have not been merged or deployed.

Start with the [living project specification](PROJECT_SPEC.md) for exact source checkpoints, demonstrated capabilities and limitations. [Architecture](docs/ARCHITECTURE.md) explains the shared mechanisms and why they exist. [Development road](docs/READINESS_PLAN.md) gives the dependency-driven progression toward the target.

## Working with the repository

Select the actual source before interpreting instructions or running tests. The recovered source is a FastAPI application with agents, PostgreSQL, Redis, NATS, event/CQRS and governance components; historical OmniPath and Citadel names remain in code. The legacy mission route uses in-process background execution. Native durable execution described in the simulation is not a claim about the recovered checkout.

For local source inspection and tests:

```bash
git clone https://github.com/1devteam/nested-ai.git
cd nested-ai
git rev-parse HEAD
cat VERSION
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
bash run_tests.sh --unit-only
```

Integration tests require the appropriate isolated services and verified configuration. The current checkout provides staging/production Compose manifests; do not run a production deployment from a historical guide or unreviewed defaults. Never commit credentials or reset an existing data volume to make a test pass. See the [recovery and verification status](docs/RECOVERY_STATUS.md).

## Documentation and contributions

- [Documentation index](docs/README.md)
- [Historical archive](docs/archive/README.md)
- [Contribution practices](CONTRIBUTING.md)

Every selected simulation checkpoint must reconcile the project specification, changed architectural owners/contracts, and progression conditions before the next scale. Record actual evidence, superseded decisions, and open boundaries; do not equate simulated work or fixture receipts with production readiness or earnings.

The existing repository documentation describes the project as proprietary; no open-source license grant is asserted here.
