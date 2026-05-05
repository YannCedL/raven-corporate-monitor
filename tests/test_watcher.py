from raven_corporate_monitor import watch_company

def test_watch_company():
    c = watch_company("383474814")
    assert c.result["total"] > 0
    assert c.confidence > 0.9
