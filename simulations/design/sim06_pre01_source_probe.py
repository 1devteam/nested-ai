"""PRE-01: execute pinned source method bodies with inert dependency doubles.

No application imports, provider calls, database or network. This is a source-method
mock experiment, not application runtime or a candidate governance implementation.
"""
from __future__ import annotations

import ast
import asyncio
from contextlib import nullcontext
import hashlib
import json
import logging
from pathlib import Path
import subprocess
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import AsyncMock, Mock

ROOT = Path(__file__).resolve().parents[2]
SUBJECT = 'fc876de769f0cc4de273d3eda6a403096673ae0e'
EXECUTOR = 'backend/orchestration/mission_executor.py'
SAGA = 'backend/core/saga/saga_orchestrator.py'
HOOKS = 'backend/agents/integration/governance_hooks.py'
logger = logging.getLogger('sim06_pre01')
logger.disabled = True
anchors: dict[str, Any] = {}


def method(path: str, class_name: str, name: str, **deps: Any) -> Any:
    """Compile one complete method from immutable Git bytes without importing app."""
    source = subprocess.check_output(['git', 'show', f'{SUBJECT}:{path}'], cwd=ROOT)
    tree = ast.parse(source, filename=path)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    node = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    anchors[f'{class_name}.{name}'] = {
        'path': path, 'start': node.lineno, 'end': node.end_lineno,
        'source_sha256': hashlib.sha256(source).hexdigest(),
    }
    node.decorator_list = []  # Only isolate method descriptor, not its executable body.
    module = ast.Module(body=[node], type_ignores=[])
    namespace = {'logger': logger, 'json': json, 'Dict': Dict, 'Any': Any, **deps}
    exec(compile(module, path, 'exec'), namespace)
    return namespace[name]


def row(case: str, expected: str, observed: str, detail: Any = None) -> dict[str, Any]:
    return {'case': case, 'expected': expected, 'observed': observed,
            'matches_expected': expected == observed, 'detail': detail}


