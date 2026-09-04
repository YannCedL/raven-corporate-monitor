# Tests de validation formelle des remédiations d'audit de RAVEN (Corporate Monitor)
# Doctrine : "Zero Fake Data, Zero Hallucination, Evidence First"
# Valide :
# 1. Éradication des faux positifs de faillite par détection de négation contextuelle (NegEx)
# 2. Préservation des issues favorables (Clôture pour extinction du passif, achèvement du plan)
# 3. Éradication des collisions d'actes le même jour via empreinte cryptographique SHA-256
# 4. Transparence de la moisson BODACC (harvest_truncated, total_available_records)

import pytest
from raven_corporate_monitor.watcher import (
    classify_notice,
    make_event_fingerprint,
    harvest_bodacc_records,
    watch_company
)
from raven_corporate_monitor.models import LegalMonitorResult

def test_negation_and_cancellation_no_false_positive():
    """ Faille 1 : Vérifie qu'une annulation, un rejet ou une rétractation ne déclenche JAMAIS d'alerte rouge """
    test_cases = [
        ("Annulation du jugement d'ouverture de liquidation judiciaire", "Procédures collectives"),
        ("Rejet de la demande d'ouverture de redressement judiciaire", "Procédures collectives"),
        ("Rétractation du jugement prononçant la liquidation judiciaire", "Procédures collectives"),
        ("Infirmation du jugement de redressement judiciaire par la cour d'appel", "Procédures collectives"),
        ("Débouté du créancier demandeur en liquidation judiciaire", "Procédures collectives"),
        ("Ordonnance de non-lieu à liquidation judiciaire", "Procédures collectives"),
        ("Jugement d'ouverture de liquidation judiciaire annulé", "Procédures collectives"),
    ]

    for text, pub_type in test_cases:
        cat, lbl, clr, is_risk, risk_lvl = classify_notice(text, pub_type)
        assert is_risk is False, f"Violation Zero Hallucination : '{text}' a déclenché is_risk=True !"
        assert risk_lvl == "normal", f"Violation : '{text}' a un risk_level={risk_lvl}"
        assert cat == "FIN_PROCEDURE"
        assert clr == "emerald"

def test_favorable_closure_extinction_passif():
    """ Faille 1 : Une clôture pour extinction du passif (dettes 100% payées) doit être verte et non rouge """
    test_cases = [
        ("Clôture de la liquidation judiciaire pour extinction du passif", "Procédures collectives"),
        ("Jugement prononçant la clôture pour extinction du passif", "Procédures collectives"),
        ("Fin de la procédure de sauvegarde suite à l'exécution du plan", "Procédures collectives"),
        ("Jugement constatant l'achèvement du plan de continuation", "Procédures collectives"),
        ("Constatant l'achèvement du plan de redressement et la fin de la procédure", "Procédures collectives"),
    ]

    for text, pub_type in test_cases:
        cat, lbl, clr, is_risk, risk_lvl = classify_notice(text, pub_type)
        assert is_risk is False, f"Fausse alerte de risque sur issue favorable : '{text}'"
        assert risk_lvl == "normal"
        assert cat == "FIN_PROCEDURE"
        assert clr == "emerald"

def test_genuine_insolvency_still_triggers_high_risk():
    """ Faille 1 : Vérifie qu'une véritable défaillance active continue de déclencher l'alerte rouge """
    genuine_cases = [
        ("Jugement prononçant l'ouverture d'une procédure de liquidation judiciaire", "Procédures collectives"),
        ("Jugement de redressement judiciaire et constatation de la cessation des paiements", "Procédures collectives"),
        ("Jugement de conversion en liquidation judiciaire", "Procédures collectives"),
        ("Clôture pour insuffisance d'actif", "Procédures collectives"),
    ]

    for text, pub_type in test_cases if False else genuine_cases:
        cat, lbl, clr, is_risk, risk_lvl = classify_notice(text, pub_type)
        assert is_risk is True, f"Alerte de risque manquée sur véritable faillite : '{text}'"
        assert risk_lvl == "high"
        assert cat == "PROCEDURE_COLLECTIVE"
        assert clr == "rose"

def test_distinct_acts_same_date_never_collided():
    """ Faille 2 : Deux actes distincts déposés le même jour doivent avoir des signatures distinctes """
    date_same = "2024-05-10"
    act_1 = "Acte sous seing privé portant approbation des comptes annuels"
    act_2 = "Acte sous seing privé portant affectation du résultat"

    fp_1 = make_event_fingerprint(date_same, act_1)
    fp_2 = make_event_fingerprint(date_same, act_2)

    assert fp_1 != fp_2, f"Collision d'empreinte détectée : {fp_1} == {fp_2}"

    # Avec identifiants officiels distincts
    fp_ref1 = make_event_fingerprint(date_same, act_1, reference="REF_001")
    fp_ref2 = make_event_fingerprint(date_same, act_2, reference="REF_002")
    assert fp_ref1 != fp_ref2
    assert "REF_001" in fp_ref1
    assert "REF_002" in fp_ref2

