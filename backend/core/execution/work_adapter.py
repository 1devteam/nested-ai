"""Candidate connection to the actual Nested ILE work-expression/findings consumer.
The provider inventory supplied to this work adapter is synthetic and read-only.
"""

from backend.ile_engine.language import prepare_work_language


async def perform_research(tenant, command, payload, records):
    c = payload["criteria"]
    language = await prepare_work_language(
        payload["goal"],
        consumer="scale_work",
        tenant_id=tenant,
        operation_id=command,
        records=records,
    )
    if c.get("website"):
        from .identity import fingerprint
        from backend.ile_engine.ile.linguistic.document_scope import MODE

        if (
            not language
            or language.document_scope != (c["website"], c["category"])
            or not language.directive
            or not language.findings
            or payload.get("source_mode") != MODE
        ):
            return {"ok": False, "scope_changed": True}
        index = {row["id"]: row for row in records}
        selected = [
            {
                field: index[rid][field]
                for field in ("id", "name", "category", "website", "evidence")
            }
            for rid in language.findings.accepted
        ]
        assertions = [index[rid]["source_assertion"] for rid in language.findings.accepted]
        dates = {index[rid].get("source_observed_at") for rid in language.findings.accepted}
        return {
            "ok": language.findings.status == "complete",
            "ids": list(language.findings.accepted),
            "category": c["category"],
            "website": c["website"],
            "capability": c["capability"],
            "no_contact": True,
            "directive": language.directive,
            "generation": language.generation,
            "execution": "ile_read_only",
            "records": selected,
            "records_digest": fingerprint(selected),
            "source_mode": MODE,
            "source_assertions": assertions,
            "source_assertions_digest": fingerprint(assertions),
            "source_observed_at": next(iter(dates)) if len(dates) == 1 else None,
            "source_exhaustive": False,
            "real_income_verified": False,
        }
    if payload.get("execution") == "ile_read_only" and (
        language is None or language.research_scope != (c["category"], c["city"], c["quantity"])
    ):
        return {"ok": False, "scope_changed": True}
    if language is None or not language.findings or not language.directive:
        return {
            "ok": False,
            "ids": [],
            "category": c["category"],
            "city": c["city"],
            "no_contact": False,
            "capability": c["capability"],
        }
    extra = {}
    if payload.get("execution") == "ile_read_only":
        from .identity import fingerprint
        from .artifacts import FIELDS

        index = {r["id"]: r for r in records}
        selected = [
            {field: index[rid][field] for field in FIELDS} for rid in language.findings.accepted
        ]
        extra = {
            "execution": "ile_read_only",
            "records": selected,
            "records_digest": fingerprint(selected),
        }
        if payload.get("source_mode"):
            assertions = [index[rid]["source_assertion"] for rid in language.findings.accepted]
            dates = {index[rid].get("source_observed_at") for rid in language.findings.accepted}
            extra.update(
                source_mode=payload["source_mode"],
                source_assertions=assertions,
                source_assertions_digest=fingerprint(assertions),
                source_observed_at=next(iter(dates)) if len(dates) == 1 else None,
                source_exhaustive=False,
                real_income_verified=False,
            )
        # Receipt-bound representation of the actual scoped read, not a
        # claim of source insufficiency until the independent observer checks it.
        if language.findings.status != "complete" and not payload.get("source_mode"):
            inventory = [{field: row[field] for field in FIELDS} for row in records]
            extra["source_inventory"] = {"count": len(inventory), "digest": fingerprint(inventory)}
    return {
        **extra,
        "ok": language.findings.status == "complete",
        "ids": list(language.findings.accepted),
        "category": c["category"],
        "city": c["city"],
        "no_contact": language.research_scope == (c["category"], c["city"], c["quantity"]),
        "directive": language.directive,
        "generation": language.generation,
        "capability": c["capability"],
    }


async def execute_existing_mission(executor, tenant, command, principal, payload):
    """Use the actual legacy executor as a bounded work performer, not admission.
    Its status is necessary but not acceptance. Only typed provider assertions
    pass into the existing ILE expression/findings mechanism; neither estimated
    legacy credits nor generated prose is a monetary receipt.
    """
    if "specialized_contract" in payload:
        return await execute_specialty(executor, tenant, command, payload)
    if "artifact_contract" in payload:
        return await execute_report_stage(executor, tenant, command, principal, payload)
    outcome = await executor.execute_mission(
        command, payload["goal"], tenant, principal, budget=payload.get("credit_budget")
    )
    if outcome.get("status") != "SUCCESS" or "researcher" not in outcome.get("agents_used", []):
        return None, outcome
    supplied = outcome.get("supplied_assertions")
    if not isinstance(supplied, list):
        return None, outcome
    return await perform_research(tenant, command, payload, supplied), outcome