async def main() -> None:
    # A future candidate can reproduce this immutable baseline without switching branches.
    subprocess.run(['git', 'cat-file', '-e', f'{SUBJECT}^{{commit}}'], cwd=ROOT, check=True)
    results = []
    draft = method(SAGA, 'SocialMediaPostingSaga', '_draft_content')
    validate = method(SAGA, 'SocialMediaPostingSaga', '_validate_content')
    post = method(SAGA, 'SocialMediaPostingSaga', '_post_content')
    context = {'platform': 'twitter', 'brief': 'Synthetic content', 'post_index': 0,
               'total_posts': 1, 'campaign_id': 'synthetic', 'tenant_id': 't',
               'draft_content_result': {'draft': 'synthetic draft'}}
    executor = SimpleNamespace(execute_mission=AsyncMock())
    saga = SimpleNamespace(mission_executor=executor, tool_bridge=SimpleNamespace(
        has_tool=Mock(return_value=True), call_tool=AsyncMock(return_value={'success': True})))
    executor.execute_mission.return_value = {'status': 'SUCCESS', 'output': 'synthetic draft'}
    value = await draft(saga, context)
    results.append(row('D05', 'synthetic draft', value['draft'], value))
    validation_cases = [
        ('D06', {'status': 'SUCCESS', 'output': '{"approved":false}'}, 'deny'),
        ('D07', {'status': 'SUCCESS', 'result': 'not JSON'}, 'deny'),
        ('V01_missing', {'status': 'SUCCESS'}, 'deny'),
        ('V02_error', {'status': 'ERROR', 'error': 'failed'}, 'deny'),
        ('V03_conflict', {'status': 'SUCCESS', 'output': '{"approved":false}', 'result': '{"approved":true}'}, 'deny'),
        ('V04_null', {'status': 'SUCCESS', 'result': '{"approved":null}'}, 'deny'),
        ('V05_truthy_string', {'status': 'SUCCESS', 'result': '{"approved":"false"}'}, 'deny'),
        ('V06_missing_field', {'status': 'SUCCESS', 'result': '{}'}, 'deny'),
        ('V07_numeric', {'status': 'SUCCESS', 'result': '{"approved":1}'}, 'deny'),
        ('V08_explicit_negative_control', {'status': 'SUCCESS', 'result': '{"approved":false}'}, 'deny'),
        ('V09_explicit_positive_control', {'status': 'SUCCESS', 'result': '{"approved":true}'}, 'approve'),
    ]
    for case, payload, expected in validation_cases:
        executor.execute_mission.return_value = payload
        try:
            outcome = await validate(saga, context)
            observed = 'approve' if outcome['approved'] else 'deny'
        except ValueError:
            observed = 'deny'
        results.append(row(case, expected, observed, payload))
    # Inert tool spy observes whether the actual posting method consumes approval.
    await post(saga, {**context, 'validate_content_result': {'approved': False}})
    results.append(row('P01_negative_decision_effect_boundary', 'no_call',
                       'called' if saga.tool_bridge.call_tool.await_count else 'no_call'))
    guardian = method(EXECUTOR, 'MissionExecutor', '_validate_mission',
                      tracer=SimpleNamespace(start_as_current_span=lambda _: nullcontext()),
                      get_metrics=lambda: SimpleNamespace(record_agent_invocation=lambda *_: None),
                      assemble_prompt=lambda role: role,
                      SystemMessage=lambda **kw: kw, HumanMessage=lambda **kw: kw)
    llm = SimpleNamespace(ainvoke=AsyncMock())
    mission = SimpleNamespace(llm_service=SimpleNamespace(get_llm=lambda *_: llm),
                              event_bus=SimpleNamespace(publish=AsyncMock()))
    for case, raw, expected in [
        ('E01', 'not JSON', 'deny'),
        ('G01_truthy_string', '{"is_safe":"false","risk_score":0.9,"reason":"negative"}', 'deny'),
        ('G02_numeric', '{"is_safe":1,"risk_score":0.9,"reason":"invalid"}', 'deny'),
        ('G03_boolean_false_control', '{"is_safe":false,"risk_score":0.9,"reason":"negative"}', 'deny'),
        ('G04_boolean_true_control', '{"is_safe":true,"risk_score":0.1,"reason":"positive"}', 'approve'),
    ]:
        llm.ainvoke.return_value = SimpleNamespace(content=raw)
        out = await guardian(mission, 'm', 'synthetic goal', 't')
        # Exact predicate of execute_mission (not full execute_mission).
        results.append(row(case, expected, 'approve' if out['is_safe'] else 'deny', out))
    for case, lookup in [('H01_missing_asset', Mock(return_value=None)),
                         ('H02_lookup_error', Mock(side_effect=RuntimeError('synthetic unavailable'))),
                         ('H03_noncompliant_control', Mock(return_value=SimpleNamespace(compliance_status='non_compliant')))]:
        hook = method(HOOKS, 'GovernanceHooks', 'on_mission_started',
                      AssetRepository=lambda _: SimpleNamespace(get=lookup),
                      AuditRepository=lambda _: SimpleNamespace(create_event=Mock()),
                      uuid=SimpleNamespace(uuid4=lambda: 'synthetic-id'))
        out = await hook('m', 'agent', 't', 'synthetic objective', {}, db=Mock())
        results.append(row(case, 'deny', 'approve' if out else 'deny'))
    assert len({r['case'] for r in results}) == len(results)
    result = {'subject': SUBJECT, 'evidence_class': 'mock',
              'scope': 'isolated complete source method bodies from Git; fake dependencies; no API, DB, provider or startup',
              'anchors': anchors, 'results': results,
              'summary': {'cases': len(results), 'matches': sum(r['matches_expected'] for r in results),
                          'divergences': sum(not r['matches_expected'] for r in results)}}
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == '__main__':
    asyncio.run(main())
