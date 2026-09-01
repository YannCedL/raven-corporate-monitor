# Modèles Pydantic pour le microservice RAVEN Corporate Monitor (Veille BODACC NLP v2)

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field

class LegalNoticeEvent(BaseModel):
    id: Optional[str] = Field(None, description="Identifiant unique de la notice BODACC")
    year: Optional[str] = Field(None, description="Année de parution (ex: 2024)")
    date: Optional[str] = Field(None, description="Date de parution ou d'enregistrement (YYYY-MM-DD)")
    type: Optional[str] = Field(None, description="Type d'avis ou famille d'avis (ex: Modifications diverses)")
    category: str = Field(default="MODIFICATION_DIVERS", description="Catégorie : DEPOT_COMPTES, NOMINATION_GERANCE, FUSION_APPORT, PROCEDURE_COLLECTIVE, FIN_PROCEDURE, MODIFICATION_DIVERS")
    category_label: str = Field(default="Modification Diverses", description="Libellé lisible de la catégorie")
    category_color: str = Field(default="amber", description="Couleur de badge (emerald, sky, indigo, rose, amber)")
    is_risk_alert: bool = Field(default=False, description="True si l'annonce représente une alerte de risque juridique")
    risk_level: str = Field(default="normal", description="Niveau de risque (normal, high)")
    detail_texte_brut: str = Field(..., description="Texte brut décodé depuis modificationsgenerales ou acte")
    modificationsgenerales: Optional[Dict[str, Any]] = Field(None, description="Dictionnaire décodé modificationsgenerales")
    acte: Optional[Dict[str, Any]] = Field(None, description="Dictionnaire décodé acte (fusions, cessions, apports)")
    source: str = Field(default="BODACC", description="Bulletin Officiel d'origine (BODACC-A, BODACC-B, BODACC-C)")
    tribunal: Optional[str] = Field(None, description="Tribunal de Commerce / Greffe d'enregistrement")
    reference: Optional[str] = Field(None, description="Référence ou numéro de parution")
    url: Optional[str] = Field(None, description="URL complète d'annonce sur bodacc.fr")

class LegalMonitorResult(BaseModel):
    siren: str = Field(..., description="Numéro SIREN de l'entreprise surveillée")
    company_name: Optional[str] = Field(None, description="Raison sociale de l'entreprise")
    monitoring_status: str = Field(default="surveillance_active", description="Statut de la veille")
    events: List[LegalNoticeEvent] = Field(default_factory=list, description="Liste des annonces BODACC extraites")
    yearly_legal_notices_history: Dict[str, List[dict]] = Field(default_factory=dict, description="Annonces ventilées par année")
    category_breakdown: Dict[str, int] = Field(default_factory=dict, description="Ventilation par catégorie d'actes")
    years_covered: List[str] = Field(default_factory=list, description="Liste des années couvertes par la veille")
    total_alerts: int = Field(default=0, description="Nombre total d'annonces légales publiées")
    total_risk_alerts: int = Field(default=0, description="Nombre d'alertes de risque juridique identifiées")
    harvest_truncated: bool = Field(default=False, description="True si le nombre d'annonces dépasse le plafond de moisson")
    total_available_records: Optional[int] = Field(default=None, description="Nombre total de parutions disponibles sur l'API BODACC")
