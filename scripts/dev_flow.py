"""Drive a complete fake-camera session against a running server with DEV=1."""
import json, time, urllib.request
BASE="http://127.0.0.1:8000"
def post(cmd,arg=None):
    req=urllib.request.Request(BASE+"/api/dev/cmd",data=json.dumps({"cmd":cmd,"arg":arg}).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req) as r: return json.load(r)
def state():
    with urllib.request.urlopen(BASE+"/api/state") as r: return json.load(r)
def wait_for(phases,timeout=40):
    if isinstance(phases,str): phases={phases}
    end=time.time()+timeout
    while time.time()<end:
        s=state()
        if s["phase"] in phases:return s
        time.sleep(.25)
    raise TimeoutError(f"Timed out waiting for {phases}; current phase {state()['phase']}")
post("start"); wait_for("CLAIMED"); post("select_template",{"template":"classic"}); wait_for("READY")
for i in range(4):
    post("capture"); wait_for("REVIEW",45)
    if i==1:
        post("retake"); wait_for("READY")
        post("capture"); wait_for("REVIEW",45)
    post("keep"); wait_for("FINAL_REVIEW" if i==3 else "READY")
post("finish"); s=wait_for("DONE",90); print("Completed:",s.get("gallery_url"))
