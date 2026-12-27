"""Controlled browser session renewal and rejected-refresh witness.

Requires a running local frontend. All health/API calls are intercepted;
no actual login, token, or mission is created by this fixture.
"""
import json
import os

from playwright.sync_api import sync_playwright, expect

ORIGIN = "http://127.0.0.1:13000"
SESSION = {
    "token":"expired-fixture","refreshToken":"refresh-fixture","userId":"fixture-user",
    "tenantId":"fixture-tenant","sessionKey":"fixture-session","username":"fixture",
    "isAuthenticated":True,
}
HEALTH = {"status":"ok","mode":"paper","canonical":True,"model_mode":"disabled","model_available":False}
AGENT = {"id":"paper-actor","name":"Paper research owner","type":"researcher","status":"idle","model":"ile-native"}

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("NESTED_CHROMIUM_EXECUTABLE"), headless=True)
    for reject in (False, True):
        page = browser.new_page()
        refresh_calls = []
        page.add_init_script("sessionStorage.setItem('nested-auth-session', " + json.dumps(json.dumps({"state":SESSION,"version":0})) + ");")
        def endpoint(route):
            path = route.request.url.split("?")[0]
            if path.endswith("/health"):
                route.fulfill(json=HEALTH)
            elif path.endswith("/auth/refresh"):
                refresh_calls.append(route.request.post_data_json)
                if reject:
                    route.fulfill(status=401,json={"detail":"Refresh token revoked"})
                else:
                    route.fulfill(json={"access_token":"new-access","refresh_token":"refresh-fixture",
                        "user_id":"fixture-user","tenant_id":"fixture-tenant","token_type":"bearer"})
            elif route.request.headers.get("authorization")!="Bearer new-access":
                route.fulfill(status=401,json={"detail":"Expired access token"})
            elif path.endswith("/agents"):
                route.fulfill(json=[AGENT])
            elif path.endswith("/missions"):
                route.fulfill(json=[])
            else:
                route.fulfill(status=404,json={"detail":"Unconfigured fixture endpoint"})
        page.route("**/health",endpoint)
        page.route("**/api/v1/**",endpoint)
        page.goto(ORIGIN+"/overview")
        if reject:
            page.wait_for_url("**/login",timeout=10000)
            session = page.evaluate("JSON.parse(sessionStorage.getItem('nested-auth-session')).state")
            assert not session["isAuthenticated"] and not session["refreshToken"]
        else:
            page.wait_for_function("JSON.parse(sessionStorage.getItem('nested-auth-session')).state.token === 'new-access'")
            page.get_by_role("button",name="Launch Mission").click()
            expect(page.get_by_role("option",name="Paper research owner (paper-actor)")).to_be_attached()
        assert refresh_calls==[{"refresh_token":"refresh-fixture"}], refresh_calls
        page.close()
    browser.close()
print("Single-flight renewal, restored agents, revoked-refresh sign-in hold verified.")
