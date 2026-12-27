"""Browser-only contract witness, using intercepted synthetic API responses.

Run with a local frontend on 127.0.0.1:13000 and Playwright Chromium installed.
The fixture intercepts /health and /api/v1/**; it does not submit an actual mission.
Optional NESTED_CHROMIUM_EXECUTABLE points to an installed test browser.
"""
import os
from playwright.sync_api import sync_playwright,expect
from datetime import datetime,timezone
import json
now=datetime.now(timezone.utc).isoformat()
agent={"id":"paper-actor","name":"Paper research owner","type":"researcher","status":"idle","model":"ile-native","tenant_id":"fixture-tenant"}
health={"status":"ok","mode":"paper","canonical":True,"model_mode":"disabled","model_available":False,"research_source":"austin_issued_permits","source_data_mode":"actual_public_read_only","real_income_verified":False,"public_source_last_read":{"status":"not_checked"}}
mission={"id":"mission_fixture","objective":"Find 2 HVAC companies in Austin. Do not contact anyone.","agent_id":"paper-actor","tenant_id":"fixture-tenant","status":"completed","created_at":now,"completed_at":now,"paper_cost_cents":25,"cost":0,"result":{"execution":"ile_read_only","model_used":False,"terminal_receipt":"fixture-receipt","artifacts":[{"source_mode":"austin_issued_permits","records":[{"company":"UI fixture one"},{"company":"UI fixture two"}]}]}}
state={"admitted":False,"agent_error":False}
def handler(route):
    url=route.request.url
    endpoint=url.split('?')[0]
    if endpoint.endswith('/health'): route.fulfill(json=health); return
    if endpoint.endswith('/api/v1/agents'):
        route.fulfill(status=503,json={"detail":"unavailable"}) if state["agent_error"] else route.fulfill(json=[agent]); return
    if endpoint.endswith('/api/v1/missions'):
        if route.request.method=='POST':
            assert route.request.post_data_json=={"objective":mission["objective"],"agent_id":"paper-actor"}
            assert route.request.headers.get("idempotency-key")
            state["admitted"]=True
            route.fulfill(status=201,json=mission)
        else: route.fulfill(json=[mission] if state["admitted"] else [])
        return
    if endpoint.endswith('/api/v1/missions/mission_fixture'): route.fulfill(json=mission); return
    route.fulfill(status=404,json={"detail":"UI witness not implemented"})
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get('NESTED_CHROMIUM_EXECUTABLE'), headless=True)
    page=browser.new_page()
    page.add_init_script("sessionStorage.setItem('nested-auth-session', JSON.stringify({state:{token:'disposable-ui-fixture',refreshToken:'fixture-refresh',userId:'ui',tenantId:'fixture-tenant',sessionKey:'fixture-session',username:'ui-witness',isAuthenticated:true},version:0}));")
    page.route('**/health',handler)
    page.route('**/api/v1/**',handler)
    page.goto('http://127.0.0.1:13000/overview')
    expect(page.get_by_text('LLM model',exact=True)).to_be_visible()
    expect(page.get_by_text('Disabled',exact=True)).to_be_visible()
    expect(page.get_by_text('Registered Agents',exact=True)).to_be_visible()
    expect(page.get_by_text('City of Austin · public permit records',exact=True)).to_be_visible()
    assert not page.get_by_text('OpenAI · Claude · Gemini',exact=True).count()
    expect(page.get_by_text('No source observation recorded',exact=True)).to_be_visible()
    page.get_by_role('button',name='Launch Mission').click()
    expect(page.get_by_text('Launch New Mission',exact=True)).to_be_visible()
    expect(page.get_by_role('option',name='Paper research owner (paper-actor)')).to_be_attached()
    page.locator('textarea').fill(mission["objective"])
    page.get_by_role('combobox',name='Agent').select_option('paper-actor')
    page.get_by_role('button',name='Launch Mission').click()
    expect(page.get_by_text('Model used: No',exact=True)).to_be_visible()
    expect(page.get_by_text('Paper cost: $0.25 (not real money)',exact=True)).to_be_visible()
    expect(page.get_by_text('Verified receipt: fixture-receipt',exact=True)).to_be_visible()
    assert state["admitted"]
    state["agent_error"]=True
    page.goto('http://127.0.0.1:13000/missions/new')
    expect(page.get_by_text('Authorized agent list unavailable. Refresh and retry.')).to_be_visible(timeout=12000)
    expect(page.get_by_role('button',name='Launch Mission')).to_be_disabled()
    browser.close()
print('Browser render controls: truthful runtime, modal route, correct agent selection, submitted objective, receipt/model/cost projection, unavailable agent hold.')
