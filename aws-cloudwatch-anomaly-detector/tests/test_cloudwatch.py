from datetime import datetime, timezone
import pytest
from cloudwatch import collect, CollectionError, query

END = datetime(2026, 1, 1, 2, 0, tzinfo=timezone.utc)
S = {"period_seconds": 300, "lookback_minutes": 120}
M = {"namespace": "AWS/EC2", "metric_name": "CPUUtilization", "dimensions": {"InstanceId": "example"}, "statistic": "Average", "unit": "Percent"}

class Client:
    def __init__(self, pages): self.pages, self.requests = list(pages), []
    def get_metric_data(self, **kwargs):
        self.requests.append(kwargs)
        result = self.pages.pop(0)
        if isinstance(result, Exception): raise result
        return result

def test_query():
    assert query(M, 300)["MetricStat"]["Metric"]["Dimensions"] == [{"Name":"InstanceId", "Value":"example"}]

def test_pages_sorted_deduplicated():
    a = datetime(2026,1,1,1,50,tzinfo=timezone.utc); b = datetime(2026,1,1,1,55,tzinfo=timezone.utc)
    client = Client([{"MetricDataResults":[{"Id":"metric1", "StatusCode":"PartialData", "Timestamps":[b,a], "Values":[2,1]}],"NextToken":"next"}, {"MetricDataResults":[{"Id":"metric1", "StatusCode":"Complete", "Timestamps":[a], "Values":[1]}]}])
    data=collect(M,S,client,END)
    assert [p["value"] for p in data] == [1,2]
    assert client.requests[1]["NextToken"] == "next"
    assert client.requests[0]["EndTime"] == END

def test_missing_data_and_failure():
    assert collect(M,S,Client([{"MetricDataResults":[]}]),END)==[]
    with pytest.raises(CollectionError,match="collection failed"): collect(M,S,Client([RuntimeError("sensitive detail")]),END)

def test_incomplete_fails():
    with pytest.raises(CollectionError): collect(M,S,Client([{"MetricDataResults":[{"Id":"metric1","StatusCode":"PartialData"}]}]),END)
