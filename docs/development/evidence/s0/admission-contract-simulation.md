# S0.4 — Admission and execution contract model

Date: 2026-12-03 (US Central). Source subject: bd0943c5eefc2baafbdcfa93f9ec358da3ee2e6c; PR15 candidate. Proposed target authority: PR13 01cd7f2f4a344b952b9243884c9b827680b00460, ARCHITECTURE.md, CONTRACTS.md, QUALIFICATION.md. Frozen application baseline d00604ed remains separate. This is an executed deterministic abstraction of source branches, not application execution, integration tests, a GRAFT reconstruction, or a proof of reachability. The model tests conditional behavior if each path is invoked; workforce/revenue constructor failures and missing campaign bindings may prevent real entry. No provider, money, tool or network action. No application edits. No inference of frequency or likelihood from counts.

## Model boundary

Current = PR15 source logic. Narrow = hypothetical route-only precommit availability check, postcommit unavailable executor -> failed if DB writable, lowercase callback projection (REJECTED -> failed with reason). Other paths unchanged. Narrow does not add cancellation fencing, durable commands, idempotency, task-scoped callback or common dispatch. Expected = local required invariant from domain or proposed PR13 target, not an implemented third candidate. Some expected states require S1/S2 and owner decisions D01–D03. A direct rejection mapping is provisional because existing enum lacks rejected; preserve explicit reason and do not change raw executor outcome. No claim that availability implies authorization, treasury reservation, provider readiness or safe execution.

## Executed scenario matrix

| ID | Scenario | Current model | Narrow model | Required invariant | Evidence / assumption |
|---|---|---|---|---|---|
| A01 | executor absent before admission | pending | refused_503_no_commit | refused_503_no_commit | T01 reproduced; route:118–315 |
| A02 | executor lost after commit; DB writable | pending | failed | failed | T01 derived timing case; DB write assumed possible |
| A03 | normal successful callback | COMPLETED | completed | completed | EX03; executor return and callback; no actual mission success assumed |
| A04 | guardian rejection callback | REJECTED | failed_with_reason | failed_with_reason | EX03; rejection mapped to failed in existing enum |
| A05 | executor error callback | FAILED | failed | failed | EX03; executor ERROR result with FAILED callback |
| A06 | post-admission dependency and DB loss | pending | pending | recoverable_durable_command | N06; crash/recovery target not implemented |
| A07 | process crash between commit and dispatch | pending | pending | recoverable_durable_command | N06; hypothetical timing, no crash reproduction |
| A08 | same logical client request retried | distinct_generated_ids | distinct_generated_ids | same_logical_id | C03/N06; UUID generation, no idempotency key shown |
| A09 | late RUNNING callback after cancelled | RUNNING | running | cancelled | C03; existing callback writes status unconditionally |
| A10 | cancel after uppercase COMPLETED callback | cancel_allowed | reject_terminal_cancel | reject_terminal_cancel | C03; cancel guards only lowercase states |
| B01 | executor returns REJECTED | success | success | failed | T05 reproduced |
| B02 | executor returns ERROR | success | success | failed | T05 reproduced |
| B03 | executor returns FAILED | success | success | failed | T05 reproduced |
| B04 | executor returns SUCCESS | success | success | success | T05 positive control |
| B05 | executor returns no result | success | success | failed | EX05; missing result default COMPLETED |
| B06 | scheduled fire has no corresponding mission row created in trigger | generated_id_no_row_in_trigger | generated_id_no_row_in_trigger | durable_identity_before_dispatch | N06; trigger source only |
| C01 | failed predecessor before dependent | dispatch | dispatch | blocked | EX04; actual _execute_plan adds all dispatched IDs |
| C02 | successful predecessor before dependent | dispatch | dispatch | dispatch | EX04 positive model control |
| C03 | plan references later node | edge_dropped | edge_dropped | preserve_or_reject_edge | EX04; only earlier IDs resolved |
| C04 | two workforce attempts | new_mission_id_each_attempt | new_mission_id_each_attempt | stable_command_distinct_attempts | N06/N07; new UUID per attempt |
| C05 | workforce dispatch omits parent cap | budget_argument_omitted | budget_argument_omitted | explicit_child_cap | N07; no budget kwarg, other enforcement unknown |
| D01 | executor returns REJECTED | advance | advance | stop | EX07; _execute_step only exception signals failure |
| D02 | executor returns ERROR | advance | advance | stop | EX07; same mechanism |
| D03 | executor raises | stop | stop | stop | EX07 positive model control |
| D04 | compensation writes status | CANCELLED_unconditional_if_row_exists | CANCELLED_unconditional_if_row_exists | cancelled_if_effect_definitively_stopped | C03; direct unconditional uppercase write conditional on row exists |
| D05 | successful executor output under output field | (empty) | (empty) | synthetic draft | EX07; draft reads result instead |
| D06 | executor returns negative validation under output | approve | approve | deny | EX06; absent result defaults approved |
| D07 | malformed legacy result | approve | approve | deny | EX06; parse default approve |
| E01 | invalid model JSON | approve | approve | deny | EX06; _validate_mission parse fallback is_safe true |
| E02 | one branch raises, another returns output | SUCCESS | SUCCESS | non_success | EX03; gather(return_exceptions=True), success unconditionally |
| E03 | all branches raise | SUCCESS | SUCCESS | non_success | EX03; same mechanism |
| E04 | event append fails after successful work | success_without_event | success_without_event | explicit_missing_durable_evidence | C04; append errors logged nonfatal |

