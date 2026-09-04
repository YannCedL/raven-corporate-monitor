import json
import pytest
from raven_corporate_monitor.watcher import parse_bodacc_notice, classify_notice, watch_company

def test_parse_bodacc_notice_modificationsgenerales_json():
    raw_modifs = json.dumps({"descriptif": "Modification de la gérance et de l'objet social"})
    fields = {"modificationsgenerales": raw_modifs}
    
    text, modifs_dict, acte_dict = parse_bodacc_notice(fields)
    assert text == "Modification de la gérance et de l'objet social"
    assert modifs_dict is not None
    assert modifs_dict["descriptif"] == "Modification de la gérance et de l'objet social"

def test_parse_bodacc_notice_acte_json():
    raw_acte = json.dumps({"descriptif": "Apport partiel d'actif et fusion de filiale"})
    fields = {"acte": raw_acte}
    
    text, modifs_dict, acte_dict = parse_bodacc_notice(fields)
    assert text == "Apport partiel d'actif et fusion de filiale"
    assert acte_dict is not None
    assert acte_dict["descriptif"] == "Apport partiel d'actif et fusion de filiale"

def test_parse_bodacc_notice_fallback():
    fields = {
        "familleavis_lib": "Modifications diverses",
        "typeavis_lib": "Avis initial"
    }
    text, modifs_dict, acte_dict = parse_bodacc_notice(fields)
    assert text == "Modifications diverses - Avis initial"

def test_zero_false_positive_mandate_cessation():
    """
    RÈGLE ABSOLUE ZÉRO FAKE RISQUE :
    Une cessation de fonctions d'un dirigeant ou une démission ne doit JAMAIS
    déclencher d'alerte rouge de faillite / liquidation.
    """
    cat, lbl, clr, is_risk, risk_lvl = classify_notice(
        "Cessation de fonctions de M. X en qualité d'administrateur",
        "Modifications diverses"
    )
    assert cat == "NOMINATION_GERANCE"
    assert is_risk is False
    assert risk_lvl == "normal"

    cat2, _, _, is_risk2, _ = classify_notice(
        "Démission du Directeur Général Délégué et fin de mandat",
        "Avis de modification"
    )
    assert cat2 == "NOMINATION_GERANCE"
    assert is_risk2 is False

def test_zero_false_positive_tup_restructuring():
    """
    Une restructuration par TUP (Transmission Universelle de Patrimoine)
    ou dissolution sans liquidation doit être FUSION_APPORT sans alerte de risque.
    """
    cat, lbl, clr, is_risk, risk_lvl = classify_notice(
        "Dissolution sans liquidation par suite de transmission universelle de patrimoine à l'associé unique",
        "Avis de dissolution"
    )
    assert cat == "FUSION_APPORT"
    assert is_risk is False
    assert risk_lvl == "normal"

def test_real_judicial_insolvency_detection():
    """
    Une véritable procédure collective au tribunal doit lever une alerte de risque rouge.
    """
    cat, lbl, clr, is_risk, risk_lvl = classify_notice(
        "Jugement prononçant l'ouverture d'une procédure de liquidation judiciaire",
        "Procédures collectives"
    )
    assert cat == "PROCEDURE_COLLECTIVE"
    assert is_risk is True
    assert risk_lvl == "high"
    assert clr == "rose"

    cat2, _, _, is_risk2, risk_lvl2 = classify_notice(
        "Jugement de redressement judiciaire et constatation de la cessation des paiements",
        "Procédures collectives"
    )
    assert cat2 == "PROCEDURE_COLLECTIVE"
    assert is_risk2 is True
    assert risk_lvl2 == "high"

def test_watch_company_pagination_saint_gobain():
    """
    Vérifie le déplafonnement de la pagination BODACC :
    Saint-Gobain possède 136+ annonces commerciales. L'ancien code plafonnait à 100.
    Le nouveau doit moissonner plus de 100 alertes.
    """
    contract = watch_company("542039532")
    res = contract.result
    assert res is not None
    assert res["siren"] == "542039532"
    assert res["total_alerts"] > 100
    assert len(res["events"]) > 100
    assert len(res["years_covered"]) >= 5
    assert contract.confidence == 1.0

@pytest.mark.parametrize("query,expected_siren,expected_name_substr", [
    ("306138900", "306138900", "DECATHLON"),
    ("572076396", "572076396", "HERMES"),
    ("491904546", "491904546", "COMUTO"),
    ("383474814", "383474814", "AIRBUS"),
])
def test_watch_company_panel_diversifie(query, expected_siren, expected_name_substr):
    contract = watch_company(query)
    assert contract is not None
    res = contract.result
    assert res["siren"] == expected_siren
    assert expected_name_substr in res["company_name"].upper()
    if expected_siren == "383474814":
        assert "NIKE" not in res["company_name"].upper()
    assert res["total_alerts"] >= 1
    assert len(res["events"]) >= 1
    assert contract.confidence == 1.0

def test_watch_company_fallback():
    contract = watch_company("000000000")
    res = contract.result
    assert res is not None
    assert res["siren"] == "000000000"
    assert res["total_alerts"] == 0
    assert contract.confidence == 0.0

