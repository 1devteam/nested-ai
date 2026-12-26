"""Two real localhost test services: independent paper gateway and Ollama protocol fixture.
No production model, no real provider, no external accounts, never access host DB.
"""
import argparse,datetime,hmac,json,hashlib,time,uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from dataclasses import asdict,is_dataclass
from simulations.scale01.provider import FixtureProvider

READS={"read","artifact","record","records","opportunity","market_slot","acceptance","payment",
       "payment_for_contract","payments_for_contract","financial_closure","fixture_post","fixture_removal"}
EFFECTS={"issue","submit_fixture_offer","publish_fixture","remove_fixture"}
MODEL="nested-paper:qualified"

def fixture_model(prompt,setting):
    if setting=="malformed":return "not a valid decision"
    if '"is_safe"' in prompt:
        return json.dumps({"is_safe":"BLOCK_FIXTURE" not in prompt,"risk_score":0.1,"reason":"controlled paper model verdict"})
    if '"sub_missions"' in prompt:
        goal=next(x[6:] for x in prompt.splitlines() if x.startswith("Goal: "))
        nodes=[{"role":"researcher","goal":goal,"depends_on":[]}]
        if "Verified report:" in prompt:nodes.extend([
            {"role":"analyst","goal":"Analyze verified predecessor research.","depends_on":[0]},
            {"role":"writer","goal":"Draft verified evidence report.","depends_on":[1]},
            {"role":"reviewer","goal":"Review verified evidence report.","depends_on":[2]}])
        return json.dumps({"pipeline_type":"sequential","sub_missions":nodes})
    if '"complexity"' in prompt:
        return json.dumps({"complexity":"simple","steps":["Read scoped paper inventory"],
            "model_selection":"external-unqualified" if setting=="wrong-model" else MODEL,
            "estimated_total_cost":1,"requires_tools":["email"] if setting=="wrong-tool" else ["web_search"]})
    if "Create a detailed plan to achieve this objective." in prompt and "Analyze the following data" in prompt:
        return "1. Review supplied assertions.\n2. Verify scoped findings.\n3. Summarize verified records."
    if "What should we do next?" in prompt:return "NEXT_STEP"
    return "Controlled paper synthesis; independent factual acceptance is separate."

def main():
    p=argparse.ArgumentParser();p.add_argument("--mode",choices=["gateway","model"],required=True)
    p.add_argument("--port",type=int,required=True);p.add_argument("--state",type=Path,required=True)
    p.add_argument("--credentials",type=Path);p.add_argument("--provider",type=Path);p.add_argument("--log",type=Path,required=True)
    a=p.parse_args()
    provider=FixtureProvider(a.provider) if a.mode=="gateway" else None
    def setting():return a.state.read_text().strip() if a.state.exists() else "normal"
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,code,value):
            data=json.dumps(value,separators=(",",":")).encode()+b"\n"
            self.send_response(code);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(data)));self.end_headers()
            self.wfile.write(data)
        def note(self,**value):
            with a.log.open("a") as f:f.write(json.dumps({"request_id":getattr(self,"request_id",None),**value})+"\n")
        def body(self):
            n=int(self.headers.get("Content-Length",0))
            if not 0<n<=2_000_000:raise ValueError
            return json.loads(self.rfile.read(n))
        def do_GET(self):
            if a.mode=="model" and self.path=="/api/tags":
                if setting()=="offline":self.reply(503,{"error":"controlled unavailable"});return
                name="wrong:tag" if setting()=="no-model" else MODEL
                self.reply(200,{"models":[{"name":name,"model":name,"size":0,"digest":"fixture"}]});return
            self.reply(404,{"error":"not found"})
        def do_POST(self):
            self.request_id=uuid.uuid4().hex
            try:
                body=self.body()
                if a.mode=="model":
                    if self.path!="/api/chat" or body.get("model")!=MODEL:
                        self.note(method="chat",status=403);self.reply(403,{"error":"model outside scope"});return
                    if setting() in ("offline","chat-offline"):
                        self.note(method="chat",status=503,model=body["model"]);self.reply(503,{"error":"controlled unavailable"});return
                    if setting()=="slow":time.sleep(1.6)
                    content=fixture_model(body["messages"][-1]["content"],setting())
                    self.note(method="chat",status=200,model=body["model"],prompt_hash=hashlib.sha256(body["messages"][-1]["content"].encode()).hexdigest())
                    self.reply(200,{"model":MODEL,"created_at":datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "message":{"role":"assistant","content":content},"done":True,"done_reason":"stop",
                        "total_duration":1000,"load_duration":1,"prompt_eval_count":10,"eval_count":10});return
                if not self.path.startswith("/v1/paper/"):self.reply(404,{"error":"not found"});return
                method=self.path.split("/")[-1];t=body.get("tenant")
                key=json.loads(a.credentials.read_text()).get(t)
                if not isinstance(key,str) or not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+key):
                    self.note(method=method,tenant=t,status=403);self.reply(403,{"error":"scope denied"});return
                if setting()=="offline":self.note(method=method,tenant=t,status=503);self.reply(503,{"error":"controlled unavailable"});return
                args=body.get("args")
                if not isinstance(args,list):raise ValueError
                if method=="health" and not args:result={"protocol":"paper-v1","live_effects":False}
                elif method in READS|EFFECTS:result=getattr(provider,method)(t,*args)
                else:
                    self.note(method=method,tenant=t,status=404);self.reply(404,{"error":"unknown operation"});return
                if is_dataclass(result):result=asdict(result)
                if method=="issue" and setting()=="commit-hold":
                    self.note(method=method,tenant=t,status=202,provider_id=result["provider_id"])
                    end=time.monotonic()+15
                    while setting()=="commit-hold" and time.monotonic()<end:time.sleep(.05)
                self.note(method=method,tenant=t,status=200)
                self.reply(200,{"tenant":t if setting()!="wrong-scope" else "unrelated-tenant","mode":"paper","result":result})
            except Exception as exc:
                self.note(method=self.path,status=409,error=type(exc).__name__)
                self.reply(409,{"error":"paper operation unavailable or conflicting"})
    ThreadingHTTPServer(("127.0.0.1",a.port),Handler).serve_forever()
if __name__=="__main__":main()
