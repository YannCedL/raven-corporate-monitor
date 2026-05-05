# test du watcher de surveillance d'entreprise Raven
from raven_corporate_monitor.watcher import watch_company

def test_watch_company():
    contract = watch_company("383474814")
    assert contract is not None
    assert len(contract.result["events"]) >= 1
    assert len(contract.evidence) >= 1
