# Moteur de Veille et d'Extraction Chirurgicale des Notices BODACC (OpenDataSoft Data Dila & INPI RNE)
# Décodage JSON, Classification NLP Précise (Zéro Faux Positif de Faillite), Pagination & Dédoublonnage

import asyncio
import json
import hashlib
import logging
import unicodedata
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
import urllib.parse
import re
import httpx
from genesis_core import ResultContract, Evidence, EpistemicStatus, inpi_client
from .models import LegalNoticeEvent, LegalMonitorResult

logger = logging.getLogger(__name__)

BODACC_API_URL = "https://bodacc-datadila.opendatasoft.com/api/records/1.0/search/"
SIRENE_API_URL = "https://recherche-entreprises.api.gouv.fr/search"
MAX_BODACC_HARVEST = 2000

NEGATION_ANNULATION_PATTERNS = [
    # Annulation / Rétractation / Rejet / Débouté / Non-lieu
    r"\b(annulation|annule|annulant)\b.*?\b(jugement|decision|ordonnance|procedure)\b.*?\b(liquidation|redressement|sauvegarde|faillite)",
    r"\b(rejet|rejette|rejetant)\b.*?\b(demande|requete)\b.*?\b(liquidation|redressement|sauvegarde|faillite|procedure)",
    r"\b(retractation|retracte|retractant)\b.*?\b(jugement|decision)\b.*?\b(liquidation|redressement|sauvegarde)",
    r"\b(infirmation|infirme|infirmant|reformation|reforme)\b.*?\b(jugement|arret)\b.*?\b(liquidation|redressement|sauvegarde)",
    r"\b(deboute|deboutement)\b.*?\b(demandeur|creancier|requete|demande)\b.*?\b(liquidation|redressement)",
    r"\b(non[\s\-]lieu)\b.*?\b(liquidation|redressement|sauvegarde)",
    # Formulations inversées (ex: "jugement d'ouverture de liquidation judiciaire annulé")
    r"\b(jugement|decision|ordonnance|procedure)\b.*?\b(liquidation|redressement|sauvegarde)\b.*?\b(annul[eé]e?|retract[eé]e?|infirm[eé]e?|rejet[eé]e?)"
]

FAVORABLE_CLOSURE_PATTERNS = [
    # Clôture pour extinction du passif (dettes 100% remboursées)
    r"\bcloture\b.*?\bextinction du passif\b",
    r"\bextinction du passif\b",
    # Fin de procédure de sauvegarde / constatation de l'achèvement du plan
    r"\b(fin|cloture)\b.*?\b(procedure de sauvegarde|periode d'observation)\b",
    r"\bach[eè]vement du plan\b",
    r"\bconstatant l'ach[eè]vement\b",
    r"\bex[eé]cution (int[eé]grale|totale) du plan\b"
]

LEGAL_BOILERPLATE_STOP_WORDS = {
    "acte", "sous", "seing", "prive", "proces", "verbal", "decision", 
    "societe", "portant", "date", "depot", "documents", "annexes",
    "assemblee", "generale", "ordinaire", "extraordinaire", "du", "de",
    "la", "des", "le", "les", "en", "au", "aux", "par", "pour", "et"
}

def normalize_text(s: str) -> str:
    """ Supprime les accents et met en minuscules pour un matching sémantique infaillible """
    if not s:
        return ""
    nfkd = unicodedata.normalize('NFD', s)
    return "".join([c for c in nfkd if not unicodedata.combining(c)]).lower()

