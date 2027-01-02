"""Tests isolés P0-1 : Isolation multi-entreprises /api/carnet-dettes* et multipart."""
import json
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0_1_CarnetIsolation_32!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0_1_CarnetIsolation_32!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0_1_CarnetIsolation_32!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m
from chat_grow import recu_personnalise as rp


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, tables, name):
        self.tables = tables
        self.name = name
        self._op = "select"
        self._payload = None
        self._filters = []
        self._limit = None

    def select(self, *args, **kwargs):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = dict(payload)
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def execute(self):
        rows = self.tables.setdefault(self.name, [])
        if self._op == "insert":
            row = dict(self._payload)
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("created_at", "2026-12-29T10:00:00")
            rows.append(row)
            return _FakeResult([row])
        matched = [r for r in rows if all(str(r.get(c)) == str(v) for c, v in self._filters)]
        if self._op == "update":
            for r in matched:
                r.update(self._payload)
            return _FakeResult(matched)
        if self._limit is not None:
            matched = matched[: self._limit]
        return _FakeResult(matched)


class _FakeSupabase:
    def __init__(self):
        self.tables = {
            "entreprises": [
                {"id": "ent-pme-a", "telephone_whatsapp": "221770001111", "nom_entreprise": "PME Alpha Test"},
                {"id": "ent-pme-b", "telephone_whatsapp": "221770002222", "nom_entreprise": "PME Beta Test"},
            ],
            "dettes_creances": [],
            "transactions": [],
        }

    def table(self, name):
        return _FakeQuery(self.tables, name)


