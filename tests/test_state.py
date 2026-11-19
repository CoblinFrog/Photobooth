import pytest
from booth.state import Phase, Session, transition

def send(s,cmd,arg=None,client="phone",token=None):
    return transition(s,cmd,arg,client_id=client,token=token or s.token)
def capture(s):
    assert send(s,"capture")=="accepted"
    assert send(s,"capture_started")=="accepted"
    assert send(s,"camera_captured")=="accepted"
def test_claim_template_capture_retake_and_keep():
    s=Session();assert send(s,"claim",client="phone")=="accepted";assert s.phase==Phase.CLAIMED
    assert send(s,"select_template",{"template":"classic"})=="accepted";assert s.phase==Phase.READY
    capture(s);assert s.phase==Phase.REVIEW
    assert send(s,"retake")=="accepted" and s.phase==Phase.READY
    capture(s);assert send(s,"keep")=="accepted" and s.phase==Phase.READY and s.slot==1

def test_full_flow_and_retake_from_final_review():
    s=Session();send(s,"claim",client="phone");send(s,"select_template",{"template":"classic"})
    for _ in range(4): capture(s);send(s,"keep")
    assert s.phase==Phase.FINAL_REVIEW
    assert send(s,"retake_slot",{"slot":1})=="accepted" and s.phase==Phase.READY
    capture(s);assert send(s,"keep")=="accepted" and s.phase==Phase.FINAL_REVIEW
    assert send(s,"finish")=="accepted" and s.phase==Phase.PROCESSING
    assert send(s,"done")=="accepted" and s.phase==Phase.DONE
    assert send(s,"new_session")=="reset"

def test_abort_busy_bad_phase_wrong_token_and_wrong_controller():
    s=Session();assert send(s,"capture")=="error: bad_phase"
    assert send(s,"claim",client="phone",token="bad")=="ignored"
    assert send(s,"claim",client="phone")=="accepted"
    assert send(s,"claim",client="intruder")=="busy"
    assert send(s,"select_template",{"template":"classic"},client="intruder")=="ignored"
    assert send(s,"abort")=="reset"