async def execute_report_stage(executor, tenant, command, principal, payload):
    """Actual native analyst consumes scoped rows; report writing/review are bounded
    deterministic artifact roles, not fictitious specialized LLM agents."""
    import asyncio
    import uuid
    from backend.agents.integration.governance_hooks import governance_hooks
    from .artifacts import report_text
    from .identity import fingerprint

    kind = payload["artifact_contract"]
    target = payload["verified_target"]
    items = payload["verified_inputs"]
    from backend.orchestration.mission_executor import PaperModelUnavailable

    native = payload.get("execution") == "native_contract"
    if not native:
        try:
            verdict = await executor._validate_mission(command, payload["goal"], tenant)
        except PaperModelUnavailable:
            return None, {"status": "REJECTED", "pre_work_denied": "model_unavailable"}
        if verdict.get("is_safe") is not True:
            return {"ok": False, "kind": kind, "reason": "guardian_denied"}, {"status": "FAILED"}
    if kind == "analysis" and native:
        # Use the same ILE findings consumer as the actual analyst. Every
        # group is independently receipt-bound before this performer runs.
        for group in target["groups"]:
            language = await prepare_work_language(
                group["goal"],
                consumer="scale_work",
                tenant_id=tenant,
                operation_id=command,
                records=group["records"],
            )
            f = language.findings if language else None
            if (
                not f
                or f.status != "complete"
                or list(f.accepted) != [r["id"] for r in group["records"]]
                or f.rejected
            ):
                return {"ok": False, "kind": kind, "reason": "analyst_findings_incomplete"}, {
                    "status": "FAILED"
                }
        return target, {"status": "SUCCESS", "artifact_role": kind, "mechanism": "ile_findings"}
    if kind == "analysis":
        agent = executor.agent_factory.create_specialized_agent(
            "analyst", "mission_analyst_" + uuid.uuid4().hex[:16], tenant
        )
        registration = getattr(agent, "governance_registration", None)
        if isinstance(registration, asyncio.Task):
            await registration
        success = True
        for group in target["groups"]:
            result = await agent.execute(
                {
                    "data": group["records"],
                    "objective": group["goal"],
                    "analysis_type": "descriptive",
                }
            )
            f = result.get("supplied_findings") or {}
            if (
                not result.get("success")
                or f.get("status") != "complete"
                or f.get("accepted") != [r["id"] for r in group["records"]]
                or f.get("rejected")
            ):
                success = False
                break
        await governance_hooks.on_mission_completed(
            command, agent.agent_id, tenant, "SUCCESS" if success else "FAILED"
        )
        if not success:
            return {"ok": False, "kind": kind, "reason": "analyst_findings_incomplete"}, {
                "status": "FAILED"
            }
        return target, {"status": "SUCCESS", "agent": "analyst"}
    if kind == "draft":
        prior = items[0]["artifact"]
        result = {
            "ok": True,
            "kind": "draft",
            "predecessors": payload["predecessors"],
            "groups": prior["groups"],
            "text": report_text(prior["groups"]),
            "no_contact": True,
            "published": False,
        }
    elif kind == "review":
        prior = items[0]["artifact"]
        if prior["text"] != report_text(prior["groups"]) or prior.get("published") is not False:
            return {"ok": False, "kind": kind, "reason": "review_mismatch"}, {"status": "FAILED"}
        result = {
            "ok": True,
            "kind": "review",
            "predecessors": payload["predecessors"],
            "report_digest": fingerprint(prior),
            "text": prior["text"],
            "groups": prior["groups"],
            "no_contact": True,
            "published": False,
        }
    else:
        return None, {"status": "UNKNOWN"}
    return result, {"status": "SUCCESS", "artifact_role": kind}


async def execute_specialty(executor, tenant, command, payload):
    import asyncio
    import uuid
    from .artifacts import numeric_artifact, code_artifact, finance_artifact
    from backend.agents.integration.governance_hooks import governance_hooks

    if payload.get("execution") == "native_contract":
        # Deterministic typed artifact owner, not an alternate agent runtime.
        kind = payload["specialized_contract"]
        if kind == "numeric_summary":
            artifact = numeric_artifact(payload)
        elif kind == "financial_summary":
            artifact = finance_artifact(payload)
        elif kind == "arithmetic_candidate":
            artifact = code_artifact(
                payload, f"def {payload['function']}(a, b):\n    return a {payload['operator']} b\n"
            )
        else:
            artifact = None
        return (artifact or {"ok": False, "reason": "unverified_specialized_output"}), {
            "status": "SUCCESS" if artifact else "FAILED",
            "mechanism": "native_contract",
        }
    from backend.orchestration.mission_executor import PaperModelUnavailable

    try:
        verdict = await executor._validate_mission(command, payload["goal"], tenant)
    except PaperModelUnavailable:
        return None, {"status": "REJECTED", "pre_work_denied": "model_unavailable"}
    if verdict.get("is_safe") is not True:
        return {"ok": False, "reason": "guardian_denied"}, {"status": "FAILED"}
    role = payload["role"]
    agent = executor.agent_factory.create_specialized_agent(
        role, "mission_" + role + "_" + uuid.uuid4().hex[:16], tenant
    )
    registration = getattr(agent, "governance_registration", None)
    if isinstance(registration, asyncio.Task):
        await registration
    if role == "analyst":
        result = await agent.execute(
            {"data": payload["data"], "objective": payload["goal"], "analysis_type": "descriptive"}
        )
        if result.get("success"):
            validate = (
                finance_artifact
                if payload["specialized_contract"] == "financial_summary"
                else numeric_artifact
            )
            artifact = validate(payload, result.get("calculations", {}))
        else:
            artifact = None
    elif role == "developer":
        result = await agent.execute(
            {"task_type": "generate", "specification": payload["goal"], "candidate_only": True}
        )
        artifact = code_artifact(payload, result.get("code")) if result.get("success") else None
    else:
        artifact = None
    await governance_hooks.on_mission_completed(
        command, agent.agent_id, tenant, "SUCCESS" if artifact else "FAILED"
    )
    return (artifact if artifact else {"ok": False, "reason": "unverified_specialized_output"}), {
        "status": "SUCCESS" if artifact else "FAILED"
    }