def run_p0_1_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0_1_")
    tmp_db = os.path.join(tmpdir, "test_p0_1.db")
    tmp_onb = os.path.join(tmpdir, "onboarding_states_p0_1.json")
    tmp_static = os.path.join(tmpdir, "static")
    tmp_pieces = os.path.join(tmpdir, "private_storage", "pieces")
    tmp_docs = os.path.join(tmpdir, "static", "documents")

    orig_db_path = db.SQLITE_DB_PATH
    orig_onb_file = m.ONBOARDING_FILE
    orig_onb_states = m.ONBOARDING_STATES_FILE
    orig_static_dir = m.STATIC_DIR
    orig_pieces_dir = m._PIECES_PRIVATE_DIR
    orig_rp_file = rp.__file__
    db_alt = sys.modules.get("database")
    orig_alt_path = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None

    try:
        os.makedirs(os.path.join(tmp_static, "uploads"), exist_ok=True)
        os.makedirs(tmp_pieces, exist_ok=True)
        os.makedirs(tmp_docs, exist_ok=True)

        db.stop_sync_worker(wait_seconds=0.2)
        if db_alt is not None and db_alt is not db:
            db_alt.stop_sync_worker(wait_seconds=0.2)

        db.SQLITE_DB_PATH = tmp_db
        db._WAL_INITIALIZED = False
        db.init_local_sqlite()
        if db_alt is not None and db_alt is not db:
            db_alt.SQLITE_DB_PATH = tmp_db
            db_alt._WAL_INITIALIZED = False
            db_alt.init_local_sqlite()

        m.ONBOARDING_FILE = tmp_onb
        m.ONBOARDING_STATES_FILE = tmp_onb
        m.STATIC_DIR = tmp_static
        m._PIECES_PRIVATE_DIR = tmp_pieces
        rp.__file__ = os.path.join(tmpdir, "recu_personnalise.py")

        fake_sp = _FakeSupabase()
        # Seed 1 dette sur PME B
        fake_sp.tables["dettes_creances"].append({
            "id": "dc-beta-1",
            "entreprise_id": "ent-pme-b",
            "type": "CREANCE_CLIENT",
            "tiers_nom": "Client Secret Beta",
            "montant_initial_fcfa": 50000,
            "montant_restant_fcfa": 50000,
            "statut": "EN_COURS",
            "notes": json.dumps({"motif": "Facture Beta", "paiements": []}),
            "created_at": "2026-12-29T09:00:00",
        })

        alt_ctx = patch.object(db_alt, "get_supabase_client", return_value=fake_sp) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=fake_sp)
        alt_wake_ctx = patch.object(db_alt, "_wake_sync_worker", return_value=None) if (db_alt is not None and db_alt is not db) else patch.object(db, "_wake_sync_worker", return_value=None)
        with patch.object(m, "get_supabase", return_value=fake_sp), patch.object(db, "get_supabase_client", return_value=fake_sp), patch.object(db, "_wake_sync_worker", return_value=None), alt_ctx, alt_wake_ctx:
            client = TestClient(m.app)
            tok_a = m._sign_pme_session_token("221770001111")
            hdr_a = {"X-Growth-Token": tok_a}

            # 1. Accès anonyme refusé (401)
            assert client.get("/api/carnet-dettes?phone=221770002222").status_code == 401
            assert client.post("/api/carnet-dettes/create", json={"phone": "221770002222", "tiers_nom": "X", "montant_initial_fcfa": 1000}).status_code == 401
            assert client.post("/api/carnet-dettes/payer", json={"phone": "221770002222", "id": "dc-beta-1", "montant_fcfa": 1000}).status_code == 401
            assert client.post("/api/carnet-dettes/update", json={"phone": "221770002222", "id": "dc-beta-1", "tiers_nom": "Hacked"}).status_code == 401

            # 2. PME A tente de consulter les dettes de PME B -> 403
            r_cross_get = client.get("/api/carnet-dettes?phone=221770002222", headers=hdr_a)
            assert r_cross_get.status_code == 403, f"Expected 403, got {r_cross_get.status_code}"

            # 3. PME A tente de créer, solder ou modifier une dette de PME B -> 403 (ou 404 si id appartient à B et phone omis)
            r_cross_cr = client.post(
                "/api/carnet-dettes/create",
                headers=hdr_a,
                json={"phone": "221770002222", "tiers_nom": "Intrusion", "montant_initial_fcfa": 5000},
            )
            assert r_cross_cr.status_code == 403

            r_cross_pay = client.post(
                "/api/carnet-dettes/payer",
                headers=hdr_a,
                json={"phone": "221770002222", "id": "dc-beta-1", "montant_fcfa": 5000},
            )
            assert r_cross_pay.status_code == 403

            # Même si PME A omet phone et passe l'id de PME B -> serveur résout PME A et ne touche jamais PME B
            r_cross_pay_noid = client.post(
                "/api/carnet-dettes/payer",
                headers=hdr_a,
                json={"id": "dc-beta-1", "montant_fcfa": 5000},
            )
            assert r_cross_pay_noid.status_code == 404
            assert fake_sp.tables["dettes_creances"][0]["montant_restant_fcfa"] == 50000

            r_cross_upd = client.post(
                "/api/carnet-dettes/update",
                headers=hdr_a,
                json={"phone": "221770002222", "id": "dc-beta-1", "tiers_nom": "Hijack"},
            )
            assert r_cross_upd.status_code == 403
            assert fake_sp.tables["dettes_creances"][0]["tiers_nom"] == "Client Secret Beta"

            # 4. Multipart avec différents ordres d'en-têtes ciblant PME B en tant que PME A -> 403
            boundary = "----TestBoundaryP01"
            payload_mp_1 = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="phone"; charset="utf-8"\r\n'
                f"Content-Type: text/plain\r\n"
                f"Content-Transfer-Encoding: 8bit\r\n\r\n"
                f"221770002222\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="logo.png"\r\n'
                f"Content-Type: image/png\r\n\r\n"
                f"\x89PNG\r\n\x1a\n"
                f"--{boundary}--\r\n"
            ).encode("latin-1")
            r_mp1 = client.post(
                "/api/pme/logo/upload",
                headers={**hdr_a, "Content-Type": f"multipart/form-data; boundary={boundary}"},
                content=payload_mp_1,
            )
            assert r_mp1.status_code == 403, f"Multipart header-order bypass! {r_mp1.status_code} {r_mp1.text}"

            payload_mp_lf = (
                f"--{boundary}\n"
                f'Content-Disposition: form-data; name="telephone"\n'
                f"Content-Type: text/plain\n\n"
                f"221770002222\n"
                f"--{boundary}\n"
                f'Content-Disposition: form-data; name="file"; filename="doc.pdf"\n'
                f"Content-Type: application/pdf\n\n"
                f"%PDF-1.4\n"
                f"--{boundary}--\n"
            ).encode("latin-1")
            r_mp2 = client.post(
                "/api/pme/chat/send-media",
                headers={**hdr_a, "Content-Type": f"multipart/form-data; boundary={boundary}"},
                content=payload_mp_lf,
            )
            assert r_mp2.status_code == 403, f"Multipart LF bypass! {r_mp2.status_code} {r_mp2.text}"

            # 5. Accès normal de PME A à ses propres données (création, lecture, paiement, modification)
            r_a_cr = client.post(
                "/api/carnet-dettes/create",
                headers=hdr_a,
                json={"phone": "221770001111", "type": "CREANCE_CLIENT", "tiers_nom": "Client Alpha", "montant_initial_fcfa": 20000},
            )
            assert r_a_cr.status_code == 200
            r_a_get = client.get("/api/carnet-dettes?phone=221770001111", headers=hdr_a)
            assert r_a_get.status_code == 200
            items_a = r_a_get.json()["items"]
            assert len(items_a) == 1 and items_a[0]["tiers_nom"] == "Client Alpha"
            dc_a_id = items_a[0]["id"]

            r_a_pay = client.post(
                "/api/carnet-dettes/payer",
                headers=hdr_a,
                json={"id": dc_a_id, "montant_fcfa": 5000, "source_paiement": "ESPECES"},
            )
            assert r_a_pay.status_code == 200

            r_a_upd = client.post(
                "/api/carnet-dettes/update",
                headers=hdr_a,
                json={"phone": "221770001111", "id": dc_a_id, "tiers_nom": "Client Alpha Modifié", "montant_initial_fcfa": 20000, "montant_paye_fcfa": 5000},
            )
            assert r_a_upd.status_code == 200
            r_a_get2 = client.get("/api/carnet-dettes", headers=hdr_a)  # sans ?phone= -> résolu via session serveur
            assert r_a_get2.status_code == 200
            assert r_a_get2.json()["items"][0]["tiers_nom"] == "Client Alpha Modifié"

            # Vérifier que PME B est intacte
            assert fake_sp.tables["dettes_creances"][0]["montant_restant_fcfa"] == 50000
            assert fake_sp.tables["dettes_creances"][0]["tiers_nom"] == "Client Secret Beta"

            # 6. /api/stock-catalogue/save avec application/json ET Content-Type: text/plain
            stock_payload_b = json.dumps({"phone": "221770002222", "items": [{"produit": "Hack", "prix_achat_unitaire": 100, "quantite": 1}]})
            # Anonyme -> 401
            assert client.post("/api/stock-catalogue/save", headers={"Content-Type": "application/json"}, content=stock_payload_b).status_code == 401
            assert client.post("/api/stock-catalogue/save", headers={"Content-Type": "text/plain"}, content=stock_payload_b).status_code == 401
            # PME A ciblant PME B en application/json ET en text/plain -> 403
            assert client.post("/api/stock-catalogue/save", headers={**hdr_a, "Content-Type": "application/json"}, content=stock_payload_b).status_code == 403
            assert client.post("/api/stock-catalogue/save", headers={**hdr_a, "Content-Type": "text/plain"}, content=stock_payload_b).status_code == 403
            # PME A nominal sur ses propres données -> 200
            stock_payload_a = json.dumps({"phone": "221770001111", "items": [{"produit": "Sucre Test", "prix_achat_unitaire": 500, "quantite": 10}]})
            r_stk_ok = client.post("/api/stock-catalogue/save", headers={**hdr_a, "Content-Type": "application/json"}, content=stock_payload_a)
            assert r_stk_ok.status_code == 200, f"Stock save failed: {r_stk_ok.text}"

            # 7. Les 8 handlers multipart secondaires : anonyme (401) & cross-tenant PME A -> PME B (403) avec en-têtes variés
            mp_routes = [
                ("/api/pme/eligibilite/verifier-doc", "file", "doc_type", "ninea"),
                ("/api/pme/eligibilite/verifier-capture-finance", "file", "capture_type", "ca_wave"),
                ("/api/pme/eligibilite/verifier-kyc", "file", "doc_type", "cni_recto"),
                ("/api/pme/onboarding/valider-photo-doc", "file", "doc_type", "NINEA"),
                ("/api/pme/chat/transcribe", "audio", None, None),
                ("/api/pme/chat/voice", "audio", None, None),
                ("/api/pme/chat/voice-stream", "audio", None, None),
                ("/api/pme/abonnement/verifier-recu-wave", "image", None, None),
            ]
            for route, ffield, extra_k, extra_v in mp_routes:
                extra_part = (
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"{extra_k}\"\r\n\r\n{extra_v}\r\n"
                    if extra_k else ""
                )
                body_b_multi = (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="phone"; charset="utf-8"\r\n'
                    f"Content-Type: text/plain\r\n"
                    f"Content-Transfer-Encoding: 8bit\r\n\r\n"
                    f"221770002222\r\n"
                    f"{extra_part}"
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{ffield}"; filename="test.bin"\r\n'
                    f"Content-Type: application/octet-stream\r\n\r\n"
                    f"XYZ\r\n"
                    f"--{boundary}--\r\n"
                ).encode("latin-1")
                # Anonyme -> 401
                r_anon = client.post(route, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, content=body_b_multi)
                assert r_anon.status_code == 401, f"{route} anon expected 401, got {r_anon.status_code}"
                # Cross-tenant PME A -> PME B -> 403
                r_ct = client.post(route, headers={**hdr_a, "Content-Type": f"multipart/form-data; boundary={boundary}"}, content=body_b_multi)
                assert r_ct.status_code == 403, f"{route} cross-tenant expected 403, got {r_ct.status_code}"

                # Nominal PME A (fichier court -> passe l'auth et atteint la validation métier != 401/403)
                body_a_ok = body_b_multi.replace(b"221770002222", b"221770001111")
                r_ok_a = client.post(route, headers={**hdr_a, "Content-Type": f"multipart/form-data; boundary={boundary}"}, content=body_a_ok)
                assert r_ok_a.status_code not in (401, 403), f"{route} nominal PME A got {r_ok_a.status_code}"

            # 8. Accès légitimes Créateur et Cabinet (isolés)
            hdr_creator = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}
            assert client.get("/api/carnet-dettes?phone=221770002222", headers=hdr_creator).status_code == 200
            assert client.post("/api/stock-catalogue/save", headers={**hdr_creator, "Content-Type": "application/json"}, content=stock_payload_b).status_code == 200

            fake_cab_reg = {
                "expert@cabinet-test.sn": {
                    "email": "expert@cabinet-test.sn",
                    "statut_validation": "valide",
                    "pme_phones": ["221770001111"],  # Autorisé pour PME A uniquement
                }
            }
            with patch.object(db, "charger_registre_comptables", return_value=fake_cab_reg):
                cab_tok = m._sign_cabinet_session_token("expert@cabinet-test.sn", ["221770001111"])
                hdr_cab = {"X-Growth-Cabinet-Token": cab_tok}
                # Cabinet autorisé sur PME A -> 200
                assert client.get("/api/carnet-dettes?phone=221770001111", headers=hdr_cab).status_code == 200
                # Cabinet NON autorisé sur PME B -> 401/403
                assert client.get("/api/carnet-dettes?phone=221770002222", headers=hdr_cab).status_code in (401, 403)

        print("ALL_P0_1_CARNET_ISOLATION_TESTS_PASSED=100%")
    finally:
        db.stop_sync_worker(wait_seconds=0.2)
        if db_alt is not None and db_alt is not db:
            db_alt.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = orig_db_path
        m.ONBOARDING_FILE = orig_onb_file
        m.ONBOARDING_STATES_FILE = orig_onb_states
        m.STATIC_DIR = orig_static_dir
        m._PIECES_PRIVATE_DIR = orig_pieces_dir
        rp.__file__ = orig_rp_file
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p0_1_tests()