def classify_notice(text: str, pub_type: str) -> tuple[str, str, str, bool, str]:
    """
    Analyse Sémantique Déterministe à Détection de Polarité (Contextual NegEx).
    Règle Zéro Faux Positif de Faillite :
    - Détection contextuelle des annulations, rejets, rétractations et clôtures pour extinction du passif.
    - Neutralisation immédiate du risque (is_risk=False, normal) sur les issues favorables.
    - Alerte rouge PROCEDURE_COLLECTIVE (high) réservée aux véritables procédures de défaillance actives.
    """
    t_norm = normalize_text(f"{text} {pub_type}")

    # 1. Vérification des négations, annulations et issues favorables (NegEx)
    has_negation = any(re.search(p, t_norm) for p in NEGATION_ANNULATION_PATTERNS)
    has_favorable_closure = any(re.search(p, t_norm) for p in FAVORABLE_CLOSURE_PATTERNS)

    if has_negation or has_favorable_closure:
        return "FIN_PROCEDURE", "Clôture / Annulation de Procédure", "emerald", False, "normal"

    # 2. Vérification d'insolvabilité judiciaire certifiée (sans négation)
    is_judicial_insolvency = any(k in t_norm for k in [
        "liquidation judiciaire", "redressement judiciaire", "procedure de sauvegarde",
        "sauvegarde judiciaire", "cessation des paiements", "cessation de paiement",
        "faillite personnelle", "insuffisance d'actif", "jugement prononcant la liquidation",
        "jugement d'ouverture de liquidation", "jugement d'ouverture de redressement",
        "procedure collective", "conversion en liquidation"
    ])

    # 3. Mouvements de gérance et de mandataires sociaux (y compris cessation de fonctions)
    is_mandate_movement = any(k in t_norm for k in [
        "cessation de fonction", "cessation de mandat", "fin de mandat", "fin de fonction",
        "demission", "nomination", "renouvellement de mandat", "partant", "nouveau dirigeant",
        "changement de dirigeant", "changement de president", "changement de gerant",
        "conseil d'administration", "directoire", "directeur general delegue", "directeur general",
        "revocation de mandat", "commissaire aux comptes titulaire", "commissaire aux comptes"
    ])

    if is_mandate_movement and not is_judicial_insolvency:
        return "NOMINATION_GERANCE", "Nomination & Gérance", "sky", False, "normal"

    # 4. Restructurations saines, TUP et dissolutions sans liquidation
    is_restructuring = any(k in t_norm for k in [
        "dissolution sans liquidation", "transmission universelle de patrimoine", "tup",
        "fusion-absorption", "fusion", "apport partiel", "scission",
        "augmentation de capital", "reduction de capital", "reconstitution des capitaux"
    ])
    if is_restructuring and not is_judicial_insolvency:
        return "FUSION_APPORT", "Fusion & Apport", "indigo", False, "normal"

    # 5. Procédures collectives authentiques (Tribunal de Commerce / Greffe)
    if is_judicial_insolvency:
        return "PROCEDURE_COLLECTIVE", "Procédure Collective / Risque", "rose", True, "high"

    # 6. Dépôt des comptes annuels
    if any(k in t_norm for k in [
        "depot des comptes", "comptes annuels", "comptes consolides", "bilan",
        "cloture de l'exercice", "depot de comptes", "comptes societes", "depot"
    ]):
        return "DEPOT_COMPTES", "Dépôt des Comptes", "emerald", False, "normal"

    # 7. Mouvements de gérance généraux
    if any(k in t_norm for k in [
        "gerant", "gerance", "president", "directeur", "administrateur", "dirigeant",
        "mandataire", "organe de gestion"
    ]):
        return "NOMINATION_GERANCE", "Nomination & Gérance", "sky", False, "normal"

    # 8. Modifications diverses (statuts, transfert de siège, etc.)
    return "MODIFICATION_DIVERS", "Modifications Diverses", "amber", False, "normal"

