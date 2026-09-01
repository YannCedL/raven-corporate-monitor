# FastAPI Web Server pour le microservice RAVEN Corporate Monitor (Mode Enterprise Async Strict)

from fastapi import FastAPI
from genesis_core import ResultContract
from .watcher import watch_company_async

app = FastAPI(
    title="RAVEN Corporate Monitor API",
    description="Microservice de Veille BODACC, Décodage JSON des Notices et Annonces Légales",
    version="2.0.0"
)

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "raven-corporate-monitor",
        "mode": "enterprise_async_strict",
        "bodacc_json_deserialization": "active"
    }

@app.get("/api/v1/watch/{siren}", response_model=ResultContract)
async def watch_company_endpoint(siren: str):
    """
    Récupère 100% de l'historique des annonces BODACC d'une entreprise avec extraction
    et désérialisation chirurgicale du texte brut (modificationsgenerales & acte).
    """
    return await watch_company_async(siren)