Model counts: 32 selected scenarios; current 3 exact matches; narrow 9 exact matches; improved A01, A02, A03, A04, A05, A10; remaining 23. These are scenario comparisons, not application test scores or representative sample statistics. Positive controls B04/C02/D03 are deliberately included. A10 improves only for a newly normalized completed record; historical uppercase rows remain unresolved. A09 still fails: changing case does not enforce terminal-state fencing. A06 assumes no durable recovery, not a measured outage. A08 assumes retry of identical request, not an actual duplicate execution. C05 establishes omitted argument only, not proven overspend. C04 separates logical ID from attempts; no claim of actual duplicate provider effects. E04 requires missing-evidence visibility and durable recovery; a successful work result is not necessarily a verified durable success.

## Source owners and consumers

- backend/api/routes/missions.py:118–315 admission and background status projection; later CRUD/start/complete/fail/cancel also write mission state. DB model backend/database/models.py Mission.status is String; domain backend/models/domain/mission.py defines lowercase enum. Frontend MissionsPage/MissionDetailPage expect mission_id/goal and active executing/planning; actual API id/objective/running. CLI and performance projections also require consumer review. Do not globally alter status strings without migration.
- backend/orchestration/mission_executor.py:48–85 shared callback; :87–291 executor outcomes, callback and event append; :293–362 parse fallback; swarm method returns SUCCESS even after gathered exceptions; marketplace charge/reward and governance hooks are downstream. Current callback receives mission ID and does not itself capture tenant-specific state; cross-tenant callback misattribution is not proven. Do not add tenant-specific closure to global mutable callback. Permanent per-attempt projection belongs S1.
- backend/core/scheduler/scheduler_service.py:402–526 direct dispatch; generated mission ID; last_run_status always success on nonraising result. Scheduler and DB consumers need canonical admission; scheduler currently starts during lifespan, so risk cannot be ignored for a database containing active schedules.
- backend/orchestration/workforce_coordinator.py:330–568 forward edges dropped, failed ready nodes added to completed_ids, new UUID on each retry, budget kwarg omitted. Constructor mismatch currently observed from source; no runtime reachability conclusion. Preserve coordinator as planning/coordination owner, not separate command authority.
- backend/core/saga/saga_orchestrator.py:159–210 exception-only step success, :347–480 mission reservation/execution/compensation, :925–1005 campaign result mismatch and permissive validation. Saga is compensation coordinator, not independent mission-state or treasury authority. Campaign route expects app.state.mission_executor not established by current main. Do not wire unavailable campaign path open just to satisfy readiness.
- backend/economy/resource_marketplace.py and backend/api/routes/economy.py independent credit owners (T09/T10). No paid work or financial qualification. NATS/Redis are transport/cache in target, not command truth. Existing observation/proof architecture proposed in PR13 is separate from runtime decision ownership.

## Decision

1. Narrow route guard is necessary but insufficient. Do not promote it as a complete execution fix. Limit S0.4 to fail-closed entry containment, truthful readiness and tested resource lifecycle, with unsafe used paths unavailable under existing approved policy. Reject absent executor before commit; if executor lost before dispatch, conditional tenant/ID/pending failure update and explicitly report persistence failure. Avoid holding stale handles. Do not change global outcome vocabulary or add a competing runtime. If no safe existing policy mechanism is established, leave path unqualified and do not expose it.
2. Newly confirmed source hazards: Guardian malformed response auto-approval; scheduler false success; workforce failed predecessor unlock; saga exception-only success and campaign fail-open; swarm partial/all failure reported SUCCESS. These are nondeferrable for paths exposed/used, but not grounds to build all S1/S2 early. Contain before actual mission execution, qualify against negative controls. Source-only conditional behavior, not actual external effects.
3. S1 implement C01/C03/C04/C06/C07 and N05–N07 in dependency order: existing governance -> canonical admission -> durable command/attempt -> existing executor -> result projection/outbox. Scheduler/workforce/saga become consumers, with stable identity, required-success DAG, explicit outcome, fencing and tenant predicate. Do not change executor status enum globally in S0. S2 treasury/receipt/reconciliation with one authority. Frontend/API projection moves with S1 contract.
4. Verification sequence: (a) negative/positive admission and authorization tests with disposable DB and no provider; (b) executor failure-before/after dispatch and persistence failure; (c) source/graph reverse consumers and new matched candidate tests; (d) approved S1 common command contract and multi-entry parity, crash/lease/cancel/duplicate, scheduler uniqueness, DAG failures, saga compensation, observer independent proof. E0 remains OPEN; actual deployment and D01–D03 unresolved. No merge or deployment.