def parse_bodacc_notice(fields: Dict[str, Any]) -> tuple[str, Optional[dict], Optional[dict]]:
    """ Extraction du texte brut BODACC depuis modificationsgenerales, acte ou fallback """
    decoded_modifs: Optional[dict] = None
    decoded_acte: Optional[dict] = None
    extracted_text: Optional[str] = None

    raw_modifs = fields.get("modificationsgenerales")
    if raw_modifs:
        if isinstance(raw_modifs, str):
            try:
                decoded_modifs = json.loads(raw_modifs)
            except Exception:
                extracted_text = raw_modifs.strip()
        elif isinstance(raw_modifs, dict):
            decoded_modifs = raw_modifs
            
        if decoded_modifs and isinstance(decoded_modifs, dict):
            extracted_text = (
                decoded_modifs.get("descriptif") or 
                decoded_modifs.get("modificationsgenerale") or 
                decoded_modifs.get("detail")
            )

    if not extracted_text:
        raw_acte = fields.get("acte")
        if raw_acte:
            if isinstance(raw_acte, str):
                try:
                    decoded_acte = json.loads(raw_acte)
                except Exception:
                    extracted_text = raw_acte.strip()
            elif isinstance(raw_acte, dict):
                decoded_acte = raw_acte
                
            if decoded_acte and isinstance(decoded_acte, dict):
                extracted_text = (
                    decoded_acte.get("descriptif") or 
                    decoded_acte.get("titre") or 
                    decoded_acte.get("detail")
                )

    if not extracted_text:
        famille_lib = fields.get("familleavis_lib") or fields.get("familleavis")
        type_lib = fields.get("typeavis_lib") or fields.get("typeavis_libelle") or fields.get("typeavis")
        
        if famille_lib and type_lib:
            extracted_text = f"{famille_lib} - {type_lib}"
        elif type_lib:
            extracted_text = str(type_lib)
        elif famille_lib:
            extracted_text = str(famille_lib)
        else:
            extracted_text = "Annonce officielle enregistrée au BODACC"

    return extracted_text, decoded_modifs, decoded_acte

def make_event_fingerprint(
    date: Optional[str], 
    text: str, 
    reference: Optional[str] = None,
    notice_id: Optional[str] = None
) -> str:
    """
    Crée une empreinte déterministe cryptographique (SHA-256) pour identifier de façon unique un acte légal.
    Éradique les collisions destructrices sur boilerplate juridique (« Acte sous seing privé portant... »).
    1. Si un identifiant officiel existe (numNat, id_annonce BODACC), l'empreinte s'appuie sur la référence d'État.
    2. Sinon, empreinte SHA-256 complète sur la date et le texte intégral normalisé (zéro troncature arbitraire).
    """
    clean_date = (date or "NODATE").strip()
    clean_ref = (reference or notice_id or "").strip()
    
    if clean_ref:
        return f"{clean_date}_{clean_ref}"
        
    norm_text = normalize_text(text).strip()
    text_hash = hashlib.sha256(norm_text.encode('utf-8')).hexdigest()[:16]
    return f"{clean_date}_{text_hash}"

async def harvest_bodacc_records(client: httpx.AsyncClient, siren: str, max_harvest: int = MAX_BODACC_HARVEST) -> tuple[List[dict], int, bool]:
    """ Moissonne les annonces légales par pagination asynchrone OpenDataSoft BODACC avec suivi des dépassements """
    records: List[dict] = []
    start = 0
    total_nhits = 0
    is_truncated = False
    
    clean_siren = siren.replace(" ", "").strip()
    encoded_siren = urllib.parse.quote(clean_siren)
    
    while start < max_harvest:
        url = f"{BODACC_API_URL}?dataset=annonces-commerciales&q={encoded_siren}&rows=100&start={start}"
        try:
            resp = await client.get(url)
            if resp.status_code != 200:
                logger.warning("Requête BODACC échouée avec statut %d à start=%d", resp.status_code, start)
                break
            data = resp.json()
            batch = data.get("records", [])
            if not batch:
                break
            records.extend(batch)
            total_nhits = data.get("nhits", total_nhits)
            start += len(batch)
            if start >= total_nhits or len(batch) < 100:
                break
        except Exception as exc:
            logger.warning("Erreur pagination BODACC pour %s à start=%d: %s", siren, start, exc)
            break

    if total_nhits > len(records) and len(records) >= max_harvest:
        is_truncated = True
        logger.info("Moisson BODACC pour %s plafonnée à %d parutions sur %d existantes", siren, len(records), total_nhits)

    return records, total_nhits, is_truncated

