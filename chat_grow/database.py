"""
Grow — Module de Résilience de Base de Données & Réplication Locale SQLite
Assure un fonctionnement 100% ininterrompu même en cas de latence, coupure réseau ou pause Supabase.
"""

import os
import re
import json
import sqlite3
import uuid
import time
import threading
import asyncio
import concurrent.futures
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from typing import Tuple
from dotenv import load_dotenv


def _fmt_fcfa(v) -> str:
    """Formate un montant FCFA avec des points comme séparateurs de milliers (ex: 650.000)."""
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return str(v)


PBKDF2_SALT = b"GROW_SYSCOHADA_PBKDF2_SALT_DAKAR_2026"
LEGACY_SALT_1 = "GROW_SYSCOHADA_SALT_2026"

def hasher_mot_de_passe(mot_de_passe: str) -> str:
    """Hache un mot de passe avec PBKDF2-HMAC-SHA256 (100 000 itérations) pour une sécurité cryptographique maximale."""
    return "pbkdf2$" + hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"), PBKDF2_SALT, 100000).hex()

def verifier_mot_de_passe_robuste(mot_de_passe: str, hash_stocke: str) -> bool:
    """Vérifie le mot de passe de façon robuste avec support de migration transparente et comparaison en temps constant (anti-timing attack)."""
    if not hash_stocke or not mot_de_passe:
        return False
    
    # 1. Format moderne PBKDF2
    if hash_stocke.startswith("pbkdf2$"):
        hash_calcule = hasher_mot_de_passe(mot_de_passe)
        return hmac.compare_digest(hash_calcule, hash_stocke)
    
    # 2. Rétro-compatibilité avec les anciens hachages SHA-256
    legacy_hash_1 = hashlib.sha256(f"{LEGACY_SALT_1}{mot_de_passe}".encode("utf-8")).hexdigest()
    if hmac.compare_digest(legacy_hash_1, hash_stocke):
        return True
    legacy_hash_2 = hashlib.sha256(f"{LEGACY_SALT_1}_{mot_de_passe}".encode("utf-8")).hexdigest()
    if hmac.compare_digest(legacy_hash_2, hash_stocke):
        return True
    
    return False

def valider_force_mot_de_passe(mot_de_passe: str) -> Tuple[bool, str]:
    """Valide le mot de passe (au moins 3 caractères)."""
    if not mot_de_passe or len(mot_de_passe.strip()) < 3:
        return False, "Le mot de passe doit comporter au moins 3 caractères."
    return True, ""

SUPABASE_TRANSACTION_COLUMNS = {
    "id", "entreprise_id", "date_operation", "libelle", "compte_syscohada",
    "type_flux", "est_professionnel", "montant_fcfa", "source_paiement",
    "statut_validation", "created_at"
}

SUPABASE_ENTREPRISE_BASE_COLUMNS = {
    "id", "nom_entreprise", "telephone_whatsapp", "secteur_activite",
    "capital_initial_fcfa", "date_inscription", "heure_rappel_quotidien",
    "ninea", "date_creation_officielle", "adresse_siege", "nombre_employes",
    "operateurs_paiement", "etape_onboarding", "donnees_onboarding"
}

SUPABASE_ENTREPRISE_EXTENDED_COLUMNS = {
    "registre_commerce", "forme_juridique", "statut_juridique",
    "capital_statut", "attestation_capital_url", "attestation_capital_sha256",
    "gerant_nom_cni", "gerant_cni_numero", "gerant_kyc_statut",
    "gerant_cni_url", "gerant_cni_sha256", "gerant_selfie_url",
    "gerant_selfie_sha256", "fraude_statut", "fraude_alertes"
}

SUPABASE_ENTREPRISE_COLUMNS = SUPABASE_ENTREPRISE_BASE_COLUMNS | SUPABASE_ENTREPRISE_EXTENDED_COLUMNS


def _hydrater_champs_identite_entreprise(ent: Dict[str, Any]) -> Dict[str, Any]:
    """Assure la cohérence des champs Pilier 1 / KYC / Anti-fraude depuis colonnes directes ou donnees_onboarding."""
    if not isinstance(ent, dict):
        return ent
    ob = ent.get("donnees_onboarding")
    if isinstance(ob, str):
        try:
            ob = json.loads(ob)
            ent["donnees_onboarding"] = ob
        except Exception:
            ob = {}
    if not isinstance(ob, dict):
        ob = {}
    mapping_pairs = [
        ("registre_commerce", ("registre_commerce", "rccm")),
        ("forme_juridique", ("forme_juridique",)),
        ("statut_juridique", ("statut_juridique",)),
        ("capital_statut", ("capital_statut",)),
        ("attestation_capital_url", ("attestation_capital_url",)),
        ("attestation_capital_sha256", ("attestation_capital_sha256", "attestation_capital_hash")),
        ("gerant_nom_cni", ("gerant_nom_cni",)),
        ("gerant_cni_numero", ("gerant_cni_numero",)),
        ("gerant_kyc_statut", ("gerant_kyc_statut",)),
        ("gerant_cni_url", ("gerant_cni_url",)),
        ("gerant_cni_sha256", ("gerant_cni_sha256",)),
        ("gerant_selfie_url", ("gerant_selfie_url",)),
        ("gerant_selfie_sha256", ("gerant_selfie_sha256",)),
        ("fraude_statut", ("fraude_statut",)),
    ]
    for col, ob_keys in mapping_pairs:
        if not ent.get(col):
            for ok in ob_keys:
                if ob.get(ok):
                    ent[col] = ob.get(ok)
                    break
    if not ent.get("rccm") and ent.get("registre_commerce"):
        ent["rccm"] = ent["registre_commerce"]
    fa = ent.get("fraude_alertes")
    if fa is None:
        fa = ob.get("fraude_alertes")
    if isinstance(fa, str):
        try:
            fa = json.loads(fa)
        except Exception:
            fa = [fa] if fa.strip() else []
    ent["fraude_alertes"] = fa if isinstance(fa, list) else []
    return ent


