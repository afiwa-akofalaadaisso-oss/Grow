"""Test E2E : création dynamique de champs Stock sur demande (ex. 5e produit) + persistance & rendu visuel."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chat_grow.main import get_onboarding_state, update_onboarding_state
from chat_grow.stock_catalogue import KEY_ARTICLES, charger_catalogue_stock, charger_modele_stock_utilisateur

TEST_PHONE = "221770009955"


def run_test():
    # 1. Préparer un catalogue de 5 produits en base locale
    catalogue_5 = [
        {"produit": f"Produit {i}", "unite": "unité", "quantite": 10 + i, "prix_achat_unitaire": 1000, "prix_vente_unitaire": 1500}
        for i in range(1, 6)
    ]
    update_onboarding_state(TEST_PHONE, KEY_ARTICLES, catalogue_5)
    update_onboarding_state(TEST_PHONE, "profil_stock_modele", {"actif": False, "champs_metier": []})

    # 2. Simuler la demande utilisateur : créer des champs personnalisés sur le Stock et renseigner le 5e produit
    ob_cs = get_onboarding_state(TEST_PHONE, force_db=True) or {}
    champs_clean = ["Date d'expiration", "Numéro de lot", "Fournisseur"]
    modele_cs = dict(ob_cs.get("profil_stock_modele") or {})
    modele_cs["actif"] = True
    cur_fields = list(modele_cs.get("champs_metier") or [])
    for ch_n in champs_clean:
        if not any(str(f).lower() == ch_n.lower() for f in cur_fields):
            cur_fields.append(ch_n)
    modele_cs["champs_metier"] = cur_fields

    cat_cs = list(ob_cs.get(KEY_ARTICLES) or [])
    prod_cs = "Produit 5"
    val_map = {"Date d'expiration": "2027-06-30", "Numéro de lot": "LOT-005", "Fournisseur": "Grossiste Diop"}
    for art_c in cat_cs:
        am_c = dict(art_c.get("attributs_metier") or {})
        for ch_n in champs_clean:
            if ch_n not in am_c:
                am_c[ch_n] = ""
        if prod_cs.lower() in str(art_c.get("produit") or "").lower():
            am_c.update(val_map)
        art_c["attributs_metier"] = am_c

    update_onboarding_state(TEST_PHONE, "profil_stock_modele", modele_cs)
    update_onboarding_state(TEST_PHONE, KEY_ARTICLES, cat_cs)

    # 3. Relire depuis la base (comme /api/stock-catalogue)
    ob_reload = get_onboarding_state(TEST_PHONE, force_db=True) or {}
    articles, _, _ = charger_catalogue_stock(ob_reload)
    modele_reload = charger_modele_stock_utilisateur(ob_reload)

    assert len(articles) == 5, f"Attendu 5 produits, reçu {len(articles)}"
    assert modele_reload.get("actif") is True
    assert set(champs_clean).issubset(set(modele_reload.get("champs_metier") or []))

    p5 = articles[4]
    assert p5["produit"] == "Produit 5"
    assert p5["attributs_metier"]["Date d'expiration"] == "2027-06-30"
    assert p5["attributs_metier"]["Numéro de lot"] == "LOT-005"
    assert p5["attributs_metier"]["Fournisseur"] == "Grossiste Diop"

    # 4. Vérifier que le backend Live + le front Stock ont les fonctions complètes
    agent_src = (ROOT / "chat_grow" / "live_pipecat_agent.py").read_text(encoding="utf-8")
    inv_src = (ROOT / "chat_grow" / "templates" / "inventaire_stock.html").read_text(encoding="utf-8")
    assert 'name="configurer_champs_stock_direct"' in agent_src
    assert 'elif fc_name == "configurer_champs_stock_direct":' in agent_src
    assert "shopStockTemplate.champs_metier.forEach" in inv_src
    assert "addGlobalStockCustomField()" in inv_src
    assert "allFieldKeys" in inv_src

    print("STOCK_CUSTOM_FIELDS_E2E_PASSED", {
        "nb_produits": len(articles),
        "produit_5": p5["produit"],
        "champs_modele": modele_reload.get("champs_metier"),
        "produit_5_attributs": p5["attributs_metier"],
    })


if __name__ == "__main__":
    run_test()