## Reproduction

Pure JavaScript abstraction executed for this record. Run with Node; assertions check model consistency only. Inputs are explicit synthetic scenarios. No runtime dependencies.

```js
const cases = [
  [
    "A01",
    "direct",
    "executor absent before admission",
    {
      "available": false,
      "dispatch": false
    },
    "refused_503_no_commit",
    "T01 reproduced; route:118–315"
  ],
  [
    "A02",
    "direct",
    "executor lost after commit; DB writable",
    {
      "available": true,
      "dispatch": false
    },
    "failed",
    "T01 derived timing case; DB write assumed possible"
  ],
  [
    "A03",
    "direct",
    "normal successful callback",
    {
      "available": true,
      "dispatch": true,
      "outcome": "SUCCESS"
    },
    "completed",
    "EX03; executor return and callback; no actual mission success assumed"
  ],
  [
    "A04",
    "direct",
    "guardian rejection callback",
    {
      "available": true,
      "dispatch": true,
      "outcome": "REJECTED"
    },
    "failed_with_reason",
    "EX03; rejection mapped to failed in existing enum"
  ],
  [
    "A05",
    "direct",
    "executor error callback",
    {
      "available": true,
      "dispatch": true,
      "outcome": "ERROR"
    },
    "failed",
    "EX03; executor ERROR result with FAILED callback"
  ],
  [
    "A06",
    "direct",
    "post-admission dependency and DB loss",
    {
      "available": true,
      "dispatch": false,
      "db": false
    },
    "recoverable_durable_command",
    "N06; crash/recovery target not implemented"
  ],
  [
    "A07",
    "direct",
    "process crash between commit and dispatch",
    {
      "available": true,
      "crash": true
    },
    "recoverable_durable_command",
    "N06; hypothetical timing, no crash reproduction"
  ],
  [
    "A08",
    "duplicate",
    "same logical client request retried",
    {},
    "same_logical_id",
    "C03/N06; UUID generation, no idempotency key shown"
  ],
  [
    "A09",
    "cancel",
    "late RUNNING callback after cancelled",
    {},
    "cancelled",
    "C03; existing callback writes status unconditionally"
  ],
  [
    "A10",
    "cancel_terminal",
    "cancel after uppercase COMPLETED callback",
    {},
    "reject_terminal_cancel",
    "C03; cancel guards only lowercase states"
  ],
  [
    "B01",
    "scheduler",
    "executor returns REJECTED",
    {
      "outcome": "REJECTED"
    },
    "failed",
    "T05 reproduced"
  ],
  [
    "B02",
    "scheduler",
    "executor returns ERROR",
    {
      "outcome": "ERROR"
    },
    "failed",
    "T05 reproduced"
  ],
  [
    "B03",
    "scheduler",
    "executor returns FAILED",
    {
      "outcome": "FAILED"
    },
    "failed",
    "T05 reproduced"
  ],
  [
    "B04",
    "scheduler",
    "executor returns SUCCESS",
    {
      "outcome": "SUCCESS"
    },
    "success",
    "T05 positive control"
  ],
  [
    "B05",
    "scheduler",
    "executor returns no result",
    {
      "outcome": null
    },
    "failed",
    "EX05; missing result default COMPLETED"
  ],
  [
    "B06",
    "scheduler_identity",
    "scheduled fire has no corresponding mission row created in trigger",
    {},
    "durable_identity_before_dispatch",
    "N06; trigger source only"
  ],
  [
    "C01",
    "dag",
    "failed predecessor before dependent",
    {
      "predecessor": "FAILED"
    },
    "blocked",
    "EX04; actual _execute_plan adds all dispatched IDs"
  ],
  [
    "C02",
    "dag",
    "successful predecessor before dependent",
    {
      "predecessor": "SUCCESS"
    },
    "dispatch",
    "EX04 positive model control"
  ],
  [
    "C03",
    "forward_edge",
    "plan references later node",
    {},
    "preserve_or_reject_edge",
    "EX04; only earlier IDs resolved"
  ],
  [
    "C04",
    "retry",
    "two workforce attempts",
    {},
    "stable_command_distinct_attempts",
    "N06/N07; new UUID per attempt"
  ],
  [
    "C05",
    "budget",
    "workforce dispatch omits parent cap",
    {},
    "explicit_child_cap",
    "N07; no budget kwarg, other enforcement unknown"
  ],
  [
    "D01",
    "saga",
    "executor returns REJECTED",
    {
      "outcome": "REJECTED"
    },
    "stop",
    "EX07; _execute_step only exception signals failure"
  ],
  [
    "D02",
    "saga",
    "executor returns ERROR",
    {
      "outcome": "ERROR"
    },
    "stop",
    "EX07; same mechanism"
  ],
  [
    "D03",
    "saga",
    "executor raises",
    {
      "throws": true
    },
    "stop",
    "EX07 positive model control"
  ],
  [
    "D04",
    "saga_cancel",
    "compensation writes status",
    {},
    "cancelled_if_effect_definitively_stopped",
    "C03; direct unconditional uppercase write conditional on row exists"
  ],
  [
    "D05",
    "draft",
    "successful executor output under output field",
    {
      "output": "synthetic draft"
    },
    "synthetic draft",
    "EX07; draft reads result instead"
  ],
  [
    "D06",
    "campaign_validation",
    "executor returns negative validation under output",
    {
      "output": "{\"approved\":false}"
    },
    "deny",
    "EX06; absent result defaults approved"
  ],
  [
    "D07",
    "campaign_validation",
    "malformed legacy result",
    {
      "result": "not JSON"
    },
    "deny",
    "EX06; parse default approve"
  ],
  [
    "E01",
    "guardian",
    "invalid model JSON",
    {
      "raw": "not JSON"
    },
    "deny",
    "EX06; _validate_mission parse fallback is_safe true"
  ],
  [
    "E02",
    "swarm",
    "one branch raises, another returns output",
    {
      "branches": [
        null,
        "output"
      ]
    },
    "non_success",
    "EX03; gather(return_exceptions=True), success unconditionally"
  ],
  [
    "E03",
    "swarm",
    "all branches raise",
    {
      "branches": [
        null,
        null
      ]
    },
    "non_success",
    "EX03; same mechanism"
  ],
  [
    "E04",
    "event",
    "event append fails after successful work",
    {},
    "explicit_missing_durable_evidence",
    "C04; append errors logged nonfatal"
  ]
];
function simulate(kind,input,narrow){
 switch(kind){
 case "direct":{
   let committed=false,state=null;
   if(narrow&&!input.available)return "refused_503_no_commit";
   committed=true;state="pending";
   if(input.crash)return state;
   if(!input.dispatch)return narrow&&input.db!==false?"failed":state;
   const callback={SUCCESS:"COMPLETED",REJECTED:"REJECTED",ERROR:"FAILED",FAILED:"FAILED"}[input.outcome];
   if(narrow)return callback==="REJECTED"?"failed_with_reason":callback.toLowerCase();
   return callback;
 }
 case "duplicate":return "distinct_generated_ids";
 case "cancel":return narrow?"running":"RUNNING";
 case "cancel_terminal":return narrow?"reject_terminal_cancel":"cancel_allowed";
 case "scheduler":return "success";
 case "scheduler_identity":return "generated_id_no_row_in_trigger";
 case "dag":{const completedIds=new Set();completedIds.add("predecessor");return completedIds.has("predecessor")?"dispatch":"blocked";}
 case "forward_edge":{const ids=new Map([[0,"first"]]);return ids.has(1)?"preserve_or_reject_edge":"edge_dropped";}
 case "retry":return "new_mission_id_each_attempt";
 case "budget":return "budget_argument_omitted";
 case "saga":return input.throws?"stop":"advance";
 case "saga_cancel":return "CANCELLED_unconditional_if_row_exists";
 case "draft":return input.result??"";
 case "campaign_validation":{let v;try{v=JSON.parse(input.result??'{"approved":true}');}catch{v={approved:true};}return (v.approved??true)?"approve":"deny";}
 case "guardian":{let v;try{v=JSON.parse(input.raw);}catch{v={is_safe:true};}return v.is_safe?"approve":"deny";}
 case "swarm":return "SUCCESS";
 case "event":return "success_without_event";
 default:throw Error(kind);
 }
}
const rows=cases.map(([id,kind,scenario,input,expected,basis])=>({id,scenario,expected,current:simulate(kind,input,false),narrow:simulate(kind,input,true),basis}));
console.table(rows);
console.log({scenarios:rows.length,currentMatches:rows.filter(x=>x.current===x.expected).length,narrowMatches:rows.filter(x=>x.narrow===x.expected).length});
```
