"""Shadow supplement: bounded metadata-only call segments in configured ASGI process.
No argument/return-value introspection, no effect on authorization, no secrets.
Async suspension is a segment boundary, not assertion of logical completion.
"""
import json,os,sys,threading,time
from pathlib import Path
import uvicorn

ROOT=Path.cwd()
TARGETS={
 "backend/core/execution/application.py":{"criteria","intent","model_required","require_model","model_verdict","grant","authorized_to_act","invocation_permitted","check_native_source_learning","drain_one","work","view","submit_specialized","admit_workforce","authorized_source_gap","create_schedule"},
 "backend/core/execution/profile.py":{"performer","scoped"},
 "backend/core/execution/work_adapter.py":{"perform_research","execute_existing_mission","execute_specialty","execute_report_stage"},
 "backend/ile_engine/language.py":{"prepare_work_language","interpret_for_work"},
 "backend/core/execution/paper_gateway.py":{"ready","records","research_records","record","issue","read"},
 "backend/core/execution/public_source.py":{"supports","discover","record","_get","_project","status"},
 "backend/integrations/llm/llm_service.py":{"paper_ready","_paper_llm"},
 "backend/orchestration/mission_executor.py":{"_pre_work_model_response","_validate_mission","_create_execution_plan"},
 "backend/core/execution/economic_cycle.py":{"fire","acquire_demands","derive_cold_trial","stage_choice","reconcile_existing"},
 "backend/orchestration/workforce_coordinator.py":{"_plan"},
 "backend/core/execution/workforce.py":{"stage_plan","dispatch","finish","valid_native_plan"},
 "backend/core/execution/artifacts.py":{"model_free_contract","load_inputs","expected","proof_binding"},
 "backend/ile_engine/acquisition.py":{"assess_observed_gap","propose_from_work"},
 "backend/core/execution/acceptance.py":{"evaluate_work","evaluate_command"},
 "backend/core/execution/lifecycle.py":{"effect","claim","receipt","finish","recover","finish_no_effect","reject_result"},
 "backend/observation/verified_outcome.py":{"_work_frame","observe","source_shortfall_frame","current_source_shortfall","scoped_inventory","supports","learning_storage","observe_commercial","observed_public_receipt"},
 "backend/ile_engine/sql_store.py":{"append_frame","withdraw","snapshot"},
 "backend/core/event_sourcing/event_store_impl.py":{"execution_timing"},
}
BASE=str(ROOT)+"/"
out=Path(os.environ["R5_SHADOW_OUTPUT"]);out.mkdir(parents=True,exist_ok=True)
file=out/f"segments-{os.getpid()}.jsonl"
active={};rows=[];stat={"starts":0,"completed":0,"unmatched_returns":0,"dropped":0};lock=threading.Lock()
MAX=50000
def observe(frame,event,arg):
    if event not in ("call","return"):return
    name=frame.f_code.co_name;fn=frame.f_code.co_filename
    rel=fn[len(BASE):] if fn.startswith(BASE) else ""
    if name not in TARGETS.get(rel,()):return
    thread=threading.get_ident();marker=(thread,id(frame))
    now=time.monotonic_ns()
    with lock:
        if event=="call":
            stat["starts"]+=1
            active[marker]=(now,rel,name)
        else:
            item=active.pop(marker,None)
            if item is None:stat["unmatched_returns"]+=1;return
            stat["completed"]+=1
            if len(rows)>=MAX:stat["dropped"]+=1;return
            rows.append({"pid":os.getpid(),"thread":thread,"owner":item[1],"operation":item[2],"start_ns":item[0],"duration_ns":now-item[0]})
try:
    threading.setprofile(observe);sys.setprofile(observe)
    uvicorn.main()
finally:
    sys.setprofile(None);threading.setprofile(None)
    with lock:
        file.write_text("".join(json.dumps(x)+"\n" for x in rows))
        (out/f"summary-{os.getpid()}.json").write_text(json.dumps({**stat,"remaining_active":len(active),"contains_payloads":False},indent=2))