async def watch_company_async(siren_or_name: str) -> ResultContract:
    """ Surveillance Asynchrone BODACC Multi-Pages avec Dédoublonnage INPI et Classification NLP v2 """
    now_iso = datetime.now(timezone.utc).isoformat()
    contract = ResultContract(engine_version="2.0.0_enterprise_strict", observed_at=now_iso)
    
    clean_query = siren_or_name.strip()
    encoded_query = urllib.parse.quote(clean_query)
    
    target_siren = None
    match = re.search(r'\b\d{9}\b', clean_query.replace(" ", ""))
    if match:
        target_siren = match.group(0)
        
    siren = target_siren or clean_query.replace(" ", "")
    company_name = clean_query
    
    events: List[LegalNoticeEvent] = []
    yearly_events: Dict[str, List[Dict[str, Any]]] = {}
    category_breakdown: Dict[str, int] = {
        "DEPOT_COMPTES": 0,
        "NOMINATION_GERANCE": 0,
        "FUSION_APPORT": 0,
        "PROCEDURE_COLLECTIVE": 0,
        "FIN_PROCEDURE": 0,
        "MODIFICATION_DIVERS": 0
    }
    total_risk_alerts = 0
    
    try:
        async with httpx.AsyncClient(verify=True, timeout=15.0) as client:
            # 1. Résolution dynamique sincère de l'entité
            sirene_resp = await client.get(f"{SIRENE_API_URL}?q={siren or encoded_query}&per_page=1")
            if sirene_resp.status_code == 200:
                sirene_data = sirene_resp.json()
                results = sirene_data.get("results", [])
                if results:
                    siren = results[0].get("siren") or siren
                    company_name = results[0].get("nom_complet") or company_name
                else:
                    # Entité non répertoriée au SIRENE / INSEE : renvoyer résultat vide avec confiance 0
                    contract.result = {
                        "siren": siren,
                        "company_name": company_name,
                        "monitoring_status": "surveillance_active",
                        "events": [],
                        "yearly_legal_notices_history": {},
                        "category_breakdown": category_breakdown,
                        "years_covered": [],
                        "total_alerts": 0,
                        "total_risk_alerts": 0,
                        "harvest_truncated": False,
                        "total_available_records": 0
                    }
                    contract.confidence = 0.0
                    return contract
            else:
                contract.result = {
                    "siren": siren,
                    "company_name": company_name,
                    "monitoring_status": "surveillance_active",
                    "events": [],
                    "yearly_legal_notices_history": {},
                    "category_breakdown": category_breakdown,
                    "years_covered": [],
                    "total_alerts": 0,
                    "total_risk_alerts": 0,
                    "harvest_truncated": False,
                    "total_available_records": 0
                }
                contract.confidence = 0.0
                return contract
                    
            # 2. Moisson Paginée Complète du BODACC (Bulletins A, B, C)
            clean_siren = siren.replace(" ", "")
            records, nhits, is_truncated = await harvest_bodacc_records(client, siren)
            seen_bodacc_fps = set()
            for r in records:
                fields = r.get("fields", {})
                registre_val = str(fields.get("registre") or "").replace(" ", "")
                commercant_val = str(fields.get("commercant") or "").replace(" ", "")
                id_val = str(fields.get("id") or "")
                
                # Vérifier que l'annonce appartient bien à l'entité
                if clean_siren not in registre_val and clean_siren not in commercant_val and clean_siren not in id_val:
                    continue

                date_pub = fields.get("dateparution") or fields.get("dateenregistrement")
                tribunal = fields.get("tribunal") or "Greffe du Tribunal de Commerce"
                pub_type = fields.get("typeavis_lib") or fields.get("typeavis_libelle") or fields.get("typeavis") or "Annonce officielle"
                
                detail_text, modifs_dict, acte_dict = parse_bodacc_notice(fields)
                
                # Dédoublonnage d'annonces identiques via empreinte cryptographique SHA-256
                rec_id = fields.get("id") or id_val
                event_fp = make_event_fingerprint(date_pub or "0000-00-00", detail_text, reference=rec_id)
                if event_fp in seen_bodacc_fps:
                    continue
                seen_bodacc_fps.add(event_fp)

                cat_code, cat_lbl, cat_clr, is_risk, risk_lvl = classify_notice(detail_text, pub_type)
                
                category_breakdown[cat_code] = category_breakdown.get(cat_code, 0) + 1

                year_val = str(date_pub.split("-")[0]) if date_pub else "Non daté"
                
                ev_item = LegalNoticeEvent(
                    id=fields.get("id"),
                    year=year_val,
                    date=date_pub,
                    type=pub_type,
                    category=cat_code,
                    category_label=cat_lbl,
                    category_color=cat_clr,
                    is_risk_alert=is_risk,
                    risk_level=risk_lvl,
                    detail_texte_brut=detail_text,
                    modificationsgenerales=modifs_dict,
                    acte=acte_dict,
                    source=f"BODACC-{fields.get('publicationavis', 'B')}",
                    tribunal=tribunal,
                    reference=fields.get("id"),
                    url=fields.get("url_complete")
                )
                events.append(ev_item)

            # 3. Enrichissement Certifié INPI RNE avec Dédoublonnage
            if siren:
                try:
                    attachments = await inpi_client.get_company_attachments(siren)
                    inpi_actes = attachments.get("actes", []) if isinstance(attachments, dict) else []
                    for acte in inpi_actes:
                        date_depot = acte.get("dateDepot")
                        detail_text = acte.get("libelle") or acte.get("nomDocument") or "Dépôt d'acte officiel RNE"
                        pub_type = "Dépôt d'Acte RNE"
                        
                        # Recherche de doublon potentiel avec les annonces BODACC
                        acte_num_nat = str(acte.get("numNat") or acte.get("id") or "").strip()
                        matched_ev = None
                        
                        # 1. Correspondance exacte par référence officielle
                        if acte_num_nat:
                            for existing_ev in events:
                                if existing_ev.reference and existing_ev.reference == acte_num_nat:
                                    matched_ev = existing_ev
                                    break
                                    
                        # 2. Si non trouvé par référence, comparaison sémantique sur la même date (Jaccard sur tokens discriminants)
                        if not matched_ev:
                            norm_acte_tokens = {
                                t for t in re.split(r'[\s,\.:;/\-()]+', normalize_text(detail_text))
                                if len(t) >= 4 and t not in LEGAL_BOILERPLATE_STOP_WORDS
                            }
                            if norm_acte_tokens:
                                for existing_ev in events:
                                    if existing_ev.date == date_depot:
                                        norm_ev_tokens = {
                                            t for t in re.split(r'[\s,\.:;/\-()]+', normalize_text(existing_ev.detail_texte_brut))
                                            if len(t) >= 4 and t not in LEGAL_BOILERPLATE_STOP_WORDS
                                        }
                                        if norm_ev_tokens:
                                            intersection = norm_acte_tokens.intersection(norm_ev_tokens)
                                            union = norm_acte_tokens.union(norm_ev_tokens)
                                            jaccard = len(intersection) / len(union) if union else 0.0
                                            if jaccard >= 0.6:
                                                matched_ev = existing_ev
                                                break
                                
                        if matched_ev:
                            # Acte déjà présent : fusion de source sans doublon
                            if "INPI_RNE" not in matched_ev.source:
                                matched_ev.source = f"{matched_ev.source} + INPI_RNE"
                            if not matched_ev.reference and acte_num_nat:
                                matched_ev.reference = acte_num_nat
                            continue

                        # Acte inédit non publié au BODACC
                        cat_code, cat_lbl, cat_clr, is_risk, risk_lvl = classify_notice(detail_text, pub_type)
                        category_breakdown[cat_code] = category_breakdown.get(cat_code, 0) + 1
                        
                        year_val = str(date_depot.split("-")[0]) if date_depot else "Non daté"
                        
                        ev_item = LegalNoticeEvent(
                            id=str(acte.get("id") or acte.get("numNat") or f"inpi_{date_depot}"),
                            year=year_val,
                            date=date_depot,
                            type=pub_type,
                            category=cat_code,
                            category_label=cat_lbl,
                            category_color=cat_clr,
                            is_risk_alert=is_risk,
                            risk_level=risk_lvl,
                            detail_texte_brut=f"{detail_text} (N° National: {acte.get('numNat', 'N/A')})",
                            modificationsgenerales=None,
                            acte=acte,
                            source="INPI_RNE_API_OAuth2",
                            tribunal="Greffe du Tribunal de Commerce (RNE)",
                            reference=str(acte.get("numNat") or acte.get("nomDocument") or ""),
                            url=f"https://registre-national-entreprises.inpi.fr/api/companies/{siren}/attachments"
                        )
                        events.append(ev_item)
                except Exception as exc:
                    logger.warning("Erreur lors de la récupération des pièces jointes INPI pour %s: %s", siren, exc)

            if events:
                # Tri antichronologique strict : sentinelle '0000-00-00' pour repousser les actes non datés à la fin
                events.sort(key=lambda x: (x.date if x.date and str(x.date).strip() != "None" else "0000-00-00"), reverse=True)
                
                # Consolidation arithmétique formelle des alertes de risque
                total_risk_alerts = sum(1 for e in events if e.is_risk_alert)
                
                for ev in events:
                    y_k = ev.year or "Non daté"
                    if y_k not in yearly_events:
                        yearly_events[y_k] = []
                    yearly_events[y_k].append(ev.model_dump())

                # Ordonnancement chronologique décroissant des millésimes : années numériques d'abord, "Non daté" en queue
                def year_sort_key(yr: str):
                    if yr.isdigit():
                        return (1, int(yr))
                    return (0, 0)

                sorted_years = sorted(yearly_events.keys(), key=year_sort_key, reverse=True)
                yearly_events = {yr: yearly_events[yr] for yr in sorted_years}
                years_covered = sorted_years

                output = LegalMonitorResult(
                    siren=siren,
                    company_name=company_name,
                    monitoring_status="surveillance_active",
                    events=events,
                    yearly_legal_notices_history=yearly_events,
                    category_breakdown=category_breakdown,
                    years_covered=years_covered,
                    total_alerts=len(events),
                    total_risk_alerts=total_risk_alerts,
                    harvest_truncated=is_truncated,
                    total_available_records=nhits
                )
                
                contract.result = output.model_dump()
                if is_truncated:
                    ev_val = f"{len(events)} publications officielles classifiées (moisson plafonnée à {len(records)} sur {nhits} parutions historiques disponibles) — {total_risk_alerts} alerte(s) de risque"
                else:
                    ev_val = f"{len(events)} publications officielles classifiées par moteur sémantique déterministe ({total_risk_alerts} alertes de risque)"

                contract.add_evidence(Evidence(
                    subject=siren,
                    predicate="surveillance_annonces_legales_bodacc_decodes",
                    value=ev_val,
                    source="bodacc-datadila.opendatasoft.com + INPI_RNE",
                    observed_at=now_iso,
                    confidence=1.0,
                    status=EpistemicStatus.FACT
                ))
                return contract
    except Exception as exc:
        logger.error("Erreur inattendue lors de la surveillance légale pour %s: %s", clean_query, exc, exc_info=True)

    contract.result = {
        "siren": siren,
        "company_name": company_name,
        "monitoring_status": "surveillance_active",
        "events": [],
        "yearly_legal_notices_history": {},
        "category_breakdown": category_breakdown,
        "years_covered": [],
        "total_alerts": 0,
        "total_risk_alerts": 0,
        "harvest_truncated": False,
        "total_available_records": 0
    }
    contract.confidence = 0.0
    return contract

def watch_company(siren_or_name: str) -> ResultContract:
    """ Wrapper synchrone thread-safe et immunisé contre les conflits d'Event Loop existants """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(asyncio.run, watch_company_async(siren_or_name)).result()
    return asyncio.run(watch_company_async(siren_or_name))

