"""Tests Phase G4-B : persistance durable comptables_growth dans Supabase (source de vérité), 503 panne, révocation, import idempotent."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseG4Pers_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseG4Pers_Min32Chars_02!")

from fastapi.testclient import TestClient
from chat_grow import main as m
import chat_grow.database as cg_db
import database as plain_db


class _FakeComptablesTable:
    def __init__(self, store_rows):
        self.rows = store_rows
        self._filters = []
        self._limit = None
        self._op = "select"
        self._payload = None

    def select(self, _cols="*"):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def limit(self, n):
        self._limit = n
        return self

    def _match(self, row):
        return all(row.get(k) == v for k, v in self._filters)

    def execute(self):
        if self._op == "select":
            matched = [dict(r) for r in self.rows if self._match(r)]
            if self._limit is not None:
                matched = matched[:self._limit]
            return SimpleNamespace(data=matched)
        if self._op == "insert":
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted = []
            for it in items:
                d = dict(it)
                self.rows.append(d)
                inserted.append(d)
            return SimpleNamespace(data=inserted)
        if self._op == "update":
            updated = []
            for r in self.rows:
                if self._match(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return SimpleNamespace(data=updated)
        return SimpleNamespace(data=[])


class _FakeSupabase:
    def __init__(self):
        self.rows = []

    def table(self, name):
        if name != "comptables_growth":
            raise AssertionError(f"Table inattendue: {name}")
        return _FakeComptablesTable(self.rows)


class TestPhaseG4ComptablesPersistence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)

    def test_01_account_survives_json_deletion_and_restart(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_g4_surv_")
        tmp_db = os.path.join(tmp_dir, "g4.db")
        tmp_json = os.path.join(tmp_dir, "comptables_registry.json")
        fake_sp = _FakeSupabase()
        try:
            def _tmp_conn():
                c = sqlite3.connect(tmp_db)
                c.row_factory = sqlite3.Row
                return c

            c = _tmp_conn()
            c.execute("""
                CREATE TABLE IF NOT EXISTS comptables_growth (
                    id TEXT PRIMARY KEY, nom_complet TEXT, nom_cabinet TEXT, numero_ordre TEXT,
                    email TEXT UNIQUE, telephone TEXT, mot_de_passe_hash TEXT,
                    statut_validation TEXT, date_inscription TEXT, dernier_acces TEXT
                )
            """)
            c.commit()
            c.close()

            with patch.object(cg_db, "get_supabase_client", return_value=fake_sp), \
                 patch.object(plain_db, "get_supabase_client", return_value=fake_sp), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(cg_db, "REGISTRY_JSON_PATH", tmp_json):

                res = cg_db.inscrire_comptable(
                    "Fatou Ndiaye", "Cabinet Teranga", "ONECCA-99",
                    "fatou@teranga.sn", "770009701", "TerangaRobust#2026!"
                )
                self.assertEqual(res["status"], "success")
                # Même sans aucun JSON local et avec SQLite vidé (simulation redémarrage Render)
                self.assertFalse(os.path.exists(tmp_json))
                c2 = _tmp_conn()
                c2.execute("DELETE FROM comptables_growth")
                c2.commit()
                c2.close()

                auth_ok = cg_db.authentifier_comptable("fatou@teranga.sn", "TerangaRobust#2026!")
                self.assertEqual(auth_ok["status"], "success")
                self.assertEqual(auth_ok["comptable"]["nom_cabinet"], "Cabinet Teranga")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_02_supabase_outage_returns_503_write_and_denies_auth_without_json_fallback(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_g4_outage_")
        tmp_json = os.path.join(tmp_dir, "comptables_registry.json")
        try:
            # Même si un JSON local périmé existe sur disque, il ne doit JAMAIS être utilisé
            with open(tmp_json, "w", encoding="utf-8") as f:
                json.dump({
                    "stale@cab.sn": {
                        "id": "cbt_stale", "email": "stale@cab.sn", "nom_cabinet": "Stale",
                        "mot_de_passe_hash": cg_db.hasher_mot_de_passe("StalePwd#2026!"),
                        "statut_validation": "valide",
                    }
                }, f)

            broken_sp = MagicMock()
            broken_sp.table.side_effect = RuntimeError("Supabase down")

            with patch.object(cg_db, "get_supabase_client", return_value=broken_sp), \
                 patch.object(plain_db, "get_supabase_client", return_value=broken_sp), \
                 patch.object(cg_db, "REGISTRY_JSON_PATH", tmp_json):

                r_ins = self.client.post("/api/comptable/inscription", json={
                    "nom_complet": "Awa", "nom_cabinet": "Cab Awa", "email": "awa@cab.sn",
                    "telephone": "770009702", "mot_de_passe": "AwaRobust#2026!",
                })
                self.assertEqual(r_ins.status_code, 503)

                r_cnx = self.client.post("/api/comptable/connexion", json={
                    "identifiant": "stale@cab.sn",
                    "mot_de_passe": "StalePwd#2026!",
                    "code_partenaire": next(iter(m.GROWTH_PARTNER_CODES)),
                })
                self.assertEqual(r_cnx.status_code, 503)
                self.assertNotIn("growth_partner_auth", r_cnx.cookies)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_03_import_idempotent_dry_run_and_no_overwrite(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_g4_imp_")
        tmp_json = os.path.join(tmp_dir, "comptables_registry.json")
        fake_sp = _FakeSupabase()
        try:
            with open(tmp_json, "w", encoding="utf-8") as f:
                json.dump({
                    "cab1@sn.sn": {
                        "id": "cbt_1", "nom_complet": "Cab 1", "nom_cabinet": "Cabinet 1",
                        "email": "cab1@sn.sn", "telephone": "770009703",
                        "mot_de_passe_hash": "hash1", "statut_validation": "valide",
                        "updated_at": "2026-01-01 00:00:00",
                    }
                }, f)

            with patch.object(cg_db, "get_supabase_client", return_value=fake_sp):
                sim = cg_db.importer_comptables_depuis_json(tmp_json, dry_run=True)
                self.assertTrue(sim["dry_run"])
                self.assertEqual(sim["inserted_count"], 0)
                self.assertEqual(sim["would_insert_count"], 1)
                self.assertEqual(len(fake_sp.rows), 0)

                imp1 = cg_db.importer_comptables_depuis_json(tmp_json, dry_run=False)
                self.assertEqual(imp1["inserted_count"], 1)
                self.assertEqual(len(fake_sp.rows), 1)

                # Deuxième import : idempotent, aucun doublon
                imp2 = cg_db.importer_comptables_depuis_json(tmp_json, dry_run=False)
                self.assertEqual(imp2["inserted_count"], 0)
                self.assertEqual(imp2["skipped_count"], 1)
                self.assertEqual(len(fake_sp.rows), 1)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_04_revoked_account_stays_revoked_and_cross_cabinet_isolated(self):
        fake_sp = _FakeSupabase()
        pwd_hash = cg_db.hasher_mot_de_passe("RevokeTest#2026!")
        fake_sp.rows.append({
            "id": "cbt_rev", "nom_complet": "Rev", "nom_cabinet": "Cab Rev",
            "numero_ordre": "ONECCA-R", "email": "rev@cab.sn", "telephone": "770009704",
            "telephone_normalise": "221770009704", "mot_de_passe_hash": pwd_hash,
            "statut_validation": "revoque", "pme_phones": ["221770009799"],
        })
        fake_sp.rows.append({
            "id": "cbt_a", "nom_complet": "A", "nom_cabinet": "Cab A",
            "numero_ordre": "ONECCA-A", "email": "a@cab.sn", "telephone": "770009705",
            "telephone_normalise": "221770009705", "mot_de_passe_hash": pwd_hash,
            "statut_validation": "valide", "pme_phones": ["221770009711"],
        })

        with patch.object(cg_db, "get_supabase_client", return_value=fake_sp), \
             patch.object(plain_db, "get_supabase_client", return_value=fake_sp):
            auth_rev = cg_db.authentifier_comptable("rev@cab.sn", "RevokeTest#2026!")
            self.assertEqual(auth_rev["status"], "error")

            # Même avec un ancien jeton signé, _verify_cabinet_session_for_phone refuse le compte révoqué (401)
            tok_rev = m._sign_cabinet_session_token("rev@cab.sn", ["221770009799"])
            self.assertEqual(self.client.get("/api/comptable/pmes", cookies={"growth_partner_auth": tok_rev}).status_code, 401)

            # Cab A ne peut pas lire une PME hors périmètre (403)
            tok_a = m._sign_cabinet_session_token("a@cab.sn", ["221770009711"])
            self.assertEqual(
                self.client.get("/api/comptable/auditer-dossier?telephone=221770009799", cookies={"growth_partner_auth": tok_a}).status_code,
                403,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
