# API FastAPI pour le moteur Raven Corporate Monitor
import os
from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse
from genesis_core import ResultContract
from .watcher import watch_company

app = FastAPI(
    title="Raven Corporate Monitor API",
    description="Moteur de Veille et Surveillance Légale d'Entreprises",
    version="1.0.0"
)

TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "templates", "index.html")

@app.get("/", response_class=HTMLResponse)
def index():
    # sert la page d'accueil de monitoring
    if os.path.exists(TEMPLATE_PATH):
        with open(TEMPLATE_PATH, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>Raven API - Interface non trouvee</h1>"

@app.get("/health")
def health():
    return {"status": "ok", "engine": "Raven", "version": "1.0.0"}

@app.get("/api/v1/watch", response_model=ResultContract)
def get_watch(siren: str = Query("383474814")):
    return watch_company(siren)