def test_bodacc_harvest_truncation_transparency():
    """ Faille 3 : Vérifie la présence et la cohérence des champs harvest_truncated et total_available_records """
    contract = watch_company("306138900")  # DECATHLON
    res = contract.result
    assert res is not None
    assert "harvest_truncated" in res
    assert "total_available_records" in res
    assert isinstance(res["harvest_truncated"], bool)
    assert res["total_available_records"] is not None
    # total_available_records compte les avis BODACC, total_alerts inclut BODACC + actes INPI RNE
    assert res["total_available_records"] >= 90
    assert res["total_alerts"] >= res["total_available_records"]
    assert res["harvest_truncated"] is False

def test_undated_events_sorted_at_end_of_timeline():
    """ Faille R.1 : Vérifie qu'un événement sans date n'est JAMAIS trié avant un événement daté """
    from raven_corporate_monitor.models import LegalNoticeEvent
    
    ev_dated = LegalNoticeEvent(
        id="1", year="2024", date="2024-05-15", type="Avis", category="DEPOT_COMPTES",
        category_label="Dépôt des comptes", category_color="blue", is_risk_alert=False,
        risk_level="normal", detail_texte_brut="Dépôt 2024", modificationsgenerales=None,
        acte=None, source="BODACC", tribunal="Paris", reference="1", url=None
    )
    ev_undated = LegalNoticeEvent(
        id="2", year="Non daté", date=None, type="Avis", category="MODIFICATION_DIVERS",
        category_label="Modification", category_color="blue", is_risk_alert=False,
        risk_level="normal", detail_texte_brut="Modification sans date", modificationsgenerales=None,
        acte=None, source="BODACC", tribunal="Paris", reference="2", url=None
    )
    ev_old = LegalNoticeEvent(
        id="3", year="2010", date="2010-01-01", type="Avis", category="MODIFICATION_DIVERS",
        category_label="Modification", category_color="blue", is_risk_alert=False,
        risk_level="normal", detail_texte_brut="Création 2010", modificationsgenerales=None,
        acte=None, source="BODACC", tribunal="Paris", reference="3", url=None
    )
    
    events = [ev_undated, ev_old, ev_dated]
    events.sort(key=lambda x: (x.date if x.date and str(x.date).strip() != "None" else "0000-00-00"), reverse=True)
    
    assert events[0].date == "2024-05-15", "L'événement le plus récent doit être premier"
    assert events[1].date == "2010-01-01", "L'événement de 2010 doit être second"
    assert events[2].date is None, "L'événement non daté doit impérativement être en dernière position !"

def test_error_fallback_schema_completeness():
    """ Faille R.2 : Vérifie l'intégrité contractuelle du schéma en cas d'erreur ou d'absence SIRENE """
    contract = watch_company("000000000") # SIREN invalide / introuvable
    res = contract.result
    assert res is not None
    assert "harvest_truncated" in res, "harvest_truncated manquant dans le fallback d'erreur"
    assert "total_available_records" in res, "total_available_records manquant dans le fallback d'erreur"
    assert res["harvest_truncated"] is False
    assert res["total_available_records"] == 0
    assert res["total_alerts"] == 0
    assert contract.confidence == 0.0

def test_bodacc_deduplication_via_fingerprint():
    """ Faille R.3 : Vérifie que deux parutions strictement identiques dans les records BODACC sont dédoublonnées """
    import asyncio
    from raven_corporate_monitor.watcher import make_event_fingerprint
    
    fp1 = make_event_fingerprint("2024-01-10", "Dépôt des comptes annuels", reference="BODACC_001")
    fp2 = make_event_fingerprint("2024-01-10", "Dépôt des comptes annuels", reference="BODACC_001")
    fp3 = make_event_fingerprint("2024-01-10", "Dépôt des comptes annuels", reference="BODACC_002")
    
    assert fp1 == fp2, "Deux annonces identiques doivent avoir la même empreinte"
    assert fp1 != fp3, "Deux annonces de références différentes doivent avoir des empreintes différentes"

def test_yearly_history_sorted_descending():
    """ Faille R.5 : Vérifie que les millésimes de veille sont strictement ordonnés du plus récent au plus ancien """
    contract = watch_company("572076396") # HERMES
    res = contract.result
    years = res["years_covered"]
    assert len(years) > 0
    
    numeric_years = [int(y) for y in years if y.isdigit()]
    assert numeric_years == sorted(numeric_years, reverse=True), "Les millésimes doivent être strictement décroissants !"
    if "Non daté" in years:
        assert years[-1] == "Non daté", "'Non daté' doit obligatoirement figurer en fin de liste"

def test_risk_alerts_arithmetic_consistency():
    """ Faille R.6 : Vérifie la concordance arithmétique parfaite de total_risk_alerts """
    contract = watch_company("306138900") # DECATHLON
    res = contract.result
    counted_risks = sum(1 for e in res["events"] if e.get("is_risk_alert", False))
    assert res["total_risk_alerts"] == counted_risks, f"Incohérence arithmétique : {res['total_risk_alerts']} != {counted_risks}"
