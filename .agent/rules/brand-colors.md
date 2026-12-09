# Charte Officielle 2 Couleurs Growth (À TOUJOURS RESPECTER)

Ces deux couleurs sont la référence stricte de toute l'interface Growth (Espace PME, Inventaire, Dettes & Créances, Mode Smartphone) :

1. **Couleur 1 — Blanc Pur (`#ffffff`)** :
   - Fond principal de toutes les pages (`background-color: #ffffff`), cartes, modales et champs de saisie.
   - Ne JAMAIS utiliser de fond gris/bleuté `#f8fafc` ni `bg-slate-50`.

2. **Couleur 2 — Menthe Growth (`#a0d9d2`)** :
   - Valeur exacte : **`#a0d9d2`** (survol : **`#8fd0c8`**, bordure : **`#7bc8bf`**).
   - À utiliser en **remplissage plein (`background-color: #a0d9d2`)** sur tous les boutons principaux, onglets actifs, cartes KPI et badges quantité (ex. `[20]`), avec **texte foncé `#0f172a` / `#212121`** pour une lisibilité nette.
   - Pour le texte coloré ou icônes posées sur fond `#ffffff` uniquement : **`#0d9488`** (jamais en fond pâle délavé `#f0fdfa` pour les badges ou boutons qui doivent ressortir).

3. **Dégradé officiel des cartes KPI** :
   - `linear-gradient(135deg, #0f1111 0%, #1a1f1e 62%, #2c4643 100%)` avec texte blanc `#ffffff` (`.growth-kpi-card` / `--growth-card-gradient`).

4. **Arrière-plan dégradé officiel foncé noir de l'Espace PME** :
   - `linear-gradient(135deg, #0c0e0e 0%, #161a19 64%, #263d3a 100%)` (`--growth-page-gradient`) pour tout l'Espace PME (`dashboard.html`, `inventaire_stock.html`, `carnet_dettes.html`, `mobile_frame.html`) avec cartes verre noir (`bg-black/30`) et accents `#a0d9d2` / `#ffffff`.
