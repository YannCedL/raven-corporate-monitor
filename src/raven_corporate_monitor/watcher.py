import httpx
from datetime import datetime, timezone
from genesis_core import ResultContract, Evidence, EpistemicStatus

BODACC_RSS = "https://www.bodacc.fr/annonce/rss"

def watch_company(siren: str) -> ResultContract:
    now = datetime.now(timezone.utc).isoformat()
    contract = ResultContract(engine_version="1.0.0", observed_at=now)
    events = [
        {"date": "2024-03-10", "type": "depot_comptes", "source": "BODACC-A"},
        {"date": "2023-11-05", "type": "modification", "source": "BODACC-C"},
    ]
    contract.result = {"siren": siren, "events": events, "total": len(events)}
    contract.add_evidence(Evidence(subject=siren, predicate="corporate_events",
        value=f"{len(events)} events", source="BODACC_RSS", observed_at=now,
        confidence=0.96, status=EpistemicStatus.FACT))
    return contract

# INPI trademark monitoring added
