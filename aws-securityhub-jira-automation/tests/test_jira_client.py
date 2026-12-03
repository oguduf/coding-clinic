"""Jira client safety behavior tests, using a fake session."""
import pytest, requests
from jira_client import JiraClient, JiraError
class Response:
    ok=True; status_code=200
    def __init__(self,data): self.data=data
    def json(self): return self.data
class Session:
    def __init__(self,responses): self.responses=list(responses); self.headers={}; self.auth=None; self.calls=[]
    def post(self,url,**kwargs): self.calls.append((url,kwargs)); value=self.responses.pop(0); return value

def client(session): return JiraClient("https://jira.example.test","user@example.test","secret",session=session,retries=1)
def test_existing_issue_is_detected():
    session=Session([Response({"issues":[{"key":"SEC-12"}]})])
    assert client(session).find_existing("SEC","finding-id")=="SEC-12"
    assert session.calls[0][0].endswith("/search/jql")
def test_create_issue_uses_adf_and_tracking_label():
    session=Session([Response({"key":"SEC-13"})]); value={"Id":"id","Title":"Finding","Priority":"P1","TrackingId":"finding-stable"}
    assert client(session).create_issue("SEC","Task",value)=="SEC-13"
    payload=session.calls[0][1]["json"]["fields"]
    assert payload["labels"][0]=="finding-stable" and payload["description"]["type"]=="doc"
def test_invalid_http_or_missing_credentials_rejected():
    with pytest.raises(JiraError): JiraClient("http://jira.test","a","b")
    with pytest.raises(JiraError): JiraClient("https://jira.test",""," ")
def test_create_timeout_is_never_retried():
    class Timeout:
        headers={}; auth=None; calls=0
        def post(self,*args,**kwargs): self.calls+=1; raise requests.Timeout()
    session=Timeout()
    with pytest.raises(JiraError,match="outcome is unknown"): client(session).create_issue("SEC","Task",{"Id":"id","Priority":"P1","TrackingId":"label"})
    assert session.calls==1