def sanitize_payload_for_supabase(table: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Nettoie le payload pour ne transmettre que les colonnes existantes dans le schéma Supabase."""
    if table == "transactions":
        clean = {k: v for k, v in payload.items() if k in SUPABASE_TRANSACTION_COLUMNS and v is not None}
        if "est_professionnel" in clean:
            clean["est_professionnel"] = bool(clean["est_professionnel"])
        if "montant_fcfa" in clean:
            try:
                clean["montant_fcfa"] = int(round(float(clean["montant_fcfa"])))
            except (ValueError, TypeError):
                clean["montant_fcfa"] = 0
        if "date_operation" in clean and clean["date_operation"]:
            d_str = str(clean["date_operation"]).strip()
            m_date = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", d_str)
            if m_date:
                day, month, year = m_date.groups()
                clean["date_operation"] = f"{year}-{int(month):02d}-{int(day):02d}"
        return clean
    elif table == "entreprises":
        clean = {k: v for k, v in payload.items() if k in SUPABASE_ENTREPRISE_COLUMNS and v is not None}
        if "fraude_alertes" in clean and isinstance(clean["fraude_alertes"], str):
            try:
                clean["fraude_alertes"] = json.loads(clean["fraude_alertes"])
            except Exception:
                clean["fraude_alertes"] = []
        return clean
    return payload
DB_DIR = os.path.dirname(os.path.abspath(__file__))
SQLITE_DB_PATH = os.path.join(DB_DIR, "grow_compta.db")
REGISTRY_JSON_PATH = os.path.join(DB_DIR, "comptables_registry.json")

def _normalize_cabinet_phone(tel: str) -> str:
    """Normalise un numéro de téléphone cabinet pour contrôle d'unicité."""
    digits = re.sub(r"\D", "", str(tel or ""))
    if len(digits) == 9 and digits.startswith(("70", "75", "76", "77", "78")):
        digits = "221" + digits
    return digits


def charger_registre_comptables() -> Dict[str, Dict[str, Any]]:
    """Charge le registre des cabinets depuis Supabase `comptables_growth` (source de vérité), sans repli sur un JSON périmé."""
    sp = get_supabase_client()
    if sp is not None:
        try:
            res = sp.table("comptables_growth").select("*").execute()
            rows = getattr(res, "data", None) or []
            out: Dict[str, Dict[str, Any]] = {}
            for r in rows:
                if not isinstance(r, dict):
                    continue
                em = str(r.get("email") or "").strip().lower()
                if not em:
                    continue
                item = dict(r)
                if not isinstance(item.get("pme_phones"), list):
                    item["pme_phones"] = []
                out[em] = item
            return out
        except Exception as e:
            print(f"[REGISTRE] Erreur lecture Supabase comptables_growth: {type(e).__name__}")
            return {}

    # Hors mode cloud configuré, lecture SQLite uniquement (jamais le JSON statique)
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, nom_complet, nom_cabinet, numero_ordre, email, telephone, mot_de_passe_hash, statut_validation, date_inscription, dernier_acces FROM comptables_growth")
        rows = cur.fetchall()
        conn.close()
        out_sq: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            em = str(d.get("email") or "").strip().lower()
            if em:
                d.setdefault("pme_phones", [])
                out_sq[em] = d
        return out_sq
    except Exception as e_sq:
        print(f"[REGISTRE] Erreur lecture SQLite comptables_growth: {type(e_sq).__name__}")
        return {}

def sauvegarder_comptable_au_registre(cabinet_data: Dict[str, Any]):
    """Scelle définitivement un cabinet dans le registre JSON persistant sur disque."""
    try:
        registre = charger_registre_comptables()
        clean_email = cabinet_data["email"].strip().lower()
        cabinet_data["scelle_a_jamais"] = True
        registre[clean_email] = cabinet_data
        with open(REGISTRY_JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(registre, f, ensure_ascii=False, indent=2)
        print(f"[REGISTRE] Cabinet « {cabinet_data.get('nom_cabinet')} » scellé à jamais dans {REGISTRY_JSON_PATH}")
    except Exception as e:
        print(f"[REGISTRE] Erreur sauvegarde registre: {e}")

def obtenir_dernier_cabinet_scelle() -> Dict[str, Any]:
    """Retourne les informations du dernier cabinet scellé ou le compte référent officiel."""
    reg = charger_registre_comptables()
    dernier = None
    # Prendre le dernier cabinet inscrit non-Diallo, sinon Diallo
    for k, v in reg.items():
        if k != "contact@cabinet-diallo.sn":
            dernier = v
    if not dernier:
        dernier = reg.get("contact@cabinet-diallo.sn", {
            "id": "cbt_diallo_ref",
            "nom_complet": "Mamadou Diallo",
            "nom_cabinet": "Cabinet Diallo & Associés",
            "numero_ordre": "SEC-2024-0418",
            "email": "contact@cabinet-diallo.sn",
            "telephone": "+221 78 877 38 27",
            "statut_validation": "valide"
        })
    return {
        "status": "success",
        "comptable": {
            "id": dernier.get("id"),
            "nom_complet": dernier.get("nom_complet"),
            "nom_cabinet": dernier.get("nom_cabinet"),
            "numero_ordre": dernier.get("numero_ordre"),
            "email": dernier.get("email"),
            "telephone": dernier.get("telephone"),
            "statut": dernier.get("statut_validation", "valide"),
            "scelle": True
        }
    }

# Supabase Client Singleton
_SUPABASE_CLIENT = None
_SUPABASE_INIT_ATTEMPTED = False
_DB_THREAD_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="grow_db_pool")
_WAL_INITIALIZED = False
_SYNC_WAKE_EVENT = threading.Event()
_SYNC_WORKER_LOCK = threading.Lock()
_SYNC_WORKER_STARTED = False
_BG_REFRESH_TIMESTAMPS: Dict[str, float] = {}
_RAM_CACHE_LOCK = threading.Lock()
_ENT_PHONE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_TX_RAM_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_RAM_CACHE_TTL_SEC = 15.0


def _invalidate_ent_cache(phone: Optional[str] = None):
    with _RAM_CACHE_LOCK:
        if not phone:
            _ENT_PHONE_CACHE.clear()
            return
        clean_p = str(phone).replace("+", "").replace(" ", "").strip()
        _ENT_PHONE_CACHE.pop(clean_p, None)


def _invalidate_tx_cache(entreprise_id: Optional[str] = None):
    with _RAM_CACHE_LOCK:
        if not entreprise_id:
            _TX_RAM_CACHE.clear()
        else:
            _TX_RAM_CACHE.pop(str(entreprise_id), None)


_SYNC_STOP_EVENT = threading.Event()
_SYNC_QUEUE_LOCK = threading.Lock()


def _wake_sync_worker():
    """Réveille le thread de synchronisation Supabase en arrière-plan (un seul worker par processus)."""
    global _SYNC_WORKER_STARTED
    _SYNC_STOP_EVENT.clear()
    if not _SYNC_WORKER_STARTED:
        with _SYNC_WORKER_LOCK:
            if not _SYNC_WORKER_STARTED:
                _SYNC_WORKER_STARTED = True
                t = threading.Thread(target=_supabase_sync_worker, name="grow_supabase_sync", daemon=True)
                t.start()
    _SYNC_WAKE_EVENT.set()


def stop_sync_worker(wait_seconds: float = 0.0):
    """Signale l'arrêt propre du worker de synchronisation lors du shutdown FastAPI."""
    global _SYNC_WORKER_STARTED
    _SYNC_STOP_EVENT.set()
    _SYNC_WAKE_EVENT.set()
    if wait_seconds > 0:
        time.sleep(min(wait_seconds, 1.0))


def _supabase_sync_worker():
    """Worker daemon qui vide sync_queue et wave_abo_reconciliation_queue vers Supabase sans bloquer l'agent."""
    global _SYNC_WORKER_STARTED
    try:
        while not _SYNC_STOP_EVENT.is_set():
            try:
                _SYNC_WAKE_EVENT.wait(timeout=15.0)
                _SYNC_WAKE_EVENT.clear()
                if _SYNC_STOP_EVENT.is_set():
                    break
                sp = get_supabase_client()
                if sp:
                    flush_sync_queue()
                    rec_out = reconcilier_wave_abo_queue(sp, respect_backoff=True)
                    if isinstance(rec_out, dict) and rec_out.get("claim_error"):
                        _SYNC_STOP_EVENT.wait(timeout=5.0)
            except Exception as e:
                print(f"[SYNC WORKER ERROR] {e}")
                if not _SYNC_STOP_EVENT.is_set():
                    time.sleep(2.0)
    finally:
        with _SYNC_WORKER_LOCK:
            _SYNC_WORKER_STARTED = False


def get_sqlite_conn():
    """Crée une connexion SQLite optimisée (WAL + synchronous=NORMAL) pour lectures/écritures rapides sans blocage."""
    global _WAL_INITIALIZED
    conn = sqlite3.connect(SQLITE_DB_PATH, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        if not _WAL_INITIALIZED:
            conn.execute("PRAGMA journal_mode=WAL;")
            _WAL_INITIALIZED = True
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    except Exception:
        pass
    return conn


def init_local_sqlite():
    """Initialise les tables locales SQLite si elles n'existent pas."""
    conn = get_sqlite_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS entreprises (
        id TEXT PRIMARY KEY,
        nom_entreprise TEXT,
        telephone_whatsapp TEXT,
        secteur_activite TEXT,
        capital_initial_fcfa REAL DEFAULT 0,
        date_inscription TEXT,
        heure_rappel_quotidien TEXT,
        ninea TEXT,
        date_creation_officielle TEXT,
        adresse_siege TEXT,
        nombre_employes INTEGER DEFAULT 0,
        operateurs_paiement TEXT,
        etape_onboarding TEXT,
        donnees_onboarding TEXT,
        updated_at TEXT,
        cabinet_id TEXT,
        cabinet_nom TEXT,
        registre_commerce TEXT,
        forme_juridique TEXT,
        statut_juridique TEXT,
        capital_statut TEXT,
        attestation_capital_url TEXT,
        attestation_capital_sha256 TEXT,
        gerant_nom_cni TEXT,
        gerant_cni_numero TEXT,
        gerant_kyc_statut TEXT,
        gerant_cni_url TEXT,
        gerant_cni_sha256 TEXT,
        gerant_selfie_url TEXT,
        gerant_selfie_sha256 TEXT,
        fraude_statut TEXT,
        fraude_alertes TEXT
    )
    """)

    # Migration dynamique des colonnes multi-cabinets, identité fiscale, capital et KYC gérant
    cur.execute("PRAGMA table_info(entreprises)")
    cols_ent = [c["name"] for c in cur.fetchall()]
    for _col_name, _col_type in [
        ("cabinet_id", "TEXT"),
        ("cabinet_nom", "TEXT"),
        ("registre_commerce", "TEXT"),
        ("forme_juridique", "TEXT"),
        ("statut_juridique", "TEXT"),
        ("capital_statut", "TEXT"),
        ("attestation_capital_url", "TEXT"),
        ("attestation_capital_sha256", "TEXT"),
        ("gerant_nom_cni", "TEXT"),
        ("gerant_cni_numero", "TEXT"),
        ("gerant_kyc_statut", "TEXT"),
        ("gerant_cni_url", "TEXT"),
        ("gerant_cni_sha256", "TEXT"),
        ("gerant_selfie_url", "TEXT"),
        ("gerant_selfie_sha256", "TEXT"),
        ("fraude_statut", "TEXT"),
        ("fraude_alertes", "TEXT"),
    ]:
        if _col_name not in cols_ent:
            try:
                cur.execute(f"ALTER TABLE entreprises ADD COLUMN {_col_name} {_col_type}")
            except Exception:
                pass

    cur.execute("""
    CREATE TABLE IF NOT EXISTS preuves_documents (
        id TEXT PRIMARY KEY,
        entreprise_id TEXT,
        telephone_whatsapp TEXT,
        type_piece TEXT,
        url_fichier TEXT,
        hash_sha256 TEXT,
        statut_verification TEXT DEFAULT 'VALIDE',
        metadata_ocr TEXT,
        created_at TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pdocs_sha ON preuves_documents(hash_sha256)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pdocs_ent ON preuves_documents(entreprise_id)")
    cols_pdocs = {r[1] for r in cur.execute("PRAGMA table_info(preuves_documents)").fetchall()}
    for _col_name, _col_def in (
        ("piece_id", "TEXT DEFAULT ''"),
        ("storage_bucket", "TEXT DEFAULT ''"),
        ("storage_path", "TEXT DEFAULT ''"),
        ("mime_type", "TEXT DEFAULT ''"),
        ("file_size", "INTEGER DEFAULT 0"),
        ("file_sha256", "TEXT DEFAULT ''"),
        ("storage_status", "TEXT DEFAULT 'LEGACY_PUBLIC'"),
        ("legacy_url_backup", "TEXT DEFAULT ''"),
    ):
        if _col_name not in cols_pdocs:
            try:
                cur.execute(f"ALTER TABLE preuves_documents ADD COLUMN {_col_name} {_col_def}")
            except Exception:
                pass
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_pdocs_piece_id ON preuves_documents(piece_id) WHERE piece_id <> ''")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pdocs_storage_loc ON preuves_documents(storage_bucket, storage_path) WHERE storage_path <> ''")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pdocs_ent_status ON preuves_documents(entreprise_id, storage_status)")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS transactions (
        id TEXT PRIMARY KEY,
        entreprise_id TEXT,
        date_operation TEXT,
        libelle TEXT,
        compte_syscohada TEXT,
        type_flux TEXT,
        est_professionnel INTEGER DEFAULT 1,
        montant_fcfa REAL DEFAULT 0,
        source_paiement TEXT,
        statut_validation TEXT DEFAULT 'VALIDE_PME',
        reference_externe TEXT,
        created_at TEXT,
        updated_at TEXT,
        sync_status TEXT DEFAULT 'SYNCED'
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tx_created_desc ON transactions(created_at DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tx_ent_created ON transactions(entreprise_id, created_at DESC)")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS sync_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        action TEXT,
        table_name TEXT,
        record_id TEXT,
        payload TEXT,
        created_at TEXT,
        attempts INTEGER DEFAULT 0,
        last_error TEXT,
        claimed_by TEXT,
        lease_expires_at REAL DEFAULT 0,
        status TEXT DEFAULT 'PENDING'
    )
    """)
    for col_def in (
        "ALTER TABLE sync_queue ADD COLUMN claimed_by TEXT",
        "ALTER TABLE sync_queue ADD COLUMN lease_expires_at REAL DEFAULT 0",
        "ALTER TABLE sync_queue ADD COLUMN status TEXT DEFAULT 'PENDING'",
    ):
        try:
            cur.execute(col_def)
        except Exception:
            pass
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sync_queue_claim ON sync_queue(status, lease_expires_at, id)")

    # Table de mémoire longue durée des conversations (Support 50+ messages et persistance intégrale)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS conversation_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT,
        role TEXT,
        message_text TEXT,
        created_at TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_conv_phone ON conversation_messages(phone, id DESC)")

    # Table des appréciations (👍 LIKE) et dépréciations (👎 DISLIKE) des réponses de Growth
    cur.execute("""
    CREATE TABLE IF NOT EXISTS ai_feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT,
        rating TEXT,
        message_id TEXT,
        created_at TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_fb_phone ON ai_feedback(phone, id DESC)")

    # Table du backlog d'apprentissage continu & auto-critique de l'IA
    cur.execute("""
    CREATE TABLE IF NOT EXISTS ai_learning_backlog (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT,
        question_utilisateur TEXT,
        reponse_growth TEXT,
        score_confiance REAL,
        motif TEXT,
        statut TEXT DEFAULT 'A_AMELIORER',
        reponse_amelioree TEXT,
        created_at TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_learn_statut ON ai_learning_backlog(statut, id DESC)")

    # Table des abonnements et encaissements de la plateforme Growth (Caisse Créateur)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS abonnements_growth (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telephone TEXT NOT NULL,
        nom_entreprise TEXT,
        plan TEXT NOT NULL DEFAULT 'Starter',
        montant_fcfa REAL NOT NULL DEFAULT 10000.0,
        operateur TEXT NOT NULL DEFAULT 'WAVE',
        date_paiement TEXT NOT NULL,
        statut TEXT NOT NULL DEFAULT 'PAYE',
        reference TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_abo_phone ON abonnements_growth(telephone, id DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_abo_reference ON abonnements_growth(reference)")

    # Historique durable illimité des références Wave Abonnement activées (sans troncature à 50)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS wave_abo_applied_refs (
        tx_ref TEXT PRIMARY KEY,
        phone TEXT NOT NULL,
        montant REAL NOT NULL DEFAULT 0.0,
        applied_at TEXT NOT NULL
    )
    """)

    # File durable locale de réconciliation Wave -> Supabase
    cur.execute("""
    CREATE TABLE IF NOT EXISTS wave_abo_reconciliation_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tx_ref TEXT NOT NULL UNIQUE,
        phone TEXT NOT NULL,
        montant_fcfa REAL NOT NULL,
        plan_label TEXT NOT NULL DEFAULT 'Starter',
        payload_json TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'PENDING',
        attempts INTEGER NOT NULL DEFAULT 0,
        last_error TEXT,
        next_retry_at TEXT,
        remote_close_pending INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)
    for _ddl_recon in (
        "ALTER TABLE wave_abo_reconciliation_queue ADD COLUMN next_retry_at TEXT",
        "ALTER TABLE wave_abo_reconciliation_queue ADD COLUMN remote_close_pending INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            cur.execute(_ddl_recon)
        except sqlite3.OperationalError:
            pass

    # Quota mensuel vocal Live par utilisateur (1500 vocaux/mois par défaut, 1 vocal = 60s cumulées)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS voice_monthly_quotas (
        telephone TEXT NOT NULL,
        mois TEXT NOT NULL,
        quota_total INTEGER NOT NULL DEFAULT 1500,
        used_count INTEGER NOT NULL DEFAULT 0,
        buffer_seconds REAL NOT NULL DEFAULT 0.0,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (telephone, mois)
    )
    """)
    try:
        cur.execute("ALTER TABLE voice_monthly_quotas ADD COLUMN buffer_seconds REAL NOT NULL DEFAULT 0.0")
    except Exception:
        pass

    # Table des sorties et dépenses de la plateforme Growth (Pourquoi c'est sorti / Caisse Créateur)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS depenses_createur_growth (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        motif TEXT NOT NULL,
        categorie TEXT NOT NULL DEFAULT 'AUTRE',
        montant_fcfa REAL NOT NULL DEFAULT 0.0,
        source_paiement TEXT NOT NULL DEFAULT 'WAVE',
        beneficiaire TEXT,
        date_depense TEXT NOT NULL,
        justificatif_note TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_depense_date ON depenses_createur_growth(date_depense DESC)")

    # Table des Experts-Comptables et Cabinets Partenaires
    cur.execute("""
    CREATE TABLE IF NOT EXISTS comptables_growth (
        id TEXT PRIMARY KEY,
        nom_complet TEXT NOT NULL,
        nom_cabinet TEXT NOT NULL,
        numero_ordre TEXT,
        email TEXT UNIQUE NOT NULL,
        telephone TEXT,
        mot_de_passe_hash TEXT NOT NULL,
        statut_validation TEXT DEFAULT 'valide',
        date_inscription TEXT NOT NULL,
        dernier_acces TEXT
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_comptable_email ON comptables_growth(email)")

    # Compte Référent Officiel Cabinet Diallo & Associés (Garantit l'accès de base hautement sécurisé)
    try:
        pwd_diallo = hasher_mot_de_passe("Grow@Dakar2026!")
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
        INSERT OR IGNORE INTO comptables_growth (id, nom_complet, nom_cabinet, numero_ordre, email, telephone, mot_de_passe_hash, statut_validation, date_inscription, dernier_acces)
        VALUES ('cbt_diallo_ref', 'Mamadou Diallo', 'Cabinet Diallo & Associés', 'SEC-2024-0418', 'contact@cabinet-diallo.sn', '+221 78 877 38 27', ?, 'valide', ?, ?)
        """, (pwd_diallo, now_ts, now_ts))
        cur.execute("UPDATE comptables_growth SET mot_de_passe_hash = ? WHERE email = 'contact@cabinet-diallo.sn'", (pwd_diallo,))
        conn.commit()
    except Exception as e_seed:
        print(f"[DB SEED] Erreur insertion compte référent : {e_seed}")

    # Synchronisation et restauration automatique de tous les cabinets scellés (Inaltérable)
    try:
        registre = charger_registre_comptables()
        for c_email, c_data in registre.items():
            cur.execute("""
            INSERT OR REPLACE INTO comptables_growth (id, nom_complet, nom_cabinet, numero_ordre, email, telephone, mot_de_passe_hash, statut_validation, date_inscription, dernier_acces)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                c_data.get("id", f"cbt_{uuid.uuid4().hex[:12]}"),
                c_data.get("nom_complet", "Expert"),
                c_data.get("nom_cabinet", "Cabinet Partenaire"),
                c_data.get("numero_ordre", "Agrément Ordre"),
                c_email,
                c_data.get("telephone", ""),
                c_data.get("mot_de_passe_hash", ""),
                c_data.get("statut_validation", "valide"),
                c_data.get("date_inscription", now_ts),
                c_data.get("dernier_acces", now_ts)
            ))
        conn.commit()
    except Exception as e_reg:
        print(f"[DB INIT] Erreur synchronisation registre comptables : {e_reg}")

    conn.commit()
    conn.close()
    _invalidate_tx_cache()
    print("[DB INIT] Base de données locale SQLite initialisée avec succès.")


STAGING_SUPABASE_REF = "yadwnvxkccgjtkicdfcn"
_KNOWN_NON_STAGING_ENVS = {"", "production", "prod", "local", "dev", "development", "test"}


def _canonical_env_group(val: str) -> str:
    """Regroupe les alias équivalents pour détecter les contradictions entre GROWTH_ENV et ENVIRONMENT."""
    v = val.strip().lower()
    if v in ("production", "prod"):
        return "production"
    if v in ("dev", "development"):
        return "development"
    return v


def resolve_runtime_environment() -> str:
    """Valide et normalise GROWTH_ENV et ENVIRONMENT de façon centralisée (fail-closed sur contradiction/inconnu)."""
    g_raw = (os.getenv("GROWTH_ENV") or "").strip().lower()
    e_raw = (os.getenv("ENVIRONMENT") or "").strip().lower()
    allowed = _KNOWN_NON_STAGING_ENVS | {"staging"}
    if g_raw not in allowed:
        raise RuntimeError(f"Environnement GROWTH_ENV inconnu ou ambigu : {g_raw!r}.")
    if e_raw not in allowed:
        raise RuntimeError(f"Environnement ENVIRONMENT inconnu ou ambigu : {e_raw!r}.")
    if g_raw and e_raw and _canonical_env_group(g_raw) != _canonical_env_group(e_raw):
        raise RuntimeError(
            f"Configuration d'environnement contradictoire : GROWTH_ENV={g_raw!r}, ENVIRONMENT={e_raw!r}."
        )
    return g_raw or e_raw


def _validate_supabase_url_and_key(url: str, key: str, env_label: str) -> None:
    """Valide sans transformation silencieuse que l'URL HTTPS et la clé Supabase sont saines (sans exposer les valeurs)."""
    if not url or not key:
        raise RuntimeError(f"Configuration {env_label} invalide : URL et clé Supabase requises.")
    if any(c.isspace() or c in "\"'" or ord(c) < 32 or ord(c) > 126 for c in url):
        raise RuntimeError(f"Configuration {env_label} invalide : URL Supabase malformée.")
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise RuntimeError(f"Configuration {env_label} invalide : URL HTTPS requise.")
    if any(c.isspace() or c in "\"'" or ord(c) < 32 or ord(c) > 126 for c in key):
        raise RuntimeError(f"Configuration {env_label} invalide : clé Supabase malformée.")


def resolve_supabase_credentials() -> tuple[Optional[str], Optional[str]]:
    """Résout (url, key) de façon sécurisée selon GROWTH_ENV/ENVIRONMENT sans jamais exposer les clés."""
    raw_env = resolve_runtime_environment()
    if raw_env == "staging":
        st_url = os.getenv("SUPABASE_STAGING_URL") or ""
        st_key = os.getenv("SUPABASE_STAGING_KEY") or ""
        _validate_supabase_url_and_key(st_url, st_key, "STAGING")
        st_url_low = st_url.lower()
        if "axfrvtkvzdtrucnvkqsf" in st_url_low or f"{STAGING_SUPABASE_REF}.supabase.co" not in st_url_low:
            raise RuntimeError(
                f"Configuration STAGING refusée : SUPABASE_STAGING_URL doit cibler exclusivement {STAGING_SUPABASE_REF}."
            )
        return st_url, st_key

    load_dotenv(os.path.join(DB_DIR, ".env"), override=False)
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    if url or key:
        _validate_supabase_url_and_key(url or "", key or "", raw_env or "PRODUCTION")
    return url, key


def classify_supabase_exception(exc: Exception) -> tuple[str, str, Optional[int]]:
    """Classifie une exception Supabase/HTTP sans exposer de secret, JWT ou donnée PME."""
    import ssl
    exc_type = type(exc).__name__
    chain = []
    cur = exc
    for _ in range(6):
        if cur is None:
            break
        chain.append(cur)
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)

    http_status: Optional[int] = None
    for item in chain:
        resp = getattr(item, "response", None)
        if resp is not None and getattr(resp, "status_code", None) is not None:
            try:
                sc = int(resp.status_code)
                if 100 <= sc <= 599:
                    http_status = sc
                    break
            except Exception:
                pass
        for attr in ("status_code", "code"):
            val = getattr(item, attr, None)
            if val is not None:
                try:
                    sc = int(val)
                    if 100 <= sc <= 599:
                        http_status = sc
                        break
                except Exception:
                    pass
        if http_status is not None:
            break

    if http_status is not None:
        return "http_response", exc_type, http_status

    for item in chain:
        if isinstance(item, (ssl.SSLError,)):
            return "tls", exc_type, None
        tname = type(item).__name__.lower()
        if "sslerror" in tname or "certificateerror" in tname:
            return "tls", exc_type, None

    for item in chain:
        tname = type(item).__name__.lower()
        if isinstance(item, TimeoutError) or "timeout" in tname:
            return "timeout", exc_type, None

    for item in chain:
        tname = type(item).__name__.lower()
        if isinstance(item, (UnicodeEncodeError, ValueError)) or tname in ("localprotocolerror", "invalidurl"):
            return "client_or_header", exc_type, None

    for item in chain:
        tname = type(item).__name__.lower()
        if tname in ("connecterror", "gaierror", "networkerror") or "connect" in tname:
            return "dns_or_connect", exc_type, None

    return "unknown", exc_type, None


def log_supabase_error(op_name: str, service: str, exc: Exception) -> tuple[str, str, Optional[int]]:
    """Journalise une erreur Supabase avec stade et type uniquement (aucun secret ni PII)."""
    import logging
    stage, exc_type, http_status = classify_supabase_exception(exc)
    status_str = str(http_status) if http_status is not None else "none"
    msg = f"[SUPABASE ERR] op={op_name} service={service} stage={stage} exc={exc_type} status={status_str}"
    logging.getLogger("growth.supabase").warning(msg)
    print(msg)
    return stage, exc_type, http_status


def is_external_outbound_blocked() -> bool:
    """Bloque les communications/paiements externes en Staging ou sur environnement inconnu/contradictoire (fail-closed)."""
    if (os.getenv("GROWTH_BLOCK_EXTERNAL_OUTBOUND") or "").strip() == "1":
        return True
    try:
        raw_env = resolve_runtime_environment()
    except RuntimeError:
        return True
    return raw_env == "staging"


def get_allowed_supabase_host() -> str:
    """Retourne le hostname Supabase autorisé pour l'environnement courant, ou '' (échec fermé)."""
    try:
        raw_env = resolve_runtime_environment()
        url, _ = resolve_supabase_credentials()
    except Exception:
        return ""
    if not url:
        return ""
    from urllib.parse import urlparse
    host = (urlparse(str(url).strip()).hostname or "").strip().lower()
    if raw_env == "staging":
        expected_staging_host = f"{STAGING_SUPABASE_REF}.supabase.co"
        if host != expected_staging_host:
            return ""
    return host


def get_supabase_client():
    """Récupère ou initialise l'instance unique du client Supabase."""
    global _SUPABASE_CLIENT, _SUPABASE_INIT_ATTEMPTED
    if _SUPABASE_CLIENT is not None:
        return _SUPABASE_CLIENT

    url, key = resolve_supabase_credentials()
    if not url or not key:
        return None

    try:
        from supabase import create_client
        _SUPABASE_CLIENT = create_client(url, key)
        _SUPABASE_INIT_ATTEMPTED = True
        return _SUPABASE_CLIENT
    except Exception as e:
        print(f"[SUPABASE INIT ERROR] : {type(e).__name__}")
        return None


def run_with_timeout(func, timeout_seconds=2.0, fallback=None):
    """Exécute une fonction dans le thread pool partagé avec un timeout strict pour éviter tout gel du serveur."""
    global _DB_THREAD_POOL
    future = _DB_THREAD_POOL.submit(func)
    try:
        return future.result(timeout=timeout_seconds)
    except concurrent.futures.TimeoutError:
        print(f"[TIMEOUT {timeout_seconds}s] Supabase trop lent -> Bascule instantanée sur SQLite local")
        return fallback
    except Exception as e:
        print(f"[SUPABASE ERROR] {e} -> Bascule instantanée sur SQLite local")
        return fallback


# =========================================================================
# SYNCHRONISATION & RÉPLICATION
# =========================================================================

def mirror_entreprises_to_sqlite(rows: List[Dict[str, Any]]):
    """Met à jour le cache local SQLite des entreprises (avec persistance garantie de cabinet_id & cabinet_nom)."""
    if not rows:
        return
    conn = get_sqlite_conn()
    cur = conn.cursor()
    # Protéger les entreprises ayant une modification en attente dans sync_queue
    try:
        cur.execute("SELECT record_id FROM sync_queue WHERE table_name = 'entreprises'")
        pending_ent_ids = {str(row["record_id"]) for row in cur.fetchall()}
    except Exception:
        pending_ent_ids = set()
    now_str = datetime.utcnow().isoformat()
    for r in rows:
        ent_id = r.get("id")
        if not ent_id or str(ent_id) in pending_ent_ids:
            continue
        raw_ob = r.get("donnees_onboarding")
        ob_dict = {}
        if isinstance(raw_ob, dict):
            ob_dict = raw_ob
        elif isinstance(raw_ob, str) and raw_ob.strip().startswith("{"):
            try:
                ob_dict = json.loads(raw_ob)
            except Exception:
                ob_dict = {}

        # Extraction fiable de cabinet_id / cabinet_nom (direct ou depuis donnees_onboarding)
        has_explicit_cab_id = "cabinet_id" in r
        has_explicit_cab_nom = "cabinet_nom" in r
        cab_id_val = r.get("cabinet_id") if has_explicit_cab_id else ob_dict.get("cabinet_id")
        cab_nom_val = r.get("cabinet_nom") if has_explicit_cab_nom else ob_dict.get("cabinet_nom")
        if ob_dict.get("gestion_autonome") is True and not ob_dict.get("rattache_cabinet"):
            cab_id_val = None
            cab_nom_val = None

        # Hydrater les champs étendus depuis donnees_onboarding si absents au top-level
        r_hyd = _hydrater_champs_identite_entreprise(dict(r))
        ob_dict = r_hyd.get("donnees_onboarding") if isinstance(r_hyd.get("donnees_onboarding"), dict) else ob_dict
        for _ek in SUPABASE_ENTREPRISE_EXTENDED_COLUMNS:
            if r_hyd.get(_ek) not in (None, "", []):
                ob_dict[_ek] = r_hyd.get(_ek)

        ob_json = json.dumps(ob_dict, ensure_ascii=False) if ob_dict else (raw_ob if isinstance(raw_ob, str) else "")
        op_json = json.dumps(r.get("operateurs_paiement") or {}, ensure_ascii=False) if isinstance(r.get("operateurs_paiement"), (dict, list)) else str(r.get("operateurs_paiement") or "")
        fa_val = r_hyd.get("fraude_alertes")
        fa_json = json.dumps(fa_val, ensure_ascii=False) if isinstance(fa_val, list) else (str(fa_val) if fa_val else "[]")

        cur.execute("""
        INSERT INTO entreprises (
            id, nom_entreprise, telephone_whatsapp, secteur_activite, capital_initial_fcfa,
            date_inscription, heure_rappel_quotidien, ninea, date_creation_officielle,
            adresse_siege, nombre_employes, operateurs_paiement, etape_onboarding,
            donnees_onboarding, cabinet_id, cabinet_nom, updated_at,
            registre_commerce, forme_juridique, statut_juridique, capital_statut,
            attestation_capital_url, attestation_capital_sha256,
            gerant_nom_cni, gerant_cni_numero, gerant_kyc_statut,
            gerant_cni_url, gerant_cni_sha256, gerant_selfie_url, gerant_selfie_sha256,
            fraude_statut, fraude_alertes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            nom_entreprise=COALESCE(NULLIF(excluded.nom_entreprise, ''), entreprises.nom_entreprise),
            telephone_whatsapp=COALESCE(NULLIF(excluded.telephone_whatsapp, ''), entreprises.telephone_whatsapp),
            secteur_activite=COALESCE(NULLIF(excluded.secteur_activite, ''), entreprises.secteur_activite),
            capital_initial_fcfa=CASE
                WHEN excluded.capital_statut IN ('EN_ATTENTE_ATTESTATION', 'REJETE') THEN 0
                WHEN excluded.capital_initial_fcfa > 0 THEN excluded.capital_initial_fcfa
                ELSE entreprises.capital_initial_fcfa
            END,
            heure_rappel_quotidien=COALESCE(NULLIF(excluded.heure_rappel_quotidien, ''), entreprises.heure_rappel_quotidien),
            ninea=COALESCE(NULLIF(excluded.ninea, ''), entreprises.ninea),
            date_creation_officielle=COALESCE(NULLIF(excluded.date_creation_officielle, ''), entreprises.date_creation_officielle),
            adresse_siege=COALESCE(NULLIF(excluded.adresse_siege, ''), entreprises.adresse_siege),
            nombre_employes=CASE WHEN excluded.nombre_employes > 0 THEN excluded.nombre_employes ELSE entreprises.nombre_employes END,
            operateurs_paiement=CASE WHEN excluded.operateurs_paiement != '' AND excluded.operateurs_paiement != '{}' THEN excluded.operateurs_paiement ELSE entreprises.operateurs_paiement END,
            etape_onboarding=COALESCE(NULLIF(excluded.etape_onboarding, ''), entreprises.etape_onboarding),
            donnees_onboarding=CASE WHEN excluded.donnees_onboarding != '' AND excluded.donnees_onboarding != '{}' THEN excluded.donnees_onboarding ELSE entreprises.donnees_onboarding END,
            cabinet_id=CASE WHEN ? = 1 THEN excluded.cabinet_id ELSE COALESCE(NULLIF(excluded.cabinet_id, ''), entreprises.cabinet_id) END,
            cabinet_nom=CASE WHEN ? = 1 THEN excluded.cabinet_nom ELSE COALESCE(NULLIF(excluded.cabinet_nom, ''), entreprises.cabinet_nom) END,
            updated_at=excluded.updated_at,
            registre_commerce=COALESCE(NULLIF(excluded.registre_commerce, ''), entreprises.registre_commerce),
            forme_juridique=COALESCE(NULLIF(excluded.forme_juridique, ''), entreprises.forme_juridique),
            statut_juridique=COALESCE(NULLIF(excluded.statut_juridique, ''), entreprises.statut_juridique),
            capital_statut=COALESCE(NULLIF(excluded.capital_statut, ''), entreprises.capital_statut),
            attestation_capital_url=COALESCE(NULLIF(excluded.attestation_capital_url, ''), entreprises.attestation_capital_url),
            attestation_capital_sha256=COALESCE(NULLIF(excluded.attestation_capital_sha256, ''), entreprises.attestation_capital_sha256),
            gerant_nom_cni=COALESCE(NULLIF(excluded.gerant_nom_cni, ''), entreprises.gerant_nom_cni),
            gerant_cni_numero=COALESCE(NULLIF(excluded.gerant_cni_numero, ''), entreprises.gerant_cni_numero),
            gerant_kyc_statut=COALESCE(NULLIF(excluded.gerant_kyc_statut, ''), entreprises.gerant_kyc_statut),
            gerant_cni_url=COALESCE(NULLIF(excluded.gerant_cni_url, ''), entreprises.gerant_cni_url),
            gerant_cni_sha256=COALESCE(NULLIF(excluded.gerant_cni_sha256, ''), entreprises.gerant_cni_sha256),
            gerant_selfie_url=COALESCE(NULLIF(excluded.gerant_selfie_url, ''), entreprises.gerant_selfie_url),
            gerant_selfie_sha256=COALESCE(NULLIF(excluded.gerant_selfie_sha256, ''), entreprises.gerant_selfie_sha256),
            fraude_statut=COALESCE(NULLIF(excluded.fraude_statut, ''), entreprises.fraude_statut),
            fraude_alertes=CASE WHEN excluded.fraude_alertes != '' AND excluded.fraude_alertes != '[]' THEN excluded.fraude_alertes ELSE COALESCE(entreprises.fraude_alertes, excluded.fraude_alertes) END
        """, (
            str(ent_id),
            r.get("nom_entreprise"),
            r.get("telephone_whatsapp"),
            r.get("secteur_activite"),
            float(r.get("capital_initial_fcfa") or 0),
            r.get("date_inscription"),
            r.get("heure_rappel_quotidien"),
            r.get("ninea"),
            r.get("date_creation_officielle"),
            r.get("adresse_siege"),
            int(r.get("nombre_employes") or 0),
            op_json,
            r.get("etape_onboarding"),
            ob_json,
            cab_id_val,
            cab_nom_val,
            now_str,
            r_hyd.get("registre_commerce"),
            r_hyd.get("forme_juridique"),
            r_hyd.get("statut_juridique"),
            r_hyd.get("capital_statut"),
            r_hyd.get("attestation_capital_url"),
            r_hyd.get("attestation_capital_sha256"),
            r_hyd.get("gerant_nom_cni"),
            r_hyd.get("gerant_cni_numero"),
            r_hyd.get("gerant_kyc_statut"),
            r_hyd.get("gerant_cni_url"),
            r_hyd.get("gerant_cni_sha256"),
            r_hyd.get("gerant_selfie_url"),
            r_hyd.get("gerant_selfie_sha256"),
            r_hyd.get("fraude_statut"),
            fa_json,
            1 if has_explicit_cab_id else 0,
            1 if has_explicit_cab_nom else 0
        ))
    conn.commit()

    conn.commit()
    conn.close()
    _invalidate_tx_cache()


def mirror_transactions_to_sqlite(rows: List[Dict[str, Any]]):
    """Met à jour le cache local SQLite des transactions."""
    if not rows:
        return
    conn = get_sqlite_conn()
    cur = conn.cursor()
    # Protéger les transactions supprimées localement en attente de sync
    try:
        cur.execute("SELECT record_id FROM sync_queue WHERE table_name = 'transactions' AND action = 'DELETE'")
        pending_del_ids = {str(row["record_id"]) for row in cur.fetchall()}
    except Exception:
        pending_del_ids = set()
    now_str = datetime.utcnow().isoformat()
    for t in rows:
        tx_id = t.get("id")
        if not tx_id or str(tx_id) in pending_del_ids:
            continue
        cur.execute("""
        INSERT INTO transactions (
            id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux,
            est_professionnel, montant_fcfa, source_paiement, statut_validation,
            reference_externe, created_at, updated_at, sync_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SYNCED')
        ON CONFLICT(id) DO UPDATE SET
            entreprise_id=excluded.entreprise_id,
            date_operation=excluded.date_operation,
            libelle=excluded.libelle,
            compte_syscohada=excluded.compte_syscohada,
            type_flux=excluded.type_flux,
            est_professionnel=excluded.est_professionnel,
            montant_fcfa=excluded.montant_fcfa,
            source_paiement=excluded.source_paiement,
            statut_validation=excluded.statut_validation,
            reference_externe=excluded.reference_externe,
            updated_at=excluded.updated_at,
            sync_status='SYNCED'
        WHERE transactions.sync_status != 'PENDING_SYNC'
        """, (
            str(tx_id),
            str(t.get("entreprise_id") or ""),
            str(t.get("date_operation") or ""),
            t.get("libelle"),
            t.get("compte_syscohada"),
            t.get("type_flux"),
            1 if t.get("est_professionnel") else 0,
            float(t.get("montant_fcfa") or 0),
            t.get("source_paiement"),
            t.get("statut_validation") or "VALIDE_PME",
            t.get("reference_externe"),
            t.get("created_at") or now_str,
            now_str
        ))
    conn.commit()

    conn.commit()
    conn.close()
    _invalidate_tx_cache()


# =========================================================================
# LECTURES RÉSILIpackage (TIMEOUT + FALLBACK SQLITE)
# =========================================================================

def _trigger_bg_refresh(cache_key: str, fn, min_interval_sec: float = 30.0):
    """Lance un rafraîchissement Supabase en tâche de fond sans bloquer l'appelant."""
    now = time.monotonic()
    last = _BG_REFRESH_TIMESTAMPS.get(cache_key, 0.0)
    if (now - last) < min_interval_sec:
        return
    _BG_REFRESH_TIMESTAMPS[cache_key] = now
    try:
        _DB_THREAD_POOL.submit(fn)
    except Exception:
        pass


def get_all_entreprises_resilient(force_remote: bool = False) -> List[Dict[str, Any]]:
    """Récupère toutes les entreprises en Local-First (SQLite < 2 ms), avec rafraîchissement Supabase en arrière-plan."""
    conn = get_sqlite_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM entreprises ORDER BY date_inscription DESC")
    local_rows = [_hydrater_champs_identite_entreprise(dict(r)) for r in cur.fetchall()]
    conn.close()

    sp = get_supabase_client()
    if sp:
        def fetch_and_mirror():
            try:
                res = sp.table("entreprises").select("*").order("date_inscription", desc=True).execute()
                data = res.data or []
                if data:
                    hydrated = [_hydrater_champs_identite_entreprise(d) for d in data]
                    try:
                        mirror_entreprises_to_sqlite(hydrated)
                    except Exception as e:
                        print(f"[MIRROR ERROR] {e}")
                    return hydrated
            except Exception as e:
                print(f"[BG ENTREPRISES REFRESH ERROR] {e}")
            return None

        if local_rows and not force_remote:
            _trigger_bg_refresh("all_entreprises", fetch_and_mirror, min_interval_sec=30.0)
            return local_rows

        data = run_with_timeout(fetch_and_mirror, timeout_seconds=2.5, fallback=None)
        if data is not None:
            return data

    return local_rows


def is_transaction_cancelled(tx: Optional[Dict[str, Any]]) -> bool:
    """Retourne True si une transaction est logiquement annulée."""
    if not isinstance(tx, dict):
        return False
    return str(tx.get("statut_validation") or "").strip().upper() in ("ANNULE", "ANNULÉ")


def filter_active_transactions(txs: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Exclut les transactions logiquement annulées tout en conservant l'historique en base."""
    return [t for t in (txs or []) if not is_transaction_cancelled(t)]


def get_transactions_resilient(entreprise_id: str, force_remote: bool = False, include_cancelled: bool = False) -> List[Dict[str, Any]]:
    """Récupère les transactions en Local-First (RAM < 0.05 ms, SQLite < 2 ms) avec rafraîchissement Supabase asynchrone."""
    if not entreprise_id or str(entreprise_id).startswith("new_"):
        return []

    def _apply_cancelled_filter(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if include_cancelled:
            return [dict(r) for r in rows]
        return [dict(r) for r in rows if not is_transaction_cancelled(r)]

    ent_key = str(entreprise_id)
    now_mono = time.monotonic()
    if not force_remote:
        with _RAM_CACHE_LOCK:
            cached = _TX_RAM_CACHE.get(ent_key)
            if cached and (now_mono - cached[0]) < _RAM_CACHE_TTL_SEC:
                return _apply_cancelled_filter(cached[1])

    # 1. Lecture locale SQLite immédiate (<2ms)
    conn = get_sqlite_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM transactions WHERE entreprise_id = ? ORDER BY date_operation DESC, created_at DESC", (ent_key,))
    sqlite_rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    for r in sqlite_rows:
        j_url = r.get("justificatif_url")
        if j_url:
            r["preuves_numeriques"] = [{"url": j_url, "type_preuve": "PHOTO_RECU"}]
        else:
            r["preuves_numeriques"] = []

    with _RAM_CACHE_LOCK:
        _TX_RAM_CACHE[ent_key] = (now_mono, [dict(r) for r in sqlite_rows])

    # 2. Interrogation Supabase (uniquement en arrière-plan si déjà en cache SQLite et pas de force_remote)
    sp = get_supabase_client()
    if sp:
        def fetch_sp():
            try:
                res = sp.table("transactions").select("*, preuves_numeriques(*)").eq("entreprise_id", entreprise_id).order("date_operation", desc=True).order("created_at", desc=True).execute()
                return res.data or []
            except Exception:
                res = sp.table("transactions").select("*").eq("entreprise_id", entreprise_id).order("date_operation", desc=True).order("created_at", desc=True).execute()
                return res.data or []

        def fetch_and_mirror():
            try:
                sp_rows = fetch_sp()
                if sp_rows:
                    mirror_transactions_to_sqlite(sp_rows)
                return sp_rows
            except Exception as e:
                print(f"[BG TX REFRESH ERROR] {e}")
                return None

        if (sqlite_rows or f"tx_{entreprise_id}" in _BG_REFRESH_TIMESTAMPS) and not force_remote:
            _trigger_bg_refresh(f"tx_{entreprise_id}", fetch_and_mirror, min_interval_sec=20.0)
            return _apply_cancelled_filter(sqlite_rows)

        _BG_REFRESH_TIMESTAMPS[f"tx_{entreprise_id}"] = time.monotonic()
        sp_data = run_with_timeout(fetch_sp, timeout_seconds=3.0, fallback=None)
        if sp_data is not None:
            try:
                mirror_transactions_to_sqlite(sp_data)
            except Exception as e:
                print(f"[MIRROR TX ERROR] {e}")

            # Fusionner les transactions par ID pour garantir la présence des transactions locales et distantes
            tx_map = {str(r["id"]): r for r in sqlite_rows}
            for s in sp_data:
                s_id = str(s["id"])
                if s_id in tx_map and tx_map[s_id].get("sync_status") == "PENDING_SYNC":
                    continue
                tx_map[s_id] = s
            merged = list(tx_map.values())
            merged.sort(key=lambda x: (str(x.get("date_operation") or ""), str(x.get("created_at") or "")), reverse=True)
            return _apply_cancelled_filter(merged)

    return _apply_cancelled_filter(sqlite_rows)


def get_entreprise_by_phone_resilient(phone: str, force_remote: bool = False) -> Optional[Dict[str, Any]]:
    """Recherche une entreprise en Local-First (RAM < 0.05 ms, SQLite < 2 ms) par téléphone principal ou secondaire."""
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    if not clean_p:
        return None

    now_mono = time.monotonic()
    if not force_remote:
        with _RAM_CACHE_LOCK:
            cached_ent = _ENT_PHONE_CACHE.get(clean_p)
            if cached_ent and (now_mono - cached_ent[0]) < _RAM_CACHE_TTL_SEC:
                return dict(cached_ent[1])

    # 1. Lecture locale SQLite immédiate (< 2 ms)
    conn = get_sqlite_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM entreprises WHERE telephone_whatsapp LIKE ? OR donnees_onboarding LIKE ? LIMIT 1", (f"%{clean_p}%", f"%{clean_p}%"))
    row = cur.fetchone()
    conn.close()
    local_ent = _hydrater_champs_identite_entreprise(dict(row)) if row else None
    if local_ent:
        with _RAM_CACHE_LOCK:
            _ENT_PHONE_CACHE[clean_p] = (now_mono, dict(local_ent))

    sp = get_supabase_client()
    if sp:
        def fetch_sp_targeted():
            res = sp.table("entreprises").select("*").ilike("telephone_whatsapp", f"%{clean_p}%").limit(1).execute()
            if res.data:
                return res.data[0]
            # Recherche secondaire ciblée dans donnees_onboarding côté Postgres (sans select("*") complet)
            try:
                res2 = sp.table("entreprises").select("*").ilike("donnees_onboarding::text", f"%{clean_p}%").limit(1).execute()
                if res2.data:
                    return res2.data[0]
            except Exception:
                pass
            return None

        def bg_refresh_ent():
            try:
                d = fetch_sp_targeted()
                if d is not None:
                    d = _hydrater_champs_identite_entreprise(d)
                    mirror_entreprises_to_sqlite([d])
            except Exception as e:
                print(f"[BG ENT REFRESH ERROR] {e}")

        if local_ent and not force_remote:
            _trigger_bg_refresh(f"ent_{clean_p}", bg_refresh_ent, min_interval_sec=30.0)
            return local_ent

        data = run_with_timeout(fetch_sp_targeted, timeout_seconds=2.0, fallback=None)
        if data is not None:
            data = _hydrater_champs_identite_entreprise(data)
            try:
                mirror_entreprises_to_sqlite([data])
            except Exception:
                pass
            return data

    return local_ent


# =========================================================================
# ÉCRITURES RÉSILIpackage (SQLITE IMMÉDIAT + ASYNC/QUEUE SUPABASE)
# =========================================================================

def save_transaction_resilient(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enregistre une transaction immédiatement en SQLite local (garantie zéro perte),
    puis tente de synchroniser avec Supabase. En cas d'échec ou de timeout Supabase,
    met en file d'attente pour sync en arrière-plan.
    """
    tx_id = payload.get("id") or str(uuid.uuid4())
    now_str = datetime.utcnow().isoformat()
    date_op = payload.get("date_operation") or datetime.now().strftime("%Y-%m-%d")

    tx_row = {
        "id": tx_id,
        "entreprise_id": str(payload.get("entreprise_id")),
        "date_operation": str(date_op),
        "libelle": payload.get("libelle") or "Opération",
        "compte_syscohada": str(payload.get("compte_syscohada") or "701"),
        "type_flux": str(payload.get("type_flux") or "ENTREE").upper(),
        "est_professionnel": 1 if payload.get("est_professionnel", True) else 0,
        "montant_fcfa": float(payload.get("montant_fcfa") or 0),
        "source_paiement": str(payload.get("source_paiement") or "ESPECES"),
        "statut_validation": str(payload.get("statut_validation") or "VALIDE_PME"),
        "reference_externe": payload.get("reference_externe"),
        "created_at": payload.get("created_at") or now_str,
        "updated_at": now_str,
        "sync_status": "PENDING_SYNC"
    }

    # 1. Écriture immédiate dans SQLite local (garantie absolue)
    conn = get_sqlite_conn()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO transactions (
        id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux,
        est_professionnel, montant_fcfa, source_paiement, statut_validation,
        reference_externe, created_at, updated_at, sync_status
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(id) DO UPDATE SET
        montant_fcfa=excluded.montant_fcfa,
        libelle=excluded.libelle,
        compte_syscohada=excluded.compte_syscohada,
        type_flux=excluded.type_flux,
        source_paiement=excluded.source_paiement,
        date_operation=excluded.date_operation,
        updated_at=excluded.updated_at
    """, (
        tx_row["id"], tx_row["entreprise_id"], tx_row["date_operation"],
        tx_row["libelle"], tx_row["compte_syscohada"], tx_row["type_flux"],
        tx_row["est_professionnel"], tx_row["montant_fcfa"], tx_row["source_paiement"],
        tx_row["statut_validation"], tx_row["reference_externe"], tx_row["created_at"],
        tx_row["updated_at"], tx_row["sync_status"]
    ))
    # 2. Mise en file d'attente immédiate et réveil du worker Supabase en arrière-plan (1 seul commit)
    sp = get_supabase_client()
    if sp:
        cur.execute("""
        INSERT INTO sync_queue (action, table_name, record_id, payload, created_at)
        VALUES ('UPSERT', 'transactions', ?, ?, ?)
        """, (tx_id, json.dumps(tx_row, ensure_ascii=False), now_str))
        conn.commit()
        conn.close()
        _invalidate_tx_cache(tx_row["entreprise_id"])
        _wake_sync_worker()
    else:
        conn.commit()
        conn.close()
        _invalidate_tx_cache(tx_row["entreprise_id"])

    return {"status": "success", "id": tx_id, "data": [tx_row], "synced_to_supabase": False, "queued_for_sync": bool(sp)}


def update_transaction_resilient(tx_id: str, update_fields: Dict[str, Any], entreprise_id: Optional[str] = None) -> Dict[str, Any]:
    """Modifie une transaction en local SQLite immédiatement, puis sync avec Supabase."""
    if not tx_id:
        return {"status": "error", "message": "ID manquant", "synced_to_supabase": False, "queued_for_sync": False}

    now_str = datetime.utcnow().isoformat()
    conn = get_sqlite_conn()
    cur = conn.cursor()

    row_tx = cur.execute("SELECT entreprise_id FROM transactions WHERE id = ? LIMIT 1", (str(tx_id),)).fetchone()
    target_ent_id = str(entreprise_id or "").strip()
    sp = get_supabase_client()

    if row_tx is not None:
        local_ent_id = str(row_tx["entreprise_id"] or "").strip()
        if target_ent_id and local_ent_id != target_ent_id:
            conn.close()
            return {"status": "error", "message": "Accès refusé : propriétaire SQLite incohérent", "synced_to_supabase": False, "queued_for_sync": False}
        target_ent_id = local_ent_id
        if not target_ent_id:
            conn.close()
            return {"status": "error", "message": "Entreprise propriétaire introuvable", "synced_to_supabase": False, "queued_for_sync": False}
    else:
        if not target_ent_id or not sp:
            conn.close()
            return {"status": "error", "message": "Transaction introuvable ou vérification distante impossible", "synced_to_supabase": False, "queued_for_sync": False}
        try:
            r_sp = sp.table("transactions").select("entreprise_id").eq("id", str(tx_id)).limit(1).execute()
            sp_ent_id = str(r_sp.data[0].get("entreprise_id") or "").strip() if (r_sp and getattr(r_sp, "data", None)) else ""
        except Exception:
            sp_ent_id = ""
        if not sp_ent_id or sp_ent_id != target_ent_id:
            conn.close()
            return {"status": "error", "message": "Transaction introuvable ou non autorisée", "synced_to_supabase": False, "queued_for_sync": False}

    set_clauses = ["updated_at = ?", "sync_status = 'PENDING_SYNC'"]
    params = [now_str]

    for k, v in update_fields.items():
        if k in ["libelle", "compte_syscohada", "type_flux", "source_paiement", "date_operation", "statut_validation", "reference_externe", "justificatif_url"]:
            set_clauses.append(f"{k} = ?")
            params.append(str(v))
        elif k == "montant_fcfa":
            set_clauses.append("montant_fcfa = ?")
            params.append(float(v))
        elif k == "est_professionnel":
            set_clauses.append("est_professionnel = ?")
            params.append(1 if v else 0)

    if row_tx is not None:
        params.extend([str(tx_id), target_ent_id])
        cur.execute(f"UPDATE transactions SET {', '.join(set_clauses)} WHERE id = ? AND entreprise_id = ?", params)
        if cur.rowcount <= 0:
            conn.rollback()
            conn.close()
            return {"status": "error", "message": "Aucune ligne autorisée mise à jour", "synced_to_supabase": False, "queued_for_sync": False}

    # Sync Supabase asynchrone via sync_queue (1 seul commit, zéro blocage)
    if sp:
        sync_payload = dict(update_fields)
        sync_payload["entreprise_id"] = target_ent_id
        sync_payload.setdefault("updated_at", now_str)
        cur.execute("""
        INSERT INTO sync_queue (action, table_name, record_id, payload, created_at)
        VALUES ('UPDATE', 'transactions', ?, ?, ?)
        """, (str(tx_id), json.dumps(sync_payload, ensure_ascii=False), now_str))
        conn.commit()
        conn.close()
        _invalidate_tx_cache(target_ent_id)
        _wake_sync_worker()
    else:
        conn.commit()
        conn.close()
        _invalidate_tx_cache(target_ent_id)

    return {"status": "success", "synced_to_supabase": False, "queued_for_sync": bool(sp)}


def delete_transaction_resilient(
    tx_id: str,
    entreprise_id: Optional[str] = None,
    allow_maintenance_delete: bool = False,
) -> Dict[str, Any]:
    """
    Suppression physique désactivée pour les opérations métier ordinaires (utiliser statut_validation='ANNULE').
    En mode maintenance explicite (`allow_maintenance_delete=True`), exige `entreprise_id`,
    vérifie le propriétaire et refuse si un justificatif est rattaché à la transaction.
    """
    if not allow_maintenance_delete:
        return {
            "status": "error",
            "message": "Suppression physique désactivée pour les opérations métier : utilisez l'annulation logique (statut_validation='ANNULE').",
            "deleted_local": 0,
            "synced_to_supabase": False,
            "queued_for_sync": False,
        }
    target_ent_id = str(entreprise_id or "").strip()
    if not tx_id or not target_ent_id:
        return {
            "status": "error",
            "message": "ID transaction et entreprise_id requis pour la suppression de maintenance.",
            "deleted_local": 0,
            "synced_to_supabase": False,
            "queued_for_sync": False,
        }

    sp = get_supabase_client()
    if sp:
        r_pr = sp.table("preuves_numeriques").select("id").eq("transaction_id", str(tx_id)).limit(1).execute()
        if r_pr and getattr(r_pr, "data", None):
            return {
                "status": "error",
                "message": "Suppression refusée : justificatif(s) numérique(s) rattaché(s) à la transaction.",
                "deleted_local": 0,
                "synced_to_supabase": False,
                "queued_for_sync": False,
            }

    now_str = datetime.utcnow().isoformat()
    conn = get_sqlite_conn()
    cur = conn.cursor()
    row_tx = cur.execute("SELECT entreprise_id, justificatif_url FROM transactions WHERE id = ? LIMIT 1", (str(tx_id),)).fetchone()
    if row_tx is not None:
        local_ent_id = str(row_tx["entreprise_id"] or "").strip()
        if local_ent_id != target_ent_id:
            conn.close()
            return {
                "status": "error",
                "message": "Accès refusé : propriétaire SQLite incohérent.",
                "deleted_local": 0,
                "synced_to_supabase": False,
                "queued_for_sync": False,
            }
        if str(row_tx["justificatif_url"] or "").strip():
            conn.close()
            return {
                "status": "error",
                "message": "Suppression refusée : justificatif rattaché à la transaction locale.",
                "deleted_local": 0,
                "synced_to_supabase": False,
                "queued_for_sync": False,
            }

    cur.execute("DELETE FROM transactions WHERE id = ? AND entreprise_id = ?", (str(tx_id), target_ent_id))
    deleted_local = cur.rowcount

    if sp and deleted_local > 0:
        cur.execute(
            """
            INSERT INTO sync_queue (action, table_name, record_id, payload, created_at)
            VALUES ('DELETE', 'transactions', ?, ?, ?)
            """,
            (str(tx_id), json.dumps({"entreprise_id": target_ent_id, "maintenance_delete": True}), now_str),
        )
        conn.commit()
        conn.close()
        _invalidate_tx_cache(target_ent_id)
        _wake_sync_worker()
    else:
        conn.commit()
        conn.close()
        _invalidate_tx_cache(target_ent_id)

    return {"status": "success", "deleted_local": deleted_local, "synced_to_supabase": False, "queued_for_sync": bool(sp and deleted_local > 0)}


def save_or_update_entreprise_resilient(ent_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Crée ou met à jour une entreprise avec réplication locale et compatibilité schéma Supabase."""
    tel = ent_dict.get("telephone_whatsapp")
    ex = get_entreprise_by_phone_resilient(tel) if tel else None
    ent_id = ent_dict.get("id") or (ex.get("id") if ex else None) or str(uuid.uuid4())
    ent_dict = dict(ent_dict)
    ent_dict["id"] = ent_id
    if not ent_dict.get("nom_entreprise"):
        if ex and ex.get("nom_entreprise"):
            ent_dict["nom_entreprise"] = ex["nom_entreprise"]
        elif tel:
            ent_dict["nom_entreprise"] = f"Entreprise {str(tel)[-4:]}"

    # Fusionner aussi les colonnes étendues dans donnees_onboarding pour garantie 100% pré-migration SQL
    ex_ob = (ex.get("donnees_onboarding") if isinstance(ex, dict) and isinstance(ex.get("donnees_onboarding"), dict) else {})
    cur_ob = ent_dict.get("donnees_onboarding")
    if isinstance(cur_ob, str):
        try:
            cur_ob = json.loads(cur_ob)
        except Exception:
            cur_ob = {}
    merged_ob = dict(ex_ob)
    if isinstance(cur_ob, dict):
        merged_ob.update(cur_ob)
    for _ek in SUPABASE_ENTREPRISE_EXTENDED_COLUMNS:
        if ent_dict.get(_ek) not in (None, ""):
            merged_ob[_ek] = ent_dict[_ek]
    if merged_ob:
        ent_dict["donnees_onboarding"] = merged_ob

    mirror_entreprises_to_sqlite([ent_dict])

    sp = get_supabase_client()
    if sp:
        try:
            conn_q = get_sqlite_conn()
            conn_q.execute(
                """
                INSERT INTO sync_queue (action, table_name, record_id, payload, created_at)
                VALUES ('UPSERT', 'entreprises', ?, ?, ?)
                """,
                (str(ent_id), json.dumps(ent_dict, ensure_ascii=False), datetime.utcnow().isoformat()),
            )
            conn_q.commit()
            conn_q.close()
            _wake_sync_worker()
        except Exception as e_q:
            print(f"[SYNC QUEUE ENTREPRISE ERR] {e_q}")

    return _hydrater_champs_identite_entreprise(ent_dict)


def enregistrer_preuve_document_officiel_resilient(
    entreprise_id: str,
    telephone_whatsapp: str,
    type_piece: str,
    url_fichier: str,
    sha256_hash: str,
    statut_verification: str = "VALIDE",
    metadata_ocr: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Archive une pièce officielle / KYC (NINEA, RCCM, ATTESTATION_CAPITAL, CNI_GERANT, SELFIE_GERANT)
    dans SQLite `preuves_documents` ET dans Supabase `preuves_numeriques` (tolérant pré/post migration SQL).
    """
    doc_id = str(uuid.uuid4())
    now_iso = datetime.utcnow().isoformat()
    meta_dict = metadata_ocr if isinstance(metadata_ocr, dict) else {}
    meta_json = json.dumps(meta_dict, ensure_ascii=False)
    clean_p = re.sub(r"\D", "", str(telephone_whatsapp or ""))

    conn = get_sqlite_conn()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO preuves_documents (
        id, entreprise_id, telephone_whatsapp, type_piece, url_fichier, hash_sha256,
        statut_verification, metadata_ocr, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        doc_id, str(entreprise_id or ""), clean_p, str(type_piece or "DOCUMENT").upper(),
        str(url_fichier or ""), str(sha256_hash or ""), str(statut_verification or "VALIDE"),
        meta_json, now_iso
    ))
    conn.commit()
    conn.close()
    _invalidate_ent_cache()

    sp = get_supabase_client()
    if sp and url_fichier:
        def push_pdoc():
            row_sp = {
                "entreprise_id": str(entreprise_id) if entreprise_id else None,
                "transaction_id": None,
                "type_piece": str(type_piece or "DOCUMENT").upper(),
                "type_preuve": "DOCUMENT_PDF" if str(url_fichier).lower().endswith(".pdf") else "PHOTO_IDENTITE",
                "url_fichier": url_fichier,
                "hash_sha256": sha256_hash or "",
                "statut_verification": statut_verification or "VALIDE",
                "metadata_ocr": meta_dict,
                "est_valide": statut_verification in ("VALIDE", "CERTIFIE_CABINET"),
            }
            try:
                sp.table("preuves_numeriques").insert({k: v for k, v in row_sp.items() if v is not None or k == "transaction_id"}).execute()
                return True
            except Exception:
                try:
                    tp_b = "DOCUMENT_PDF" if str(url_fichier).lower().endswith(".pdf") else "PHOTO_IDENTITE"
                    sp.table("preuves_numeriques").insert({
                        "transaction_id": None,
                        "type_preuve": f"{tp_b}||{str(type_piece or 'DOCUMENT').upper()}",
                        "url_fichier": url_fichier,
                        "hash_sha256": sha256_hash or "",
                    }).execute()
                    return True
                except Exception:
                    return False
        run_with_timeout(push_pdoc, timeout_seconds=2.0, fallback=False)

    return {
        "id": doc_id,
        "entreprise_id": entreprise_id,
        "telephone_whatsapp": clean_p,
        "type_piece": str(type_piece or "DOCUMENT").upper(),
        "url_fichier": url_fichier,
        "hash_sha256": sha256_hash,
        "statut_verification": statut_verification,
        "metadata_ocr": meta_dict,
        "created_at": now_iso,
    }


def lister_preuves_documents_officiels_resilient(entreprise_id: str = None, phone: str = None) -> List[Dict[str, Any]]:
    """Liste les documents officiels / KYC archivés pour une entreprise (SQLite + Supabase)."""
    clean_p = re.sub(r"\D", "", str(phone or ""))
    conn = get_sqlite_conn()
    cur = conn.cursor()
    if entreprise_id and clean_p:
        cur.execute("SELECT * FROM preuves_documents WHERE entreprise_id = ? OR telephone_whatsapp = ? ORDER BY created_at DESC", (str(entreprise_id), clean_p))
    elif entreprise_id:
        cur.execute("SELECT * FROM preuves_documents WHERE entreprise_id = ? ORDER BY created_at DESC", (str(entreprise_id),))
    elif clean_p:
        cur.execute("SELECT * FROM preuves_documents WHERE telephone_whatsapp = ? ORDER BY created_at DESC", (clean_p,))
    else:
        cur.execute("SELECT * FROM preuves_documents ORDER BY created_at DESC LIMIT 200")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    for r in rows:
        if isinstance(r.get("metadata_ocr"), str):
            try:
                r["metadata_ocr"] = json.loads(r["metadata_ocr"])
            except Exception:
                r["metadata_ocr"] = {}
    if not rows and clean_p:
        sp = get_supabase_client()
        if sp:
            def _fetch_sp_proofs():
                try:
                    res = sp.table("preuves_numeriques").select("*").ilike("url_fichier", f"%/{clean_p}/%").limit(50).execute()
                    return res.data or []
                except Exception:
                    return []
            sp_rows = run_with_timeout(_fetch_sp_proofs, timeout_seconds=2.0, fallback=[]) or []
            for sr in sp_rows:
                tp_raw = str(sr.get("type_piece") or sr.get("type_preuve") or "")
                tp_piece = tp_raw.split("||")[-1] if "||" in tp_raw else tp_raw
                rows.append({
                    "id": sr.get("id") or "",
                    "entreprise_id": sr.get("entreprise_id") or str(entreprise_id or ""),
                    "telephone_whatsapp": clean_p,
                    "type_piece": tp_piece.upper() or "DOCUMENT",
                    "url_fichier": sr.get("url_fichier") or "",
                    "hash_sha256": sr.get("hash_sha256") or "",
                    "statut_verification": sr.get("statut_verification") or "VALIDE",
                    "metadata_ocr": sr.get("metadata_ocr") or {},
                    "created_at": sr.get("created_at") or "",
                })
    return rows


def rechercher_doublons_identite_resilient(
    current_phone: str,
    ninea: Optional[str] = None,
    rccm: Optional[str] = None,
    cni_numero: Optional[str] = None,
    sha256_hash: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Vérifie qu'un NINEA, RCCM, N° CNI ou hash SHA-256 n'est pas déjà rattaché à un AUTRE compte WhatsApp.
    Interroge SQLite (entreprises + preuves_documents) et Supabase (si disponible).
    """
    clean_cur = re.sub(r"\D", "", str(current_phone or ""))
    norm_nin = re.sub(r"[^A-Z0-9]", "", str(ninea or "").upper())
    if norm_nin in ("", "NONIDENTIFIE", "ENCOURS", "NONE", "NULL"):
        norm_nin = ""
    norm_rc = re.sub(r"[^A-Z0-9]", "", str(rccm or "").upper())
    if norm_rc in ("", "NONRENSEIGNE", "NONIDENTIFIE", "NONE", "NULL"):
        norm_rc = ""
    norm_cni = re.sub(r"[^A-Z0-9]", "", str(cni_numero or "").upper())
    norm_sha = str(sha256_hash or "").strip().lower()

    conflits: List[Dict[str, str]] = []

    def _same_account(other_phone: str) -> bool:
        o_cl = re.sub(r"\D", "", str(other_phone or ""))
        if not clean_cur or not o_cl:
            return False
        return (clean_cur == o_cl) or (clean_cur[-9:] == o_cl[-9:])

    all_ents = get_all_entreprises_resilient()
    for e in all_ents:
        o_tel = str(e.get("telephone_whatsapp") or "")
        if _same_account(o_tel):
            continue
        o_nom = e.get("nom_entreprise") or o_tel[-4:]
        e_nin = re.sub(r"[^A-Z0-9]", "", str(e.get("ninea") or "").upper())
        e_rc = re.sub(r"[^A-Z0-9]", "", str(e.get("registre_commerce") or e.get("rccm") or "").upper())
        e_cni = re.sub(r"[^A-Z0-9]", "", str(e.get("gerant_cni_numero") or "").upper())
        e_att_sha = str(e.get("attestation_capital_sha256") or "").strip().lower()
        e_cni_sha = str(e.get("gerant_cni_sha256") or "").strip().lower()
        e_slf_sha = str(e.get("gerant_selfie_sha256") or "").strip().lower()

        if norm_nin and e_nin and norm_nin == e_nin:
            conflits.append({"type": "DOUBLON_NINEA", "valeur": ninea or norm_nin, "compte": o_nom, "telephone": o_tel})
        if norm_rc and e_rc and norm_rc == e_rc:
            conflits.append({"type": "DOUBLON_RCCM", "valeur": rccm or norm_rc, "compte": o_nom, "telephone": o_tel})
        if norm_cni and e_cni and norm_cni == e_cni:
            conflits.append({"type": "DOUBLON_CNI", "valeur": cni_numero or norm_cni, "compte": o_nom, "telephone": o_tel})
        if norm_sha and norm_sha in (e_att_sha, e_cni_sha, e_slf_sha):
            conflits.append({"type": "DOUBLON_FICHIER_SHA256", "valeur": norm_sha[:12], "compte": o_nom, "telephone": o_tel})

    if norm_sha:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("SELECT entreprise_id, telephone_whatsapp, type_piece FROM preuves_documents WHERE LOWER(hash_sha256) = ?", (norm_sha,))
        for r in cur.fetchall():
            r_tel = str(r["telephone_whatsapp"] or "")
            if r_tel and not _same_account(r_tel):
                conflits.append({"type": "DOUBLON_FICHIER_SHA256", "valeur": norm_sha[:12], "compte": r["type_piece"] or "Document", "telephone": r_tel})
        conn.close()

        sp = get_supabase_client()
        if sp:
            def _chk_sp_sha():
                try:
                    res = sp.table("preuves_numeriques").select("transaction_id, url_fichier").eq("hash_sha256", norm_sha).limit(5).execute()
                    return res.data or []
                except Exception:
                    return []
            sp_hits = run_with_timeout(_chk_sp_sha, timeout_seconds=1.5, fallback=[]) or []
            for h in sp_hits:
                u = str(h.get("url_fichier") or "")
                if u and clean_cur and clean_cur not in u and not any(c["type"] == "DOUBLON_FICHIER_SHA256" for c in conflits):
                    conflits.append({"type": "DOUBLON_FICHIER_SHA256", "valeur": norm_sha[:12], "compte": "Archive Supabase", "telephone": "Autre compte"})

    # Dédupliquer par (type, telephone)
    seen = set()
    uniq = []
    for c in conflits:
        k = (c["type"], c["telephone"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)

    return {
        "est_doublon": len(uniq) > 0,
        "conflits": uniq,
        "alertes": [f"{c['type']} ({c['valeur']}) déjà associé au dossier {c['compte']}" for c in uniq],
    }


# =========================================================================
# WORKER D'ARRIÈRE-PLAN POUR LE DÉPILAGE DE LA FILE D'ATTENTE SYNC
# =========================================================================

def _ensure_sync_queue_lease_columns(conn) -> None:
    """Assure la présence des colonnes de bail multi-processus sur sync_queue sans migration externe."""
    cur = conn.cursor()
    cols = {r[1] for r in cur.execute("PRAGMA table_info(sync_queue)").fetchall()}
    if "claimed_by" not in cols:
        cur.execute("ALTER TABLE sync_queue ADD COLUMN claimed_by TEXT")
    if "lease_expires_at" not in cols:
        cur.execute("ALTER TABLE sync_queue ADD COLUMN lease_expires_at REAL DEFAULT 0")
    if "status" not in cols:
        cur.execute("ALTER TABLE sync_queue ADD COLUMN status TEXT DEFAULT 'PENDING'")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sync_queue_claim ON sync_queue(status, lease_expires_at, id)")
    conn.commit()


def renew_sync_queue_lease(
    item_id: int,
    worker_id: str,
    lease_seconds: float = 60.0,
    max_total_lease_seconds: float = 300.0,
    claimed_at_epoch: Optional[float] = None,
) -> bool:
    """Prolonge conditionnellement le bail d'une entrée si elle appartient encore à worker_id et reste sous le plafond."""
    now_epoch = time.time()
    new_until = now_epoch + max(0.05, float(lease_seconds))
    if claimed_at_epoch is not None and (new_until - float(claimed_at_epoch)) > float(max_total_lease_seconds):
        return False
    conn = get_sqlite_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """
            UPDATE sync_queue
            SET lease_expires_at = ?
            WHERE id = ? AND claimed_by = ? AND status = 'IN_FLIGHT' AND lease_expires_at > ?
            """,
            (new_until, int(item_id), str(worker_id), now_epoch),
        )
        conn.commit()
        return cur.rowcount > 0
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False
    finally:
        conn.close()


def _is_stale_transaction_op(sp, record_id: str, op_updated_at: str) -> bool:
    """Vérifie en SQLite local et côté distant si une version plus récente rend l'opération obsolète (REV-03)."""
    op_ts = str(op_updated_at or "").strip()
    if not op_ts:
        return False
    try:
        c_loc = get_sqlite_conn()
        try:
            row_loc = c_loc.execute("SELECT updated_at FROM transactions WHERE id = ? LIMIT 1", (str(record_id),)).fetchone()
            if row_loc:
                loc_ts = str(row_loc["updated_at"] or "").strip()
                if loc_ts and loc_ts > op_ts:
                    return True
        finally:
            c_loc.close()
    except Exception:
        pass
    try:
        r_rem = sp.table("transactions").select("*").eq("id", str(record_id)).limit(1).execute()
        if r_rem and getattr(r_rem, "data", None):
            rem_ts = str((r_rem.data[0] or {}).get("updated_at") or "").strip()
            if rem_ts and rem_ts > op_ts:
                return True
    except Exception:
        pass
    return False


def flush_sync_queue(lease_seconds: float = 60.0, max_total_lease_seconds: float = 300.0):
    """Tente de vider la file d'attente des écritures vers Supabase (bail multi-processus + verrou intra-processus)."""
    with _SYNC_QUEUE_LOCK:
        return _flush_sync_queue_unlocked(lease_seconds=lease_seconds, max_total_lease_seconds=max_total_lease_seconds)


def _flush_sync_queue_unlocked(lease_seconds: float = 60.0, max_total_lease_seconds: float = 300.0):
    """Implémentation interne de flush_sync_queue avec revendication atomique par bail SQLite (BEGIN IMMEDIATE)."""
    sp = get_supabase_client()
    if not sp:
        return 0

    worker_id = f"{os.getpid()}:{threading.get_ident()}:{uuid.uuid4().hex[:8]}"
    now_epoch = time.time()
    eff_lease = max(0.05, float(lease_seconds))
    lease_until = now_epoch + eff_lease

    conn = get_sqlite_conn()
    try:
        _ensure_sync_queue_lease_columns(conn)
        cur = conn.cursor()
        conn.execute("BEGIN IMMEDIATE")
        cur.execute(
            """
            UPDATE sync_queue
            SET claimed_by = ?, lease_expires_at = ?, status = 'IN_FLIGHT'
            WHERE id IN (
                SELECT id FROM sync_queue
                WHERE (claimed_by IS NULL OR lease_expires_at IS NULL OR lease_expires_at <= ?)
                ORDER BY id ASC
                LIMIT 50
            )
            AND (claimed_by IS NULL OR lease_expires_at IS NULL OR lease_expires_at <= ?)
            """,
            (worker_id, lease_until, now_epoch, now_epoch),
        )
        cur.execute("SELECT * FROM sync_queue WHERE claimed_by = ? ORDER BY id ASC", (worker_id,))
        pending = [dict(r) for r in cur.fetchall()]
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()

    if not pending:
        return 0

    flushed_count = 0
    try:
        for item in pending:
            item_id = item["id"]
            table = item["table_name"]
            action = item["action"]
            record_id = item["record_id"]
            try:
                payload = json.loads(item["payload"])
            except Exception:
                payload = {}

            hb_stop = threading.Event()
            def _heartbeat(iid=item_id):
                interval = max(0.02, min(eff_lease * 0.4, 15.0))
                while not hb_stop.wait(interval):
                    if not renew_sync_queue_lease(
                        iid,
                        worker_id,
                        lease_seconds=eff_lease,
                        max_total_lease_seconds=max_total_lease_seconds,
                        claimed_at_epoch=now_epoch,
                    ):
                        break

            hb_thread = threading.Thread(target=_heartbeat, name=f"sync_lease_hb_{item_id}", daemon=True)
            hb_thread.start()

            success = False
            blocked_purge = False
            stale_skip = False
            try:
                op_ts = str(payload.get("updated_at") or "").strip()
                if table == "transactions" and action in ("INSERT", "UPSERT", "UPDATE") and op_ts:
                    if _is_stale_transaction_op(sp, str(record_id), op_ts):
                        stale_skip = True
                        print(f"[SYNC QUEUE STALE] {action} transactions:{record_id} ignoré (version plus récente détectée).")

                if not stale_skip:
                    sp_payload = sanitize_payload_for_supabase(table, payload)
                    if action in ["INSERT", "UPSERT"]:
                        try:
                            res = sp.table(table).upsert(sp_payload).execute()
                            if res.data:
                                success = True
                        except Exception:
                            if table == "entreprises":
                                base_sp = {k: v for k, v in sp_payload.items() if k in SUPABASE_ENTREPRISE_BASE_COLUMNS}
                                res = sp.table(table).upsert(base_sp).execute()
                                if res.data:
                                    success = True
                            else:
                                raise
                    elif action == "UPDATE":
                        if table == "transactions":
                            expected_ent_id = str(payload.get("entreprise_id") or "").strip()
                            if not expected_ent_id:
                                c_chk = get_sqlite_conn()
                                try:
                                    row_local_ent = c_chk.execute("SELECT entreprise_id FROM transactions WHERE id = ? LIMIT 1", (str(record_id),)).fetchone()
                                    if row_local_ent:
                                        expected_ent_id = str(row_local_ent["entreprise_id"] or "").strip()
                                finally:
                                    c_chk.close()
                            if not expected_ent_id:
                                blocked_purge = True
                                print(f"[SYNC QUEUE BLOCKED] UPDATE transactions:{record_id} sans entreprise_id refusé.")
                            else:
                                r_owner = sp.table("transactions").select("entreprise_id").eq("id", str(record_id)).limit(1).execute()
                                remote_ent_id = str(r_owner.data[0].get("entreprise_id") or "").strip() if (r_owner and getattr(r_owner, "data", None)) else ""
                                if not remote_ent_id or remote_ent_id != expected_ent_id:
                                    blocked_purge = True
                                    print(f"[SYNC QUEUE BLOCKED] UPDATE transactions:{record_id} propriétaire distant ({remote_ent_id}) != attendu ({expected_ent_id}).")
                                else:
                                    sp_upd = {k: v for k, v in sp_payload.items() if k != "entreprise_id"}
                                    res = sp.table(table).update(sp_upd).eq("id", record_id).eq("entreprise_id", expected_ent_id).execute()
                                    if res.data:
                                        success = True
                        else:
                            res = sp.table(table).update(sp_payload).eq("id", record_id).execute()
                            if res.data:
                                success = True
                    elif action == "DELETE":
                        if table == "transactions":
                            expected_ent_id = str(sp_payload.get("entreprise_id") or "").strip()
                            if not expected_ent_id:
                                blocked_purge = True
                                print(f"[SYNC QUEUE BLOCKED] DELETE transactions:{record_id} sans entreprise_id refusé.")
                            else:
                                r_owner = sp.table("transactions").select("entreprise_id").eq("id", str(record_id)).limit(1).execute()
                                remote_ent_id = str(r_owner.data[0].get("entreprise_id") or "").strip() if (r_owner and getattr(r_owner, "data", None)) else ""
                                if remote_ent_id and remote_ent_id != expected_ent_id:
                                    blocked_purge = True
                                    print(f"[SYNC QUEUE BLOCKED] DELETE transactions:{record_id} propriétaire distant ({remote_ent_id}) != attendu ({expected_ent_id}).")
                                else:
                                    r_pr = sp.table("preuves_numeriques").select("id").eq("transaction_id", str(record_id)).limit(1).execute()
                                    if r_pr and getattr(r_pr, "data", None):
                                        blocked_purge = True
                                        print(f"[SYNC QUEUE BLOCKED] DELETE transactions:{record_id} refusé : preuve numérique rattachée.")
                                    elif hasattr(sp, "rpc") and sp_payload.get("use_atomic_rpc"):
                                        res = sp.rpc("delete_transaction_maintenance_atomic", {"p_tx_id": str(record_id), "p_entreprise_id": expected_ent_id}).execute()
                                        if getattr(res, "data", None) is not None:
                                            success = True
                                    else:
                                        res = sp.table(table).delete().eq("id", str(record_id)).eq("entreprise_id", expected_ent_id).execute()
                                        if res.data is not None:
                                            success = True
                        else:
                            res = sp.table(table).delete().eq("id", str(record_id)).execute()
                            if res.data is not None:
                                success = True

                c_fin = get_sqlite_conn()
                try:
                    if blocked_purge or stale_skip:
                        c_fin.execute("DELETE FROM sync_queue WHERE id = ? AND claimed_by = ?", (item_id, worker_id))
                        c_fin.commit()
                        continue
                    if success:
                        cur_fin = c_fin.execute("DELETE FROM sync_queue WHERE id = ? AND claimed_by = ?", (item_id, worker_id))
                        if cur_fin.rowcount > 0 and table == "transactions":
                            c_fin.execute("UPDATE transactions SET sync_status='SYNCED' WHERE id = ?", (record_id,))
                        c_fin.commit()
                        flushed_count += 1
                        print(f"[SYNC QUEUE] Élément {item_id} ({table}:{record_id}) synchronisé avec succès dans Supabase !")
                    else:
                        c_fin.execute(
                            "UPDATE sync_queue SET attempts = COALESCE(attempts, 0) + 1, status = 'FAILED', claimed_by = NULL, lease_expires_at = 0 WHERE id = ? AND claimed_by = ?",
                            (item_id, worker_id),
                        )
                        c_fin.commit()
                finally:
                    c_fin.close()
            except Exception as err:
                c_err = get_sqlite_conn()
                try:
                    c_err.execute(
                        "UPDATE sync_queue SET attempts = COALESCE(attempts, 0) + 1, last_error = ?, status = 'FAILED', claimed_by = NULL, lease_expires_at = 0 WHERE id = ? AND claimed_by = ?",
                        (str(err)[:250], item_id, worker_id),
                    )
                    c_err.commit()
                finally:
                    c_err.close()
                print(f"[SYNC QUEUE RETRY] Erreur pour {item_id}: {err}")
                break
            finally:
                hb_stop.set()
                hb_thread.join(timeout=1.0)
    finally:
        c_rel = get_sqlite_conn()
        try:
            c_rel.execute(
                "UPDATE sync_queue SET claimed_by = NULL, lease_expires_at = 0, status = 'PENDING' WHERE claimed_by = ? AND status = 'IN_FLIGHT'",
                (worker_id,),
            )
            c_rel.commit()
        finally:
            c_rel.close()

    return flushed_count


# Initialiser la base locale à l'importation
init_local_sqlite()


# =========================================================================
# GESTION DE LA MÉMOIRE LONGUE DURÉE DES MESSAGES (50+ MESSAGES PAR CLIENT)
# =========================================================================

def save_chat_message(phone: str, role: str, text: str):
    """Enregistre un message dans l'historique longue durée (SQLite local + persistance Supabase dans donnees_onboarding['chat_history'])."""
    if not phone or not text:
        return
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO conversation_messages (phone, role, message_text, created_at) VALUES (?, ?, ?, ?)",
            (clean_p, role, text, now_iso)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Erreur save_chat_message SQLite : {e}")

    # Miroir persistant dans Supabase (survit aux redéploiements Render)
    try:
        sp = get_supabase_client()
        if sp and len(clean_p) >= 8:
            tail_p = clean_p[-9:]
            res_e = sp.table("entreprises").select("id, donnees_onboarding").ilike("telephone_whatsapp", f"%{tail_p}%").limit(1).execute()
            if res_e and res_e.data:
                row_e = res_e.data[0]
                don = row_e.get("donnees_onboarding")
                if not isinstance(don, dict):
                    don = {}
                hist = list(don.get("chat_history") or [])
                hist.append({"role": role, "text": str(text)[:1200], "date": now_iso})
                don["chat_history"] = hist[-50:]
                sp.table("entreprises").update({"donnees_onboarding": don}).eq("id", row_e["id"]).execute()
    except Exception as e_sp_h:
        print(f"Info save_chat_message Supabase : {e_sp_h}")


def get_chat_history(phone: str, limit: int = 50) -> list:
    """Récupère les derniers messages échangés (SQLite local avec fallback/source Supabase persistante)."""
    if not phone:
        return []
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    messages = []
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute(
            "SELECT role, message_text, created_at FROM conversation_messages WHERE phone = ? ORDER BY id DESC LIMIT ?",
            (clean_p, limit)
        )
        rows = cur.fetchall()
        conn.close()
        messages = [{"role": r[0], "text": r[1], "date": r[2]} for r in reversed(rows)]
    except Exception as e:
        print(f"Erreur get_chat_history SQLite : {e}")

    # Toujours charger la mémoire persistante Supabase si SQLite local est vide ou plus court (ex. après redéploiement Render)
    try:
        sp = get_supabase_client()
        if sp and len(clean_p) >= 8:
            tail_p = clean_p[-9:]
            res_e = sp.table("entreprises").select("donnees_onboarding").ilike("telephone_whatsapp", f"%{tail_p}%").limit(1).execute()
            if res_e and res_e.data:
                don = res_e.data[0].get("donnees_onboarding") or {}
                sp_hist = don.get("chat_history") if isinstance(don, dict) else None
                if isinstance(sp_hist, list) and len(sp_hist) >= len(messages):
                    messages = sp_hist[-limit:]
    except Exception as e_sp_g:
        print(f"Info get_chat_history Supabase : {e_sp_g}")
    return messages


def format_chat_history_for_llm(phone: str, limit: int = 50) -> str:
    """Formate l'historique des 50 derniers messages pour l'IA Gemini."""
    history = get_chat_history(phone, limit=limit)
    if not history:
        return ""
    lines = []
    for m in history:
        author = "Commerçant" if m["role"] == "user" else "Growth"
        lines.append(f"{author} : « {m['text']} »")
    return "\n".join(lines)


def enregistrer_feedback_utilisateur(phone: str, rating: str, message_id: str = None) -> bool:
    """Enregistre silencieusement une appréciation (LIKE 👍) ou dépréciation (DISLIKE 👎) d'une réponse de Growth."""
    if not phone or not rating:
        return False
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    r_upper = rating.upper().strip()
    r_clean = "DISLIKE" if "DIS" in r_upper else "LIKE"

    # 1. Sauvegarde locale SQLite
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO ai_feedback (phone, rating, message_id, created_at) VALUES (?, ?, ?, ?)",
            (clean_p, r_clean, message_id or "", now_iso)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Erreur enregistrement feedback local : {e}")

    # 2. Sauvegarde Cloud Supabase si connectée
    try:
        sp = get_supabase_client()
        if sp:
            sp.table("ai_feedback").insert({
                "telephone_whatsapp": clean_p,
                "rating": r_clean,
                "message_id": message_id or "",
                "created_at": now_iso
            }).execute()
    except Exception:
        pass

    return True


def obtenir_stats_feedback() -> dict:
    """Calcule les statistiques globales des appréciations (👍) et dépréciations (👎) des utilisateurs."""
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("SELECT rating, COUNT(*) FROM ai_feedback GROUP BY rating")
        rows = cur.fetchall()
        conn.close()

        counts = {"LIKE": 0, "DISLIKE": 0}
        for r, cnt in rows:
            if r in counts:
                counts[r] = cnt
        total = counts["LIKE"] + counts["DISLIKE"]
        pct = round((counts["LIKE"] / total) * 100, 1) if total > 0 else 100.0
        return {
            "likes": counts["LIKE"],
            "dislikes": counts["DISLIKE"],
            "total": total,
            "satisfaction_pct": pct
        }
    except Exception as e:
        print(f"Erreur obtenir_stats_feedback : {e}")
        return {"likes": 0, "dislikes": 0, "total": 0, "satisfaction_pct": 100.0}


def enregistrer_cas_amelioration_ia(phone: str, question: str, reponse: str, score_confiance: float = 0.5, motif: str = "") -> int:
    """Enregistre un cas où l'IA a douté ou reçu un retour négatif, pour apprentissage continu par l'équipe."""
    clean_p = str(phone).replace("+", "").replace(" ", "").strip() if phone else ""
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO ai_learning_backlog (phone, question_utilisateur, reponse_growth, score_confiance, motif, statut, created_at) VALUES (?, ?, ?, ?, ?, 'A_AMELIORER', ?)",
            (clean_p, question, reponse, float(score_confiance), motif, now_iso)
        )
        new_id = cur.lastrowid
        conn.commit()
        conn.close()
        return new_id
    except Exception as e:
        print(f"Erreur enregistrement apprentissage IA : {e}")
        return 0


def obtenir_backlog_amelioration_ia(limit: int = 50) -> list:
    """Récupère les questions où l'IA a besoin de l'équipe pour se perfectionner."""
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute(
            "SELECT id, phone, question_utilisateur, reponse_growth, score_confiance, motif, statut, reponse_amelioree, created_at FROM ai_learning_backlog ORDER BY id DESC LIMIT ?",
            (limit,)
        )
        rows = cur.fetchall()
        conn.close()
        return [
            {
                "id": r[0],
                "phone": r[1],
                "question": r[2],
                "reponse_actuelle": r[3],
                "score_confiance": r[4],
                "motif": r[5],
                "statut": r[6],
                "reponse_amelioree": r[7],
                "date": r[8]
            }
            for r in rows
        ]
    except Exception as e:
        print(f"Erreur obtenir_backlog_amelioration_ia : {e}")
        return []


def perfectionner_reponse_ia(cas_id: int, reponse_parfaite: str) -> bool:
    """Permet à l'équipe d'enseigner la réponse parfaite à Growth pour un cas donné."""
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute(
            "UPDATE ai_learning_backlog SET reponse_amelioree = ?, statut = 'PERFECTIONNE' WHERE id = ?",
            (reponse_parfaite, cas_id)
        )
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Erreur perfectionner_reponse_ia : {e}")
        return False


# ==============================================================================
# COCKPIT CRÉATEUR & DIRECTION GROWTH : SUPERVISION UTILISATEURS & ACTIVITÉ
# ==============================================================================

def obtenir_liste_utilisateurs_createur() -> list:
    """
    Retourne la liste complète de tous les commerçants inscrits avec leur statut d'activité
    en temps réel (Actif aujourd'hui, Inactif > 24h, Inactif > 3 jours) et leur volume de saisies.
    Résilient : fusionne SQLite local et Cloud Supabase.
    """
    utilisateurs_map = {}
    today_str = datetime.now().strftime("%Y-%m-%d")

    # 1. Source SQLite Locale avec agrégation précise des écritures par téléphone
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("""
            SELECT e.telephone_whatsapp,
                   MAX(e.nom_entreprise) as nom_entreprise,
                   MIN(COALESCE(e.date_inscription, '2026-11-21')) as date_inscription,
                   COUNT(t.id) as total_ecritures,
                   SUM(CASE WHEN t.created_at LIKE ? OR t.date_operation LIKE ? THEN 1 ELSE 0 END) as ecritures_jour,
                   MAX(COALESCE(t.created_at, t.date_operation)) as dernier_flux
            FROM entreprises e
            LEFT JOIN transactions t ON e.id = t.entreprise_id
            WHERE e.telephone_whatsapp IS NOT NULL AND e.telephone_whatsapp != ''
            GROUP BY e.telephone_whatsapp
        """, (f"{today_str}%", f"{today_str}%"))

        for r in cur.fetchall():
            tel = str(r[0]).strip()
            utilisateurs_map[tel] = {
                "telephone": tel,
                "nom_entreprise": r[1] or f"Commerce {tel[-4:]}",
                "date_inscription": r[2],
                "total_ecritures": r[3] or 0,
                "ecritures_jour": r[4] or 0,
                "dernier_flux": r[5],
                "statut_activite": "INACTIF",
                "statut_libelle": "Inactif (> 3j)"
            }
        conn.close()
    except Exception as e_sql:
        print(f"Info obtenir_liste_utilisateurs_createur SQLite: {e_sql}")

    # 2. Source Cloud Supabase (enrichissement des commerçants et des transactions)
    try:
        sp = get_supabase_client()
        if sp:
            res = sp.table("entreprises").select("id, nom_entreprise, telephone_whatsapp, date_inscription").execute()
            ent_by_id = {}
            for ent in res.data or []:
                ent_id = ent.get("id")
                tel = str(ent.get("telephone_whatsapp") or "").strip()
                if not tel:
                    continue
                ent_by_id[ent_id] = tel
                if tel not in utilisateurs_map:
                    utilisateurs_map[tel] = {
                        "telephone": tel,
                        "nom_entreprise": ent.get("nom_entreprise") or f"Commerce {tel[-4:]}",
                        "date_inscription": ent.get("date_inscription") or today_str,
                        "total_ecritures": 0,
                        "ecritures_jour": 0,
                        "dernier_flux": None,
                        "statut_activite": "INACTIF",
                        "statut_libelle": "Inactif (> 3j)"
                    }
                else:
                    nom_actuel = utilisateurs_map[tel].get("nom_entreprise", "")
                    if not nom_actuel or "Commerce" in nom_actuel:
                        utilisateurs_map[tel]["nom_entreprise"] = ent.get("nom_entreprise") or nom_actuel

            # Si SQLite local n'a pas les transactions (ex: nouveau déploiement Render), on lit Supabase
            total_ecritures_locales = sum(u["total_ecritures"] for u in utilisateurs_map.values())
            if total_ecritures_locales == 0 and ent_by_id:
                res_tx = sp.table("transactions").select("id, entreprise_id, montant_fcfa, created_at, date_operation").execute()
                for tx in res_tx.data or []:
                    e_id = tx.get("entreprise_id")
                    tel = ent_by_id.get(e_id)
                    if tel and tel in utilisateurs_map:
                        utilisateurs_map[tel]["total_ecritures"] += 1
                        d_op = str(tx.get("date_operation") or tx.get("created_at") or "")
                        if d_op.startswith(today_str):
                            utilisateurs_map[tel]["ecritures_jour"] += 1
                        if d_op and (not utilisateurs_map[tel]["dernier_flux"] or d_op > utilisateurs_map[tel]["dernier_flux"]):
                            utilisateurs_map[tel]["dernier_flux"] = d_op
        # 3. Enrichissement avec les abonnements Growth
        try:
            conn = get_sqlite_conn()
            cur = conn.cursor()
            cur.execute("""
                SELECT telephone, plan, montant_fcfa, date_paiement
                FROM abonnements_growth
                WHERE statut = 'PAYE'
                ORDER BY id DESC
            """)
            for row_abo in cur.fetchall():
                t_abo = str(row_abo[0]).strip()
                if t_abo in utilisateurs_map and not utilisateurs_map[t_abo].get("abonnement_paye"):
                    utilisateurs_map[t_abo]["abonnement_paye"] = True
                    utilisateurs_map[t_abo]["abonnement_plan"] = row_abo[1]
                    utilisateurs_map[t_abo]["abonnement_montant"] = float(row_abo[2] or 10000.0)
                    utilisateurs_map[t_abo]["abonnement_date"] = row_abo[3]
            conn.close()
        except Exception:
            pass
    except Exception as e_sp:
        print(f"Info obtenir_liste_utilisateurs_createur Supabase: {e_sp}")

    # 4. Calcul précis des statuts d'activité
    now = datetime.now()
    liste_triee = []
    for tel, u in utilisateurs_map.items():
        if "abonnement_paye" not in u:
            u["abonnement_paye"] = False
            u["abonnement_plan"] = "En attente"
            u["abonnement_montant"] = 0.0
        dernier = u.get("dernier_flux")
        ecritures_jour = u.get("ecritures_jour", 0)

        if ecritures_jour > 0:
            u["statut_activite"] = "ACTIF"
            u["statut_libelle"] = "Actif"
        elif dernier:
            try:
                dt = datetime.fromisoformat(str(dernier).replace("Z", "+00:00").split("+")[0])
                delta_heures = (now - dt).total_seconds() / 3600
                if delta_heures <= 36:
                    u["statut_activite"] = "ATTENTION"
                    u["statut_libelle"] = "Inactif (24h)"
                else:
                    u["statut_activite"] = "INACTIF"
                    u["statut_libelle"] = "Inactif (> 3j)"
            except Exception:
                u["statut_activite"] = "INACTIF"
                u["statut_libelle"] = "Inactif (> 3j)"
        else:
            u["statut_activite"] = "INACTIF"
            u["statut_libelle"] = "Jamais actif"

        liste_triee.append(u)

    # Trier : d'abord par nombre d'écritures total décroissant, puis par statut
    liste_triee.sort(key=lambda x: (-x["total_ecritures"], 0 if x["statut_activite"] != "ACTIF" else 1))
    return liste_triee


def obtenir_stats_globales_createur() -> dict:
    """Calcule tous les KPIs globaux pour le Cockpit Créateur / Fondateur de Growth."""
    utilisateurs = obtenir_liste_utilisateurs_createur()
    total_u = len(utilisateurs)
    actifs_jour = sum(1 for u in utilisateurs if u["statut_activite"] == "ACTIF")
    inactifs = sum(1 for u in utilisateurs if u["statut_activite"] != "ACTIF")

    total_tx = 0
    volume_total = 0.0

    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), COALESCE(SUM(montant_fcfa), 0) FROM transactions")
        row = cur.fetchone()
        if row:
            total_tx = row[0]
            volume_total = float(row[1] or 0.0)
        conn.close()
    except Exception as e:
        print(f"Info stats_globales SQLite: {e}")

    if total_tx == 0:
        try:
            sp = get_supabase_client()
            if sp:
                res_tx = sp.table("transactions").select("montant_fcfa").execute()
                if res_tx.data:
                    total_tx = len(res_tx.data)
                    volume_total = sum(float(r.get("montant_fcfa") or 0.0) for r in res_tx.data)
        except Exception as e_sptx:
            print(f"Info stats_globales Supabase tx: {e_sptx}")

    # Caisse Abonnements et Dépenses du Créateur (Trésorerie réelle de la plateforme Growth)
    caisse_abos = 0.0
    total_sorties = 0.0
    solde_caisse_net = 0.0
    abonnes_actifs_count = 0
    mrr_mensuel = 0.0
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("SELECT COALESCE(SUM(montant_fcfa), 0), COUNT(DISTINCT telephone) FROM abonnements_growth WHERE statut='PAYE'")
        r_caisse = cur.fetchone()
        if r_caisse:
            caisse_abos = float(r_caisse[0] or 0.0)
            abonnes_actifs_count = int(r_caisse[1] or 0)
            mrr_mensuel = caisse_abos

        # Total des sorties et dépenses de Growth (Pourquoi c'est sorti)
        cur.execute("SELECT COALESCE(SUM(montant_fcfa), 0) FROM depenses_createur_growth")
        r_dep = cur.fetchone()
        if r_dep:
            total_sorties = float(r_dep[0] or 0.0)

        solde_caisse_net = caisse_abos - total_sorties
        conn.close()
    except Exception as e_caisse:
        print(f"Info caisse_abos SQLite: {e_caisse}")

    stats_feedback = obtenir_stats_feedback()
    cas_amelioration = obtenir_backlog_amelioration_ia(limit=100)
    cas_a_ameliorer = sum(1 for c in cas_amelioration if c.get("statut") != "PERFECTIONNE")
    cas_perfectionnes = sum(1 for c in cas_amelioration if c.get("statut") == "PERFECTIONNE")

    return {
        "total_utilisateurs": total_u,
        "actifs_aujourdhui": actifs_jour,
        "inactifs_a_relancer": inactifs,
        "taux_activite_pct": round((actifs_jour / total_u * 100), 1) if total_u > 0 else 0.0,
        "total_transactions": total_tx,
        "volume_total_fcfa": volume_total,
        "caisse_abonnements_fcfa": solde_caisse_net,
        "total_entrees_abos_fcfa": caisse_abos,
        "total_sorties_depenses_fcfa": total_sorties,
        "solde_caisse_net_fcfa": solde_caisse_net,
        "abonnes_actifs_count": abonnes_actifs_count,
        "mrr_mensuel_fcfa": mrr_mensuel,
        "satisfaction_ia_pct": stats_feedback.get("satisfaction_pct", 100.0),
        "likes": stats_feedback.get("likes", 0),
        "dislikes": stats_feedback.get("dislikes", 0),
        "cas_a_ameliorer": cas_a_ameliorer,
        "cas_perfectionnes": cas_perfectionnes
    }


def obtenir_stats_caisse_abonnements() -> dict:
    """Retourne l'état complet de la caisse créateur : entrées abonnements, sorties dépenses et solde net."""
    total_encaisse = 0.0
    encaisse_wave = 0.0
    encaisse_om = 0.0
    encaisse_especes = 0.0
    total_abonnes = 0
    paiements = []

    total_sorties = 0.0
    sorties_wave = 0.0
    sorties_om = 0.0
    sorties_especes = 0.0
    depenses = []

    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        # 1. Entrées d'abonnements
        cur.execute("""
            SELECT id, telephone, nom_entreprise, plan, montant_fcfa, operateur, date_paiement, statut, reference
            FROM abonnements_growth
            ORDER BY id DESC
        """)
        for r in cur.fetchall():
            m = float(r[4] or 0.0)
            op = str(r[5] or "WAVE").upper()
            total_encaisse += m
            if "WAVE" in op:
                encaisse_wave += m
            elif "ORANGE" in op or "OM" in op:
                encaisse_om += m
            else:
                encaisse_especes += m
            paiements.append({
                "id": r[0],
                "telephone": r[1],
                "nom_entreprise": r[2] or f"Commerce {r[1][-4:]}",
                "plan": r[3],
                "montant_fcfa": m,
                "operateur": r[5],
                "date_paiement": r[6],
                "statut": r[7],
                "reference": r[8] or "--"
            })
        cur.execute("SELECT COUNT(DISTINCT telephone) FROM abonnements_growth WHERE statut='PAYE'")
        r_cnt = cur.fetchone()
        if r_cnt:
            total_abonnes = int(r_cnt[0] or 0)

        # 2. Sorties d'argent et dépenses du créateur (Pourquoi c'est sorti)
        cur.execute("""
            SELECT id, motif, categorie, montant_fcfa, source_paiement, beneficiaire, date_depense, justificatif_note
            FROM depenses_createur_growth
            ORDER BY id DESC
        """)
        for r in cur.fetchall():
            m = float(r[3] or 0.0)
            op = str(r[4] or "WAVE").upper()
            total_sorties += m
            if "WAVE" in op:
                sorties_wave += m
            elif "ORANGE" in op or "OM" in op:
                sorties_om += m
            else:
                sorties_especes += m
            depenses.append({
                "id": r[0],
                "motif": r[1],
                "categorie": r[2],
                "montant_fcfa": m,
                "source_paiement": r[4],
                "beneficiaire": r[5] or "--",
                "date_depense": r[6],
                "justificatif_note": r[7] or ""
            })

        conn.close()
    except Exception as e:
        print(f"Erreur obtenir_stats_caisse_abonnements: {e}")

    solde_net = total_encaisse - total_sorties

    return {
        "solde_net_fcfa": solde_net,
        "total_encaisse_fcfa": total_encaisse,
        "total_sorties_fcfa": total_sorties,
        "total_abonnes_actifs": total_abonnes,
        "encaisse_wave": encaisse_wave,
        "encaisse_om": encaisse_om,
        "encaisse_especes": encaisse_especes,
        "sorties_wave": sorties_wave,
        "sorties_om": sorties_om,
        "sorties_especes": sorties_especes,
        "paiements": paiements,
        "depenses": depenses
    }


_GENERIC_ABO_REFS = {"", "WEB_ABONNEMENT", "MOT_CLE_PAIEMENT"}
_payment_logger = logging.getLogger("growth.payments")


class WaveLeaseLostError(RuntimeError):
    """Levée lorsqu'un worker Wave a perdu la propriété de son bail (expiré ou repris)."""


class WaveRefMismatchError(RuntimeError):
    """Levée lorsqu'une référence Wave existe déjà avec un autre téléphone ou un autre montant."""


def normalize_sn_phone(raw_phone: str) -> str:
    """Normalisation canonique sénégalaise (identique à public.normalize_sn_phone en PostgreSQL)."""
    digits = re.sub(r"\D", "", str(raw_phone or "").strip())
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 9 and digits[:2] in ("70", "71", "75", "76", "77", "78", "33"):
        return "221" + digits
    return digits


def existe_wave_abo_applied_ref(tx_ref: str) -> bool:
    """Vérifie durablement en SQLite si une référence Wave spécifique a déjà produit une activation."""
    clean_ref = str(tx_ref or "").strip()
    if clean_ref in _GENERIC_ABO_REFS:
        return False
    conn = get_sqlite_conn()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS wave_abo_applied_refs ("
            "tx_ref TEXT PRIMARY KEY, phone TEXT NOT NULL, montant REAL NOT NULL DEFAULT 0.0, applied_at TEXT NOT NULL)"
        )
        row = conn.execute(
            "SELECT 1 FROM wave_abo_applied_refs WHERE tx_ref = ? LIMIT 1",
            (clean_ref,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def marquer_wave_abo_applied_ref(tx_ref: str, phone: str, montant: float = 0.0) -> None:
    """Enregistre durablement en SQLite qu'une référence Wave spécifique a crédité l'abonnement."""
    clean_ref = str(tx_ref or "").strip()
    if clean_ref in _GENERIC_ABO_REFS:
        return
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    conn = get_sqlite_conn()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS wave_abo_applied_refs ("
            "tx_ref TEXT PRIMARY KEY, phone TEXT NOT NULL, montant REAL NOT NULL DEFAULT 0.0, applied_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO wave_abo_applied_refs (tx_ref, phone, montant, applied_at) VALUES (?, ?, ?, ?)",
            (clean_ref, clean_p, float(montant or 0.0), datetime.utcnow().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()


def verifier_wave_abo_applied_ref_remote(
    sp,
    tx_ref: str,
    phone: str = "",
    montant_fcfa: Optional[float] = None,
    strict_errors: bool = False,
) -> Optional[str]:
    """Vérifie la table distante illimitée wave_abo_applied_refs dans Supabase (retourne 'ACTIF', None ou lève sur anomalie/erreur stricte)."""
    clean_ref = str(tx_ref or "").strip()
    if clean_ref in _GENERIC_ABO_REFS:
        return None
    if not sp:
        if strict_errors:
            raise RuntimeError(f"Client Supabase indisponible pour vérifier wave_abo_applied_refs (tx_ref={clean_ref})")
        return None
    clean_p = normalize_sn_phone(phone)
    try:
        res = sp.table("wave_abo_applied_refs").select("*").eq("tx_ref", clean_ref).limit(1).execute()
        rows = getattr(res, "data", None) or []
        if not rows:
            return None
        row = rows[0]
        r_phone = str(row.get("phone") or "").replace("+", "").replace(" ", "").strip()
        r_mnt = float(row.get("montant_fcfa") or 0.0)
        r_stat = str(row.get("status") or "").upper()
        if (clean_p and r_phone and r_phone != clean_p) or (montant_fcfa is not None and abs(r_mnt - float(montant_fcfa)) >= 0.01):
            raise WaveRefMismatchError(
                f"Anomalie référence Wave distante {clean_ref}: existant=(phone={r_phone}, mnt={r_mnt}) vs attendu=(phone={clean_p}, mnt={montant_fcfa})."
            )
        return r_stat or None
    except WaveRefMismatchError:
        raise
    except Exception as e:
        _payment_logger.warning("Lecture distante wave_abo_applied_refs indisponible (tx_ref=%s): %s", clean_ref, e)
        if strict_errors:
            raise
        return None


def enregistrer_wave_abo_applied_ref_remote(sp, tx_ref: str, phone: str, montant_fcfa: float, plan_id: str = "", worker_token: str = "") -> bool:
    """Enregistre durablement une référence Wave validée (ACTIF) dans public.wave_abo_applied_refs sur Supabase."""
    clean_ref = str(tx_ref or "").strip()
    if not sp or clean_ref in _GENERIC_ABO_REFS:
        return False
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    now_iso = datetime.utcnow().isoformat()
    res = sp.table("wave_abo_applied_refs").select("phone, montant_fcfa, status").eq("tx_ref", clean_ref).limit(1).execute()
    rows = getattr(res, "data", None) or []
    if rows:
        r0 = rows[0]
        r_phone = str(r0.get("phone") or "").replace("+", "").replace(" ", "").strip()
        r_mnt = float(r0.get("montant_fcfa") or 0.0)
        if (r_phone and r_phone != clean_p) or abs(r_mnt - float(montant_fcfa)) >= 0.01:
            raise RuntimeError(f"Conflit référence Wave distante {clean_ref}: {r_phone}/{r_mnt} != {clean_p}/{montant_fcfa}")
        if str(r0.get("status") or "").upper() == "ACTIF":
            return True
    sp.table("wave_abo_applied_refs").upsert({
        "tx_ref": clean_ref,
        "phone": clean_p,
        "montant_fcfa": float(montant_fcfa),
        "plan_id": str(plan_id or ""),
        "status": "ACTIF",
        "worker_token": str(worker_token or ""),
        "activation_done": 1,
        "financial_done": 1,
        "applied_at": now_iso,
        "updated_at": now_iso,
    }).execute()
    return True


def _is_production_env() -> bool:
    """Retourne True si l'environnement courant correspond à la Production (RENDER, production, prod)."""
    if (os.getenv("RENDER") or "").strip().lower() in ("1", "true", "yes"):
        return True
    g_env = (os.getenv("GROWTH_ENV") or "").strip().lower()
    e_env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    return g_env in ("production", "prod") or e_env in ("production", "prod")


def is_wave_sqlite_fallback_allowed() -> bool:
    """Interdit strictement le repli SQLite en production/Render même si WAVE_ALLOW_SQLITE_FALLBACK=1."""
    if _is_production_env():
        return False
    flag = (os.getenv("WAVE_ALLOW_SQLITE_FALLBACK") or "").strip().lower()
    if flag == "0":
        return False
    return True


def executer_wave_abonnement_rpc_remote(
    sp,
    tx_ref: str,
    phone: str,
    montant_fcfa: float,
    plan_id: str,
    plan_label: str,
    plan_sec: int,
    worker_token: str,
    lease_seconds: int = 60,
) -> Dict[str, Any]:
    """Exécute la RPC PostgreSQL atomique process_wave_abonnement_tx sans repli dangereux sur timeout/erreur réseau."""
    if not sp or not hasattr(sp, "rpc"):
        return {"status": "rpc_not_deployed"} if is_wave_sqlite_fallback_allowed() else {"status": "rpc_unavailable"}
    try:
        res = sp.rpc("process_wave_abonnement_tx", {
            "p_tx_ref": str(tx_ref),
            "p_phone": str(phone),
            "p_montant": float(montant_fcfa),
            "p_plan_id": str(plan_id or ""),
            "p_plan_label": str(plan_label or "Starter"),
            "p_plan_sec": int(plan_sec),
            "p_worker_token": str(worker_token),
            "p_lease_seconds": int(lease_seconds),
        }).execute()
        data = getattr(res, "data", None)
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict) and data.get("status"):
            return data
        return {"status": "rpc_transient_error", "reason": "empty_rpc_response"}
    except Exception as e:
        msg = str(e).lower()
        if (
            "pgrst202" in msg
            or "could not find the function" in msg
            or ("process_wave_abonnement_tx" in msg and "does not exist" in msg)
            or "attributeerror" in msg
        ):
            if is_wave_sqlite_fallback_allowed():
                return {"status": "rpc_not_deployed"}
            _payment_logger.error("RPC process_wave_abonnement_tx absente en production (repli SQLite bloqué, tx_ref=%s)", tx_ref)
            return {"status": "rpc_unavailable", "reason": "rpc_not_deployed_in_production"}

        if any(k in msg for k in ("42501", "permission denied", "unauthorized", "forbidden", "invalid api key", "401", "403")):
            _payment_logger.error("Erreur permission/config RPC Wave (tx_ref=%s): %s", tx_ref, type(e).__name__)
            return {"status": "rpc_permission_error", "reason": "permission_or_config_error"}

        if "entreprise_not_found" in msg:
            _payment_logger.error("Entreprise introuvable dans RPC Wave (tx_ref=%s, phone=%s)", tx_ref, phone)
            return {"status": "rpc_business_error", "reason": "entreprise_not_found"}

        # Timeout ou erreur réseau ambiguë : ne JAMAIS créditer localement, vérifier la preuve distante !
        _payment_logger.warning("Erreur ambiguë/timeout RPC Wave (tx_ref=%s, type=%s) -> vérification état distant", tx_ref, type(e).__name__)
        try:
            rem_stat = verifier_wave_abo_applied_ref_remote(sp, tx_ref, phone, montant_fcfa)
            if rem_stat == "ACTIF":
                return {"status": "already_processed", "tx_ref": tx_ref}
            if rem_stat == "EN_COURS":
                return {"status": "already_processing", "tx_ref": tx_ref}
        except WaveRefMismatchError:
            return {"status": "conflict_mismatch", "tx_ref": tx_ref}
        except Exception:
            pass
        return {"status": "rpc_transient_error", "reason": "ambiguous_network_or_timeout"}


def _utc_now() -> datetime:
    """Retourne l'instant courant en UTC explicite (timezone-aware)."""
    return datetime.now(timezone.utc)


def _parse_utc_dt(val: Any) -> Optional[datetime]:
    """Parse un horodatage ISO (naïf ou tz-aware) en datetime UTC timezone-aware."""
    if not val:
        return None
    dt = datetime.fromisoformat(str(val).strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _ensure_wave_recon_table(conn) -> None:
    """Garantit la présence et le schéma à jour de wave_abo_reconciliation_queue en SQLite."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS wave_abo_reconciliation_queue ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, tx_ref TEXT NOT NULL UNIQUE, phone TEXT NOT NULL, "
        "montant_fcfa REAL NOT NULL, plan_label TEXT NOT NULL DEFAULT 'Starter', payload_json TEXT NOT NULL DEFAULT '{}', "
        "status TEXT NOT NULL DEFAULT 'PENDING', attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, "
        "next_retry_at TEXT, remote_close_pending INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    for _ddl in (
        "ALTER TABLE wave_abo_reconciliation_queue ADD COLUMN next_retry_at TEXT",
        "ALTER TABLE wave_abo_reconciliation_queue ADD COLUMN remote_close_pending INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            conn.execute(_ddl)
        except sqlite3.OperationalError:
            pass


def _is_permanent_wave_recon_error(exc: Exception) -> bool:
    """Détecte les erreurs non transitoires qui ne doivent pas être retentées indéfiniment."""
    if isinstance(exc, (WaveRefMismatchError, ValueError, json.JSONDecodeError)):
        return True
    msg = str(exc or "").lower()
    return any(tok in msg for tok in ("conflict_mismatch", "invalid_", "400", "409", "422", "22p02", "23505"))


def enregistrer_wave_reconciliation_pending(
    tx_ref: str,
    phone: str,
    montant_fcfa: float,
    plan_label: str,
    payload: Dict[str, Any],
    error_msg: str = "",
    sp=None,
) -> None:
    """Enregistre durablement une opération Wave en attente de réconciliation Supabase (SQLite + Supabase si joignable)."""
    clean_ref = str(tx_ref or "").strip()
    if clean_ref in _GENERIC_ABO_REFS:
        return
    clean_p = str(phone).replace("+", "").replace(" ", "").strip()
    now_iso = _utc_now().isoformat()
    payload_str = json.dumps(payload or {}, ensure_ascii=False, default=str)
    sqlite_ok = False
    remote_ok = False

    try:
        conn = get_sqlite_conn()
        try:
            _ensure_wave_recon_table(conn)
            conn.execute(
                "INSERT INTO wave_abo_reconciliation_queue (tx_ref, phone, montant_fcfa, plan_label, payload_json, status, attempts, last_error, next_retry_at, remote_close_pending, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 'PENDING', 0, ?, ?, 0, ?, ?) "
                "ON CONFLICT(tx_ref) DO UPDATE SET status='PENDING', payload_json=excluded.payload_json, last_error=excluded.last_error, next_retry_at=excluded.next_retry_at, remote_close_pending=0, updated_at=excluded.updated_at",
                (clean_ref, clean_p, float(montant_fcfa), str(plan_label or "Starter"), payload_str, str(error_msg or ""), now_iso, now_iso, now_iso),
            )
            conn.commit()
            sqlite_ok = True
        finally:
            conn.close()
    except Exception as e_sq:
        _payment_logger.warning("Écriture SQLite file réconciliation Wave impossible (tx_ref=%s): %s", clean_ref, e_sq)

    if sp is not None:
        try:
            sp.table("wave_abo_reconciliation_queue").upsert({
                "tx_ref": clean_ref,
                "phone": clean_p,
                "montant_fcfa": float(montant_fcfa),
                "plan_label": str(plan_label or "Starter"),
                "payload": payload or {},
                "status": "PENDING",
                "last_error": str(error_msg or ""),
                "next_retry_at": now_iso,
                "updated_at": now_iso,
            }).execute()
            remote_ok = True
        except Exception as e_rem:
            _payment_logger.warning("Écriture distante file réconciliation Wave impossible (tx_ref=%s): %s", clean_ref, e_rem)

    if not sqlite_ok and not remote_ok:
        raise RuntimeError(f"Échec persistance file de réconciliation Wave pour {clean_ref} (SQLite et Supabase indisponibles)")
    _wake_sync_worker()


_WAVE_RECON_LOCK = threading.Lock()


def claim_wave_abo_reconciliation_tasks_remote(
    sp,
    worker_id: str,
    limit: int = 25,
    lock_seconds: int = 120,
) -> Optional[List[Dict[str, Any]]]:
    """Revendique atomiquement les tâches PENDING via RPC PostgreSQL (fail-closed en Production sur PGRST202)."""
    if not sp or not hasattr(sp, "rpc"):
        if _is_production_env():
            _payment_logger.critical("CRITIQUE Production: client Supabase ou RPC indisponible pour claim_wave_abo_reconciliation_tasks.")
            raise RuntimeError("RPC claim_wave_abo_reconciliation_tasks indisponible en Production (fail-closed)")
        return None
    try:
        res = sp.rpc("claim_wave_abo_reconciliation_tasks", {
            "p_worker_id": str(worker_id),
            "p_limit": int(limit),
            "p_lock_seconds": int(lock_seconds),
        }).execute()
        data = getattr(res, "data", None)
        if isinstance(data, dict) and data.get("status") == "rpc_not_deployed":
            if _is_production_env():
                _payment_logger.critical("CRITIQUE Production: RPC claim_wave_abo_reconciliation_tasks absente (rpc_not_deployed) — repli sans verrou interdit.")
                raise RuntimeError("RPC claim_wave_abo_reconciliation_tasks non déployée en Production (fail-closed)")
            if (os.getenv("GROWTH_ENV") or "").strip().lower() == "staging":
                _payment_logger.warning("STAGING: RPC claim_wave_abo_reconciliation_tasks absente — repli mono-instance non validé pour le verrouillage distribué.")
            return None
        return list(data) if isinstance(data, list) else []
    except Exception as e:
        msg = str(e or "").lower()
        if any(k in msg for k in ("42501", "permission denied", "unauthorized", "forbidden", "401", "403")):
            _payment_logger.error("Erreur permission RPC claim_wave_abo_reconciliation_tasks: %s", e)
            raise
        if any(k in msg for k in ("pgrst202", "could not find the function", "does not exist", "404")):
            if _is_production_env():
                _payment_logger.critical("CRITIQUE Production: RPC claim_wave_abo_reconciliation_tasks absente (PGRST202) — repli sans verrou interdit.")
                raise RuntimeError("RPC claim_wave_abo_reconciliation_tasks absente en Production (fail-closed)") from e
            if (os.getenv("GROWTH_ENV") or "").strip().lower() == "staging":
                _payment_logger.warning("STAGING: RPC claim_wave_abo_reconciliation_tasks absente (PGRST202) — repli mono-instance non validé pour le verrouillage distribué.")
            return None
        _payment_logger.warning("Erreur RPC claim_wave_abo_reconciliation_tasks: %s", e)
        raise


def renew_wave_abo_reconciliation_lease_remote(
    sp,
    tx_ref: str,
    worker_id: str,
    lock_token: str,
    lock_seconds: int = 120,
) -> bool:
    """Renouvelle le bail distribué d'une tâche en cours si le fencing token est toujours valide."""
    if not sp or not hasattr(sp, "rpc"):
        return False
    res = sp.rpc("renew_wave_abo_reconciliation_lease", {
        "p_tx_ref": str(tx_ref),
        "p_worker_id": str(worker_id),
        "p_lock_token": str(lock_token),
        "p_lock_seconds": int(lock_seconds),
    }).execute()
    data = getattr(res, "data", None)
    if isinstance(data, list):
        data = data[0] if data else {}
    return isinstance(data, dict) and data.get("status") == "renewed"


def _run_with_periodic_lease_renewal(
    sp,
    tx_ref: str,
    worker_id: str,
    lock_token: str,
    lease_seconds: int,
    work_fn,
) -> None:
    """Exécute work_fn en renouvelant périodiquement le bail si l'opération dépasse 40% de lease_seconds."""
    stop_evt = threading.Event()
    renew_failed = {"lost": False, "err": None}
    interval_sec = max(0.25, float(lease_seconds) * 0.4)

    def _keeper():
        while not stop_evt.wait(timeout=interval_sec):
            try:
                ok = renew_wave_abo_reconciliation_lease_remote(
                    sp, tx_ref, worker_id, lock_token, lock_seconds=lease_seconds,
                )
                if not ok:
                    renew_failed["lost"] = True
                    break
            except Exception as e_ren:
                renew_failed["err"] = e_ren
                break

    keeper_thread = threading.Thread(target=_keeper, daemon=True)
    keeper_thread.start()
    try:
        work_fn()
    finally:
        stop_evt.set()
        keeper_thread.join(timeout=1.0)

    if renew_failed["lost"]:
        raise WaveLeaseLostError(f"Bail réconciliation Wave perdu pendant traitement long (tx_ref={tx_ref})")
    if renew_failed["err"] is not None:
        raise renew_failed["err"]


def complete_wave_abo_reconciliation_task_remote(
    sp,
    tx_ref: str,
    worker_id: str,
    lock_token: str,
    new_status: str,
    last_error: Optional[str] = None,
    next_retry_at: Optional[str] = None,
) -> str:
    """Clôture ou replanifie atomiquement une tâche avec vérification du fencing token et libération du verrou."""
    if not sp or not hasattr(sp, "rpc"):
        return "rpc_not_deployed"
    res = sp.rpc("complete_wave_abo_reconciliation_task", {
        "p_tx_ref": str(tx_ref),
        "p_worker_id": str(worker_id),
        "p_lock_token": str(lock_token),
        "p_new_status": str(new_status),
        "p_last_error": last_error,
        "p_next_retry_at": next_retry_at,
    }).execute()
    data = getattr(res, "data", None)
    if isinstance(data, list):
        data = data[0] if data else {}
    if isinstance(data, dict) and data.get("status") == "updated":
        return "updated"
    return "lease_lost"


def _fetch_remote_pending_wave_tasks(sp) -> List[Dict[str, Any]]:
    """Lit de façon déterministe et paginée toutes les tâches PENDING distantes sans dépendre de la limite 1000."""
    collected: List[Dict[str, Any]] = []
    seen_refs = set()
    page_size = 500
    offset = 0
    while True:
        q = sp.table("wave_abo_reconciliation_queue").select("*").eq("status", "PENDING")
        use_pagination = hasattr(q, "order") and hasattr(q, "range")
        if use_pagination:
            res = q.order("id", desc=False).range(offset, offset + page_size - 1).execute()
        else:
            res = q.execute()
        rows = getattr(res, "data", None) or []
        for rr in rows:
            t_ref = str(rr.get("tx_ref") or "").strip()
            if not t_ref or t_ref in seen_refs:
                continue
            seen_refs.add(t_ref)
            collected.append(rr)
        if not use_pagination or len(rows) < page_size:
            break
        offset += page_size
    return collected


def _retry_pending_remote_closures(sp) -> int:
    """Retente uniquement la clôture distante DONE/FAILED sans réexécuter les opérations métier."""
    closed_cnt = 0
    rows = []
    try:
        conn = get_sqlite_conn()
        try:
            _ensure_wave_recon_table(conn)
            rows = conn.execute(
                "SELECT tx_ref, phone, montant_fcfa, plan_label, status, attempts, last_error, next_retry_at "
                "FROM wave_abo_reconciliation_queue WHERE remote_close_pending = 1 AND status IN ('DONE', 'FAILED') ORDER BY id ASC"
            ).fetchall()
        finally:
            conn.close()
    except Exception as e_sq:
        _payment_logger.warning("Lecture SQLite clôtures distantes en attente impossible: %s", e_sq)
        return 0

    for r in rows:
        tx_ref, phone, mnt, plan_label, st_val, attempts, last_err, next_retry = (
            str(r[0]), str(r[1]), float(r[2]), str(r[3] or "Starter"),
            str(r[4]), int(r[5] or 0), r[6], r[7],
        )
        now_iso = _utc_now().isoformat()
        retry_ts = str(next_retry or now_iso)
        try:
            sp.table("wave_abo_reconciliation_queue").upsert({
                "tx_ref": tx_ref,
                "phone": phone,
                "montant_fcfa": mnt,
                "plan_label": plan_label,
                "status": st_val,
                "attempts": attempts,
                "last_error": last_err,
                "next_retry_at": retry_ts,
                "updated_at": now_iso,
            }).execute()
            c_up = get_sqlite_conn()
            try:
                c_up.execute(
                    "UPDATE wave_abo_reconciliation_queue SET remote_close_pending = 0, updated_at = ? WHERE tx_ref = ?",
                    (now_iso, tx_ref),
                )
                c_up.commit()
            finally:
                c_up.close()
            closed_cnt += 1
        except Exception as e_rem:
            _payment_logger.warning("Échec nouvelle tentative clôture distante Wave (tx_ref=%s, status=%s): %s", tx_ref, st_val, e_rem)
    return closed_cnt


def reconcilier_wave_abo_queue(
    sp,
    sync_onboarding_cb=None,
    respect_backoff: bool = False,
    worker_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Rejoue de façon idempotente la file wave_abo_reconciliation_queue sans double crédit ni doublon financier."""
    if not sp:
        return {"done": 0, "failed": 0}
    if not _WAVE_RECON_LOCK.acquire(blocking=False):
        return {"done": 0, "failed": 0, "skipped_concurrent": True}
    done_cnt = 0
    failed_cnt = 0
    skipped_backoff = 0
    lease_lost_cnt = 0
    eff_worker_id = str(worker_id or f"growth-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    try:
        try:
            recon_lease_sec = max(1, int(os.getenv("WAVE_RECON_LEASE_SECONDS") or 120))
        except (ValueError, TypeError):
            recon_lease_sec = 120
        try:
            recon_batch_limit = max(1, min(50, int(os.getenv("WAVE_RECON_BATCH_LIMIT") or 25)))
        except (ValueError, TypeError):
            recon_batch_limit = 25

        # 1. Retenter d'abord les clôtures distantes DONE/FAILED en attente sans réexécuter le métier
        _retry_pending_remote_closures(sp)

        now_dt = _utc_now()
        tasks_by_ref: Dict[str, Dict[str, Any]] = {}
        claimed_remote_rows: Optional[List[Dict[str, Any]]] = None
        try:
            claimed_remote_rows = claim_wave_abo_reconciliation_tasks_remote(
                sp, eff_worker_id, limit=recon_batch_limit, lock_seconds=recon_lease_sec,
            )
        except Exception as e_claim:
            _payment_logger.error("Revendication distribuée Wave impossible (fail-closed): %s", e_claim)
            return {"done": 0, "failed": 0, "skipped_backoff": 0, "claim_error": True}

        if claimed_remote_rows is not None:
            for rr in claimed_remote_rows:
                t_ref = str(rr.get("tx_ref") or "").strip()
                if not t_ref:
                    continue
                tasks_by_ref[t_ref] = {
                    "tx_ref": t_ref,
                    "phone": str(rr.get("phone") or ""),
                    "montant_fcfa": float(rr.get("montant_fcfa") or 0.0),
                    "plan_label": str(rr.get("plan_label") or "Starter"),
                    "payload": rr.get("payload") or {},
                    "attempts": int(rr.get("attempts") or 1),
                    "next_retry_at": rr.get("next_retry_at"),
                    "lock_token": rr.get("lock_token"),
                    "remote_claimed": True,
                }

        try:
            conn = get_sqlite_conn()
            try:
                _ensure_wave_recon_table(conn)
                rows = conn.execute(
                    "SELECT tx_ref, phone, montant_fcfa, plan_label, payload_json, attempts, next_retry_at "
                    "FROM wave_abo_reconciliation_queue WHERE status = 'PENDING' ORDER BY id ASC"
                ).fetchall()
                for r in rows:
                    t_ref_loc = str(r[0])
                    if t_ref_loc in tasks_by_ref:
                        continue
                    tasks_by_ref[t_ref_loc] = {
                        "tx_ref": t_ref_loc,
                        "phone": str(r[1]),
                        "montant_fcfa": float(r[2]),
                        "plan_label": str(r[3] or "Starter"),
                        "payload": r[4],
                        "attempts": int(r[5] or 0),
                        "next_retry_at": r[6],
                        "lock_token": None,
                        "remote_claimed": False,
                    }
            finally:
                conn.close()
        except Exception as e_sq_read:
            _payment_logger.warning("Lecture SQLite file réconciliation Wave impossible: %s", e_sq_read)

        if claimed_remote_rows is None:
            try:
                for rr in _fetch_remote_pending_wave_tasks(sp):
                    t_ref = str(rr.get("tx_ref") or "").strip()
                    if not t_ref or t_ref in tasks_by_ref:
                        continue
                    tasks_by_ref[t_ref] = {
                        "tx_ref": t_ref,
                        "phone": str(rr.get("phone") or ""),
                        "montant_fcfa": float(rr.get("montant_fcfa") or 0.0),
                        "plan_label": str(rr.get("plan_label") or "Starter"),
                        "payload": rr.get("payload") or {},
                        "attempts": int(rr.get("attempts") or 0),
                        "next_retry_at": rr.get("next_retry_at"),
                        "lock_token": None,
                        "remote_claimed": False,
                    }
            except Exception as e_rem_read:
                _payment_logger.warning("Lecture distante file réconciliation Wave impossible: %s", e_rem_read)

        try:
            max_attempts = max(1, int(os.getenv("WAVE_RECON_MAX_ATTEMPTS") or 10))
        except (ValueError, TypeError):
            max_attempts = 10
        try:
            base_backoff = max(1, int(os.getenv("WAVE_RECON_BACKOFF_BASE_SECONDS") or 15))
        except (ValueError, TypeError):
            base_backoff = 15

        for task in tasks_by_ref.values():
            tx_ref = task["tx_ref"]
            phone = task["phone"]
            mnt = task["montant_fcfa"]
            plan_label = task["plan_label"]
            raw_payload = task["payload"]
            attempts = task["attempts"]
            next_retry_at = task.get("next_retry_at")
            lock_token = task.get("lock_token")
            remote_claimed = bool(task.get("remote_claimed"))

            if not remote_claimed and respect_backoff and next_retry_at:
                try:
                    nr_dt = _parse_utc_dt(next_retry_at)
                    if nr_dt is not None and nr_dt > now_dt:
                        skipped_backoff += 1
                        continue
                except Exception:
                    pass

            step_now = _utc_now()
            step_now_iso = step_now.isoformat()

            # Renouvellement obligatoire du bail avant traitement si la tâche est revendiquée à distance
            if remote_claimed and lock_token:
                try:
                    still_valid = renew_wave_abo_reconciliation_lease_remote(
                        sp, tx_ref, eff_worker_id, lock_token, lock_seconds=recon_lease_sec,
                    )
                except Exception as e_ren_pre:
                    failed_cnt += 1
                    _payment_logger.error("Erreur renouvellement bail avant traitement Wave (tx_ref=%s, worker=%s): %s", tx_ref, eff_worker_id, e_ren_pre)
                    continue
                if not still_valid:
                    lease_lost_cnt += 1
                    _payment_logger.warning("Bail réconciliation Wave expiré ou remplacé avant traitement (tx_ref=%s, worker=%s)", tx_ref, eff_worker_id)
                    continue

            try:
                if isinstance(raw_payload, str):
                    payload = json.loads(raw_payload or "{}")
                elif isinstance(raw_payload, dict):
                    payload = raw_payload
                else:
                    payload = {}

                def _execute_recon_work():
                    if payload:
                        already_applied = False
                        ent_r = None
                        don: Dict[str, Any] = {}
                        rem_refs: List[str] = []
                        if sync_onboarding_cb is None:
                            res_ent = sp.table("entreprises").select("id, donnees_onboarding").ilike("telephone_whatsapp", f"%{phone[-9:] if len(phone) >= 9 else phone}%").limit(1).execute()
                            ent_rows = getattr(res_ent, "data", None) or []
                            if ent_rows:
                                ent_r = ent_rows[0]
                                don = ent_r.get("donnees_onboarding") or {}
                                if isinstance(don, str):
                                    don = json.loads(don)
                                rem_refs = [str(x) for x in (don.get("wave_tx_refs_applied") or []) if x]
                                last_rem_ref = str(don.get("last_wave_tx_ref") or "").strip()
                                already_applied = (tx_ref in rem_refs) or (last_rem_ref == tx_ref)

                        if not already_applied:
                            rem_ref_status = verifier_wave_abo_applied_ref_remote(sp, tx_ref, phone, mnt, strict_errors=True)
                            if rem_ref_status == "ACTIF":
                                already_applied = True

                        if already_applied:
                            if ent_r is not None and don.get("supabase_sync_pending"):
                                don_merged = dict(don)
                                don_merged["supabase_sync_pending"] = False
                                sp.table("entreprises").update({"donnees_onboarding": don_merged}).eq("id", ent_r["id"]).execute()
                        elif sync_onboarding_cb is not None:
                            sync_onboarding_cb(phone, payload)
                        elif ent_r is not None:
                            don_merged = dict(don)
                            loc_refs = [str(x) for x in (payload.get("wave_tx_refs_applied") or []) if x]
                            for k_p, v_p in payload.items():
                                don_merged[k_p] = v_p
                            don_merged["wave_tx_refs_applied"] = list(dict.fromkeys(rem_refs + loc_refs + [tx_ref]))[-50:]
                            don_merged["supabase_sync_pending"] = False
                            sp.table("entreprises").update({"donnees_onboarding": don_merged}).eq("id", ent_r["id"]).execute()

                    sp.table("abonnements_growth_remote").upsert({
                        "tx_ref": tx_ref,
                        "phone": phone,
                        "plan": plan_label,
                        "montant_fcfa": mnt,
                        "operateur": "WAVE",
                        "statut": "PAYE",
                    }).execute()

                    enregistrer_wave_abo_applied_ref_remote(sp, tx_ref, phone, mnt, plan_id=plan_label)

                if remote_claimed and lock_token:
                    _run_with_periodic_lease_renewal(
                        sp, tx_ref, eff_worker_id, lock_token, recon_lease_sec, _execute_recon_work,
                    )
                else:
                    _execute_recon_work()

                done_attempts = attempts if remote_claimed else (attempts + 1)
                remote_closed = False
                if remote_claimed and lock_token:
                    try:
                        c_res = complete_wave_abo_reconciliation_task_remote(
                            sp, tx_ref, eff_worker_id, lock_token, "DONE", None, step_now_iso,
                        )
                        if c_res == "lease_lost":
                            lease_lost_cnt += 1
                            _payment_logger.warning("Bail réconciliation Wave perdu à la clôture DONE (tx_ref=%s, worker=%s)", tx_ref, eff_worker_id)
                            continue
                        remote_closed = True
                    except Exception as e_rem_done:
                        _payment_logger.warning("Échec clôture distante fençée DONE Wave (tx_ref=%s): %s", tx_ref, e_rem_done)
                else:
                    try:
                        sp.table("wave_abo_reconciliation_queue").upsert({
                            "tx_ref": tx_ref, "phone": phone, "montant_fcfa": mnt, "plan_label": plan_label,
                            "status": "DONE", "attempts": done_attempts, "last_error": None, "next_retry_at": step_now_iso, "updated_at": step_now_iso,
                        }).execute()
                        remote_closed = True
                    except Exception as e_rem_done:
                        _payment_logger.warning("Échec clôture distante DONE Wave (tx_ref=%s): %s", tx_ref, e_rem_done)

                try:
                    c_ok = get_sqlite_conn()
                    try:
                        _ensure_wave_recon_table(c_ok)
                        c_ok.execute(
                            "UPDATE wave_abo_reconciliation_queue SET status = 'DONE', attempts = ?, last_error = NULL, next_retry_at = ?, remote_close_pending = ?, updated_at = ? WHERE tx_ref = ?",
                            (done_attempts, step_now_iso, 0 if remote_closed else 1, step_now_iso, tx_ref),
                        )
                        c_ok.commit()
                    finally:
                        c_ok.close()
                except Exception as e_sq_ok:
                    _payment_logger.warning("Mise à jour DONE SQLite impossible (tx_ref=%s): %s", tx_ref, e_sq_ok)
                done_cnt += 1
            except WaveLeaseLostError as e_lost:
                lease_lost_cnt += 1
                _payment_logger.warning("Traitement abandonné — bail perdu (tx_ref=%s, worker=%s): %s", tx_ref, eff_worker_id, e_lost)
                continue
            except Exception as e_rec:
                failed_cnt += 1
                new_attempts = attempts if remote_claimed else (attempts + 1)
                is_perm = _is_permanent_wave_recon_error(e_rec) or new_attempts >= max_attempts
                new_status = "FAILED" if is_perm else "PENDING"
                if is_perm:
                    next_retry_iso = step_now_iso
                else:
                    exp_pow = max(0, new_attempts - 1)
                    delay_sec = min(3600, base_backoff * (2 ** min(exp_pow, 8)))
                    next_retry_iso = (step_now + timedelta(seconds=delay_sec)).isoformat()
                _payment_logger.error(
                    "Échec réconciliation Wave (tx_ref=%s, tentative=%s, status=%s): %s",
                    tx_ref, new_attempts, new_status, e_rec,
                )

                remote_err_saved = False
                if remote_claimed and lock_token:
                    try:
                        c_err_res = complete_wave_abo_reconciliation_task_remote(
                            sp, tx_ref, eff_worker_id, lock_token, new_status, str(e_rec), next_retry_iso,
                        )
                        if c_err_res == "lease_lost":
                            lease_lost_cnt += 1
                            _payment_logger.warning("Bail réconciliation Wave perdu à la mise à jour %s (tx_ref=%s, worker=%s)", new_status, tx_ref, eff_worker_id)
                        else:
                            remote_err_saved = True
                    except Exception as e_rem_err:
                        _payment_logger.warning("Échec mise à jour distante fençée %s Wave (tx_ref=%s): %s", new_status, tx_ref, e_rem_err)
                else:
                    try:
                        sp.table("wave_abo_reconciliation_queue").upsert({
                            "tx_ref": tx_ref, "phone": phone, "montant_fcfa": mnt, "plan_label": plan_label,
                            "status": new_status, "attempts": new_attempts, "last_error": str(e_rec),
                            "next_retry_at": next_retry_iso, "updated_at": step_now_iso,
                        }).execute()
                        remote_err_saved = True
                    except Exception as e_rem_err:
                        _payment_logger.warning("Échec mise à jour distante %s Wave (tx_ref=%s): %s", new_status, tx_ref, e_rem_err)

                rem_close_flag = 1 if (is_perm and not remote_err_saved) else 0
                try:
                    c_err = get_sqlite_conn()
                    try:
                        _ensure_wave_recon_table(c_err)
                        c_err.execute(
                            "UPDATE wave_abo_reconciliation_queue SET status = ?, attempts = ?, last_error = ?, next_retry_at = ?, remote_close_pending = ?, updated_at = ? WHERE tx_ref = ?",
                            (new_status, new_attempts, str(e_rec), next_retry_iso, rem_close_flag, step_now_iso, tx_ref),
                        )
                        c_err.commit()
                    finally:
                        c_err.close()
                except Exception as e_sq_err:
                    _payment_logger.warning("Mise à jour échec SQLite impossible (tx_ref=%s): %s", tx_ref, e_sq_err)
        return {"done": done_cnt, "failed": failed_cnt, "skipped_backoff": skipped_backoff, "lease_lost": lease_lost_cnt}
    finally:
        _WAVE_RECON_LOCK.release()


def existe_paiement_abonnement_reference(reference: str, phone: str = "", montant_fcfa: Optional[float] = None) -> bool:
    """Vérifie si une référence de transaction spécifique est déjà enregistrée de façon cohérente dans abonnements_growth."""
    clean_ref = str(reference or "").strip()
    if clean_ref in _GENERIC_ABO_REFS:
        return False
    clean_p = normalize_sn_phone(phone)
    conn = get_sqlite_conn()
    try:
        row = conn.execute(
            "SELECT telephone, montant_fcfa, statut FROM abonnements_growth WHERE reference = ? LIMIT 1",
            (clean_ref,),
        ).fetchone()
        if not row:
            return False
        if str(row[2] or "").upper() != "PAYE":
            return False
        if clean_p and str(row[0] or "").replace("+", "").replace(" ", "").strip() != clean_p:
            return False
        if montant_fcfa is not None and abs(float(row[1] or 0.0) - float(montant_fcfa)) >= 0.01:
            return False
        return True
    finally:
        conn.close()


def enregistrer_paiement_abonnement(telephone: str, nom_entreprise: str = "", plan: str = "Starter", montant_fcfa: float = 10000.0, operateur: str = "WAVE", reference: str = "", strict: bool = False, lease_guard_tx: Optional[Tuple[str, str]] = None) -> dict:
    """Enregistre un encaissement d'abonnement dans la caisse du créateur avec fencing et idempotence sur référence."""
    clean_p = normalize_sn_phone(telephone)
    clean_ref = str(reference or "").strip()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = None
    try:
        conn = get_sqlite_conn()
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        if lease_guard_tx is not None:
            g_ref, g_tok = lease_guard_tx
            owner_row = cur.execute(
                "SELECT 1 FROM wave_abo_refs_used WHERE tx_ref = ? AND statut = 'EN_COURS' AND worker_token = ? LIMIT 1",
                (g_ref, g_tok),
            ).fetchone()
            if not owner_row:
                conn.rollback()
                raise WaveLeaseLostError(f"Bail Wave perdu avant écriture financière (tx_ref={g_ref}).")
        if clean_ref not in _GENERIC_ABO_REFS:
            existing = cur.execute(
                "SELECT id, telephone, montant_fcfa, statut FROM abonnements_growth WHERE reference = ? LIMIT 1",
                (clean_ref,),
            ).fetchone()
            if existing:
                ex_id, ex_phone, ex_mnt, ex_statut = existing[0], str(existing[1] or ""), float(existing[2] or 0.0), str(existing[3] or "").upper()
                if ex_statut != "PAYE" or (clean_p and ex_phone != clean_p) or abs(ex_mnt - float(montant_fcfa)) >= 0.01:
                    raise RuntimeError(
                        f"Incohérence financière pour référence {clean_ref}: existant=(phone={ex_phone}, mnt={ex_mnt}, statut={ex_statut}) vs attendu=(phone={clean_p}, mnt={float(montant_fcfa)})."
                    )
                conn.commit()
                return {
                    "status": "already_exists",
                    "id": ex_id,
                    "message": f"Référence {clean_ref} déjà enregistrée dans abonnements_growth.",
                }
        cur.execute("""
            INSERT INTO abonnements_growth (telephone, nom_entreprise, plan, montant_fcfa, operateur, date_paiement, statut, reference)
            VALUES (?, ?, ?, ?, ?, ?, 'PAYE', ?)
        """, (clean_p, nom_entreprise, plan, float(montant_fcfa), operateur.upper(), now_str, clean_ref))
        row_id = cur.lastrowid
        conn.commit()
        return {"status": "success", "id": row_id, "message": f"Abonnement {plan} de {_fmt_fcfa(montant_fcfa)} FCFA encaissé avec succès."}
    except Exception as e:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        _payment_logger.error("Erreur enregistrer_paiement_abonnement (phone=%s, ref=%s): %s", clean_p, clean_ref, e, exc_info=True)
        if strict or isinstance(e, WaveLeaseLostError):
            raise
        return {"status": "error", "message": str(e)}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def enregistrer_depense_createur(motif: str, montant_fcfa: float, categorie: str = "RETRAIT_FONDATEUR", source_paiement: str = "WAVE", beneficiaire: str = "", justificatif_note: str = "") -> dict:
    """
    Enregistre une sortie d'argent de l'entreprise Growth avec motif obligatoire (Pourquoi c'est sorti).
    Catégories : RETRAIT_FONDATEUR, SERVEURS_CLOUD, API_IA, TELECOMS, MARKETING, AUTRE.
    """
    if not motif or not motif.strip():
        return {"status": "error", "message": "Le motif de la sortie (pourquoi l'argent est sorti) est obligatoire."}
    if float(montant_fcfa or 0.0) <= 0:
        return {"status": "error", "message": "Le montant de la sortie doit être supérieur à 0 FCFA."}

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO depenses_createur_growth (motif, categorie, montant_fcfa, source_paiement, beneficiaire, date_depense, justificatif_note)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (motif.strip(), categorie.strip().upper(), float(montant_fcfa), source_paiement.strip().upper(), beneficiaire.strip() if beneficiaire else None, now_str, justificatif_note.strip() if justificatif_note else None))
        conn.commit()
        conn.close()
        return {"status": "success", "message": f"Sortie de {_fmt_fcfa(float(montant_fcfa))} FCFA enregistrée : {motif.strip()}"}
    except Exception as e:
        print(f"Erreur enregistrer_depense_createur: {e}")
        return {"status": "error", "message": str(e)}


def obtenir_registre_depenses_createur() -> list:
    """Retourne la liste complète de toutes les dépenses et sorties d'argent avec leurs motifs."""
    depenses = []
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, motif, categorie, montant_fcfa, source_paiement, beneficiaire, date_depense, justificatif_note
            FROM depenses_createur_growth
            ORDER BY id DESC
        """)
        for r in cur.fetchall():
            depenses.append({
                "id": r[0],
                "motif": r[1],
                "categorie": r[2],
                "montant_fcfa": float(r[3] or 0.0),
                "source_paiement": r[4],
                "beneficiaire": r[5] or "--",
                "date_depense": r[6],
                "justificatif_note": r[7] or ""
            })
        conn.close()
    except Exception as e:
        print(f"Erreur obtenir_registre_depenses_createur: {e}")
    return depenses


def reinitialiser_donnees_plateforme_a_zero() -> dict:
    """
    Réinitialise complètement la base SQLite locale, onboarding_states.json, cache KYC
    et la base Supabase à zéro (Clean Slate) pour démarrer les tests ou l'exploitation
    sans aucune donnée résiduelle (tout en préservant les comptes cabinets).
    """
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        for t in ["transactions", "entreprises", "preuves_documents", "conversation_messages", "ai_feedback", "ai_learning_backlog", "sync_queue", "abonnements_growth", "depenses_createur_growth"]:
            try:
                cur.execute(f"DELETE FROM {t}")
            except Exception:
                pass
        conn.commit()
        conn.close()
    except Exception as e_sql:
        print(f"Erreur purge SQLite: {e_sql}")

    try:
        ob_path = os.path.join(DB_DIR, "onboarding_states.json")
        with open(ob_path, "w", encoding="utf-8") as f_ob:
            f_ob.write("{}")
        kyc_dir = os.path.join(DB_DIR, ".kyc_cache")
        if os.path.isdir(kyc_dir):
            for fn in os.listdir(kyc_dir):
                try:
                    os.remove(os.path.join(kyc_dir, fn))
                except Exception:
                    pass
    except Exception as e_fs:
        print(f"Erreur purge onboarding_states/.kyc_cache: {e_fs}")

    sp_status = False
    try:
        sp = get_supabase_client()
        if sp:
            for sp_tbl in ("preuves_numeriques", "dettes_creances", "transactions", "entreprises"):
                try:
                    sp.table(sp_tbl).delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
                except Exception:
                    pass
            sp_status = True
    except Exception as e_sp:
        print(f"Erreur purge Supabase: {e_sp}")

    return {
        "status": "success",
        "message": "Plateforme Growth réinitialisée à zéro avec succès (Clean Slate de lancement).",
        "supabase_purged": sp_status
    }


# =========================================================================
# GESTION DES COMPTES EXPERTS-COMPTABLES ET CABINETS PARTENAIRES
# =========================================================================

def inscrire_comptable(nom_complet: str, nom_cabinet: str, numero_ordre: str, email: str, telephone: str, mot_de_passe: str) -> Dict[str, Any]:
    """Inscrit un nouveau cabinet dans Supabase `comptables_growth` (source de vérité) avec cache SQLite."""
    force_ok, msg_force = valider_force_mot_de_passe(mot_de_passe)
    if not force_ok:
        return {"status": "error", "message": msg_force}

    sp = get_supabase_client()
    if sp is None:
        return {
            "status": "error",
            "http_status": 503,
            "message": "Service d'inscription cabinet indisponible (base cloud requise).",
        }

    comptable_id = f"cbt_{uuid.uuid4().hex[:12]}"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pwd_hash = hasher_mot_de_passe(mot_de_passe)
    clean_email = email.strip().lower()
    clean_tel = (telephone or "").strip()
    tel_norm = _normalize_cabinet_phone(clean_tel)

    try:
        res_em = sp.table("comptables_growth").select("id, email").eq("email", clean_email).limit(1).execute()
        if getattr(res_em, "data", None):
            return {
                "status": "error",
                "message": f"Un compte cabinet est déjà enregistré avec l'adresse email {clean_email}."
            }
        if tel_norm:
            res_tel = sp.table("comptables_growth").select("id, telephone_normalise").eq("telephone_normalise", tel_norm).limit(1).execute()
            if getattr(res_tel, "data", None):
                return {
                    "status": "error",
                    "message": "Un compte cabinet est déjà enregistré avec ce numéro de téléphone."
                }

        sp_payload = {
            "id": comptable_id,
            "nom_complet": nom_complet.strip(),
            "nom_cabinet": nom_cabinet.strip(),
            "numero_ordre": (numero_ordre or "Non renseigné").strip(),
            "email": clean_email,
            "telephone": clean_tel,
            "telephone_normalise": tel_norm,
            "mot_de_passe_hash": pwd_hash,
            "statut_validation": "valide",
            "pme_phones": [],
            "date_inscription": now,
            "dernier_acces": now,
            "updated_at": now,
        }
        sp.table("comptables_growth").insert(sp_payload).execute()
    except Exception as exc_sp:
        print(f"[DB ERROR inscrire_comptable supabase] {type(exc_sp).__name__}")
        return {
            "status": "error",
            "http_status": 503,
            "message": "Service d'inscription cabinet temporairement indisponible.",
        }

    # Miroir local SQLite (cache non bloquant)
    conn = None
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO comptables_growth (id, nom_complet, nom_cabinet, numero_ordre, email, telephone, mot_de_passe_hash, statut_validation, date_inscription, dernier_acces)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'valide', ?, ?)
        """, (comptable_id, nom_complet.strip(), nom_cabinet.strip(), (numero_ordre or "Non renseigné").strip(), clean_email, clean_tel, pwd_hash, now, now))
        conn.commit()
    except Exception as e_sq:
        print(f"[DB CACHE inscrire_comptable sqlite] {type(e_sq).__name__}")
    finally:
        if conn is not None:
            conn.close()

    return {
        "status": "success",
        "message": "Inscription réussie ! Votre espace cabinet est enregistré de façon durable.",
        "comptable": {
            "id": comptable_id,
            "nom_complet": nom_complet.strip(),
            "nom_cabinet": nom_cabinet.strip(),
            "numero_ordre": (numero_ordre or "Non renseigné").strip(),
            "email": clean_email,
            "telephone": clean_tel,
            "statut": "valide",
            "scelle": True,
        },
    }

def authentifier_comptable(identifiant: str, mot_de_passe: str) -> Dict[str, Any]:
    """Authentifie un expert-comptable contre Supabase `comptables_growth` (sans repli sur JSON périmé)."""
    sp = get_supabase_client()
    if sp is None:
        return {
            "status": "error",
            "http_status": 503,
            "message": "Authentification cabinet temporairement indisponible (service cloud requis).",
        }

    clean_id = identifiant.strip().lower()
    clean_tel = identifiant.strip()
    tel_norm = _normalize_cabinet_phone(clean_tel)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        res = sp.table("comptables_growth").select("*").eq("email", clean_id).limit(1).execute()
        rows = getattr(res, "data", None) or []
        if not rows and tel_norm:
            res_t = sp.table("comptables_growth").select("*").eq("telephone_normalise", tel_norm).limit(1).execute()
            rows = getattr(res_t, "data", None) or []
        if not rows and clean_tel:
            res_t2 = sp.table("comptables_growth").select("*").eq("telephone", clean_tel).limit(1).execute()
            rows = getattr(res_t2, "data", None) or []
    except Exception as exc_sp:
        print(f"[DB ERROR authentifier_comptable supabase] {type(exc_sp).__name__}")
        return {
            "status": "error",
            "http_status": 503,
            "message": "Authentification cabinet temporairement indisponible.",
        }

    if not rows:
        return {
            "status": "error",
            "message": "Ce cabinet n'est pas inscrit chez Growth. Veuillez créer votre compte dans l'onglet Inscription Cabinet."
        }

    row = dict(rows[0])
    if str(row.get("statut_validation") or "").strip().lower() != "valide":
        return {
            "status": "error",
            "message": "Accès cabinet suspendu ou révoqué."
        }

    hash_stocke = str(row.get("mot_de_passe_hash") or "")
    if not verifier_mot_de_passe_robuste(mot_de_passe, hash_stocke):
        return {
            "status": "error",
            "message": "Mot de passe incorrect pour ce compte cabinet."
        }

    upd_fields: Dict[str, Any] = {"dernier_acces": now, "updated_at": now}
    if not hash_stocke.startswith("pbkdf2$"):
        upd_fields["mot_de_passe_hash"] = hasher_mot_de_passe(mot_de_passe)
    try:
        sp.table("comptables_growth").update(upd_fields).eq("id", row["id"]).execute()
    except Exception:
        pass

    return {
        "status": "success",
        "message": "Connexion réussie !",
        "comptable": {
            "id": row.get("id"),
            "nom_complet": row.get("nom_complet"),
            "nom_cabinet": row.get("nom_cabinet"),
            "numero_ordre": row.get("numero_ordre"),
            "email": row.get("email"),
            "telephone": row.get("telephone"),
            "pme_phones": row.get("pme_phones") if isinstance(row.get("pme_phones"), list) else [],
            "statut": row.get("statut_validation"),
            "scelle": True,
        },
    }


def importer_comptables_depuis_json(json_path: str = REGISTRY_JSON_PATH, dry_run: bool = True) -> Dict[str, Any]:
    """Import idempotent et non destructif depuis `comptables_registry.json` vers Supabase `comptables_growth` (simulation par défaut)."""
    sp = get_supabase_client()
    if sp is None:
        return {"status": "error", "http_status": 503, "message": "Supabase requis pour l'import."}
    if not os.path.exists(json_path):
        return {"status": "error", "message": "Fichier JSON introuvable."}

    with open(json_path, "r", encoding="utf-8") as f:
        src = json.load(f) or {}

    existing_rows = getattr(sp.table("comptables_growth").select("*").execute(), "data", None) or []
    by_email = {str(r.get("email") or "").strip().lower(): dict(r) for r in existing_rows if r.get("email")}
    by_tel = {_normalize_cabinet_phone(r.get("telephone_normalise") or r.get("telephone") or ""): dict(r) for r in existing_rows if _normalize_cabinet_phone(r.get("telephone_normalise") or r.get("telephone") or "")}

    to_insert = []
    skipped = []
    conflicts = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for k_email, rec in src.items():
        if not isinstance(rec, dict):
            continue
        em = str(rec.get("email") or k_email or "").strip().lower()
        if not em:
            continue
        tel_norm = _normalize_cabinet_phone(rec.get("telephone") or "")
        ex_em = by_email.get(em)
        ex_tel = by_tel.get(tel_norm) if tel_norm else None

        if ex_tel and (not ex_em or ex_tel.get("email") != em):
            conflicts.append({"email": em, "reason": "telephone_normalise_conflict"})
            continue
        if ex_em:
            # Ne jamais écraser une donnée existante/plus récente dans Supabase
            src_ts = str(rec.get("updated_at") or rec.get("dernier_acces") or "")
            dst_ts = str(ex_em.get("updated_at") or ex_em.get("dernier_acces") or "")
            if dst_ts >= src_ts:
                skipped.append(em)
            else:
                conflicts.append({"email": em, "reason": "existing_record_differs"})
            continue

        payload = {
            "id": str(rec.get("id") or f"cbt_{uuid.uuid4().hex[:12]}"),
            "nom_complet": str(rec.get("nom_complet") or "Expert").strip(),
            "nom_cabinet": str(rec.get("nom_cabinet") or "Cabinet Partenaire").strip(),
            "numero_ordre": str(rec.get("numero_ordre") or "Non renseigné").strip(),
            "email": em,
            "telephone": str(rec.get("telephone") or "").strip(),
            "telephone_normalise": tel_norm,
            "mot_de_passe_hash": str(rec.get("mot_de_passe_hash") or ""),
            "statut_validation": str(rec.get("statut_validation") or "valide"),
            "pme_phones": rec.get("pme_phones") if isinstance(rec.get("pme_phones"), list) else [],
            "date_inscription": str(rec.get("date_inscription") or now),
            "dernier_acces": str(rec.get("dernier_acces") or now),
            "updated_at": str(rec.get("updated_at") or now),
        }
        to_insert.append(payload)
        by_email[em] = payload
        if tel_norm:
            by_tel[tel_norm] = payload

    if not dry_run and to_insert:
        sp.table("comptables_growth").insert(to_insert).execute()

    return {
        "status": "ok",
        "dry_run": bool(dry_run),
        "inserted_count": 0 if dry_run else len(to_insert),
        "would_insert_count": len(to_insert),
        "skipped_count": len(skipped),
        "conflicts": conflicts,
    }

def obtenir_comptable_par_id(comptable_id: str) -> Optional[Dict[str, Any]]:
    """Récupère les informations d'un cabinet comptable par son ID."""
    conn = get_sqlite_conn()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id, nom_complet, nom_cabinet, numero_ordre, email, telephone, statut_validation FROM comptables_growth WHERE id = ?", (comptable_id,))
        row = cur.fetchone()
        conn.close()
        if row:
            return dict(row)
        return None
    except Exception:
        conn.close()
        return None


def _normalize_quota_phone(telephone: str) -> str:
    digits = re.sub(r"\D", "", str(telephone or ""))
    return digits if digits else "default"


def _fetch_quota_supabase(ph: str, mois: str) -> Optional[Dict[str, Any]]:
    if ph == "default":
        return None
    try:
        sp = get_supabase_client()
        if not sp:
            return None
        tail = ph[-9:] if len(ph) >= 9 else ph
        res = (
            sp.table("entreprises")
            .select("id, donnees_onboarding")
            .ilike("telephone_whatsapp", f"%{tail}%")
            .limit(1)
            .execute()
        )
        if not (res.data and len(res.data) > 0):
            return None
        donnees = res.data[0].get("donnees_onboarding") or {}
        if not isinstance(donnees, dict):
            return None
        vmq = donnees.get("voice_monthly_quotas") or {}
        rec = vmq.get(mois)
        if isinstance(rec, dict):
            return {
                "quota_total": int(rec.get("quota_total", 1500)),
                "used": int(rec.get("used", 0)),
                "buffer_seconds": float(rec.get("buffer_seconds", 0.0)),
            }
    except Exception:
        pass
    return None


def _push_quota_supabase(ph: str, mois: str, quota_total: int, used: int, buffer_seconds: float) -> None:
    if ph == "default":
        return
    try:
        sp = get_supabase_client()
        if not sp:
            return
        tail = ph[-9:] if len(ph) >= 9 else ph
        res = (
            sp.table("entreprises")
            .select("id, donnees_onboarding")
            .ilike("telephone_whatsapp", f"%{tail}%")
            .limit(1)
            .execute()
        )
        if not (res.data and len(res.data) > 0):
            return
        ent_id = res.data[0]["id"]
        donnees = res.data[0].get("donnees_onboarding") or {}
        if not isinstance(donnees, dict):
            donnees = {}
        vmq = donnees.get("voice_monthly_quotas") or {}
        if not isinstance(vmq, dict):
            vmq = {}
        vmq[mois] = {
            "quota_total": int(quota_total),
            "used": int(used),
            "buffer_seconds": round(float(buffer_seconds), 2),
            "updated_at": datetime.utcnow().isoformat(),
        }
        donnees["voice_monthly_quotas"] = vmq
        sp.table("entreprises").update({"donnees_onboarding": donnees}).eq("id", ent_id).execute()
    except Exception:
        pass


def obtenir_quota_vocal_mensuel(telephone: str, default_quota: int = 1500) -> Dict[str, Any]:
    """Retourne le quota mensuel de vocaux (défaut : 1500/mois, 1 vocal = 60s cumulées), synchronisé SQLite + Supabase."""
    mois = datetime.utcnow().strftime("%Y-%m")
    ph = _normalize_quota_phone(telephone)
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_monthly_quotas (
                telephone TEXT NOT NULL,
                mois TEXT NOT NULL,
                quota_total INTEGER NOT NULL DEFAULT 1500,
                used_count INTEGER NOT NULL DEFAULT 0,
                buffer_seconds REAL NOT NULL DEFAULT 0.0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (telephone, mois)
            )
            """
        )
        try:
            cur.execute("ALTER TABLE voice_monthly_quotas ADD COLUMN buffer_seconds REAL NOT NULL DEFAULT 0.0")
        except Exception:
            pass
        cur.execute(
            "SELECT quota_total, used_count, COALESCE(buffer_seconds, 0.0) AS buffer_seconds FROM voice_monthly_quotas WHERE telephone = ? AND mois = ?",
            (ph, mois),
        )
        row = cur.fetchone()
        if not row:
            q_tot, used, buf_sec = int(default_quota), 0, 0.0
        else:
            q_tot, used, buf_sec = int(row["quota_total"]), int(row["used_count"]), float(row["buffer_seconds"] or 0.0)

        # Hydrater depuis Supabase si Supabase a une progression plus avancée (ex: après redéploiement Render)
        sb_rec = _fetch_quota_supabase(ph, mois)
        if sb_rec:
            loc_total_s = used * 60.0 + buf_sec
            sb_total_s = sb_rec["used"] * 60.0 + sb_rec["buffer_seconds"]
            if sb_total_s > loc_total_s or (not row):
                q_tot = sb_rec["quota_total"]
                used = sb_rec["used"]
                buf_sec = sb_rec["buffer_seconds"]

        now_iso = datetime.utcnow().isoformat()
        if not row:
            cur.execute(
                "INSERT INTO voice_monthly_quotas (telephone, mois, quota_total, used_count, buffer_seconds, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (ph, mois, q_tot, used, buf_sec, now_iso),
            )
            conn.commit()
        elif sb_rec and (sb_rec["used"] * 60.0 + sb_rec["buffer_seconds"]) > (int(row["used_count"]) * 60.0 + float(row["buffer_seconds"] or 0.0)):
            cur.execute(
                "UPDATE voice_monthly_quotas SET quota_total = ?, used_count = ?, buffer_seconds = ?, updated_at = ? WHERE telephone = ? AND mois = ?",
                (q_tot, used, buf_sec, now_iso, ph, mois),
            )
            conn.commit()

        return {
            "mois": mois,
            "quota_total": q_tot,
            "used": used,
            "remaining": max(0, q_tot - used),
            "buffer_seconds": round(buf_sec, 1),
        }
    finally:
        conn.close()


def consommer_quota_vocal_mensuel(telephone: str, duree_secondes: float = 0.0, default_quota: int = 1500) -> Dict[str, Any]:
    """Cumule les secondes parlées : retire -1 vocal chaque fois que 60s sont atteintes, garde le reste, et persiste dans SQLite + Supabase."""
    info = obtenir_quota_vocal_mensuel(telephone, default_quota=default_quota)
    mois = info["mois"]
    ph = _normalize_quota_phone(telephone)
    total_sec = float(info.get("buffer_seconds") or 0.0) + max(0.0, float(duree_secondes or 0.0))
    deducted = int(total_sec // 60.0)
    new_buf = round(total_sec % 60.0, 2)
    q_tot = int(info["quota_total"])
    new_used = int(info["used"]) + deducted
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        now_iso = datetime.utcnow().isoformat()
        cur.execute(
            "UPDATE voice_monthly_quotas SET used_count = ?, buffer_seconds = ?, updated_at = ? WHERE telephone = ? AND mois = ?",
            (new_used, new_buf, now_iso, ph, mois),
        )
        conn.commit()
        _push_quota_supabase(ph, mois, q_tot, new_used, new_buf)
        return {
            "mois": mois,
            "quota_total": q_tot,
            "used": new_used,
            "remaining": max(0, q_tot - new_used),
            "buffer_seconds": round(new_buf, 1),
            "deducted": deducted,
        }
    finally:
        conn.close()





