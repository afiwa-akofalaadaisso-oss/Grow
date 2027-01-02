import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "chat_grow") not in sys.path:
    sys.path.insert(0, str(ROOT / "chat_grow"))

import chat_grow.database as db  # noqa: E402
import chat_grow.expert_assistant as ea  # noqa: E402
import chat_grow.main as main_app  # noqa: E402


class _FakeResp:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, rows, fail=False):
        self._rows = rows
        self._fail = fail
        self._filters = []

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col, val):
        self._filters.append(("neq", col, val))
        return self

    def gte(self, *_args, **_kwargs):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def execute(self):
        if self._fail:
            raise RuntimeError("Supabase unavailable")
        matched = []
        for r in self._rows:
            ok = True
            for op, col, val in self._filters:
                if op == "eq" and str(r.get(col)) != str(val):
                    ok = False
                elif op == "neq" and str(r.get(col)) == str(val):
                    ok = False
            if ok:
                matched.append(dict(r))
        return _FakeResp(matched)


class _FakeSupabase:
    def __init__(self, tables, fail=False):
        self.tables = tables
        self.fail = fail

    def table(self, name):
        return _FakeQuery(self.tables.get(name, []), fail=self.fail)


class Lot3CancelledFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.mkdtemp(prefix="grow_lot3_cancel_filter_")
        cls._orig_db_path = db.SQLITE_DB_PATH
        cls._orig_wake_worker = db._wake_sync_worker
        cls._test_db_path = os.path.join(cls._tmp_dir, "test_cancel_filter.db")
        db.SQLITE_DB_PATH = cls._test_db_path
        if "database" in sys.modules:
            sys.modules["database"].SQLITE_DB_PATH = cls._test_db_path
        db._wake_sync_worker = lambda: None
        db.init_local_sqlite()

    @classmethod
    def tearDownClass(cls):
        db.SQLITE_DB_PATH = cls._orig_db_path
        if "database" in sys.modules:
            sys.modules["database"].SQLITE_DB_PATH = cls._orig_db_path
        db._wake_sync_worker = cls._orig_wake_worker
        shutil.rmtree(cls._tmp_dir, ignore_errors=True)

    def setUp(self):
        conn = db.get_sqlite_conn()
        conn.execute("DELETE FROM transactions")
        conn.commit()
        conn.close()
        self.ent_id = "11111111-1111-1111-1111-111111111111"
        self.today = datetime.now().strftime("%Y-%m-%d")

    def test_01_filter_active_transactions_variants(self):
        rows = [
            {"id": "t1", "statut_validation": "VALIDE_PME", "montant_fcfa": 10000},
            {"id": "t2", "statut_validation": "ANNULE", "montant_fcfa": 50000},
            {"id": "t3", "statut_validation": "ANNULÉ", "montant_fcfa": 75000},
            {"id": "t4", "statut_validation": "annulé", "montant_fcfa": 20000},
        ]
        res = main_app.filter_active_transactions(rows)
        self.assertEqual([r["id"] for r in res], ["t1"])
        self.assertEqual(main_app.filter_active_transactions([]), [])

    def test_02_expert_assistant_solde_ventes_score_exclude_cancelled(self):
        tx_rows = [
            {
                "id": "t_ok",
                "entreprise_id": self.ent_id,
                "date_operation": self.today,
                "created_at": f"{self.today}T10:00:00",
                "libelle": "Vente active",
                "compte_syscohada": "701",
                "type_flux": "ENTREE",
                "est_professionnel": True,
                "montant_fcfa": 15000,
                "source_paiement": "ESPECES",
                "statut_validation": "VALIDE_PME",
            },
            {
                "id": "t_c1",
                "entreprise_id": self.ent_id,
                "date_operation": self.today,
                "created_at": f"{self.today}T11:00:00",
                "libelle": "Vente annulée ascii",
                "compte_syscohada": "701",
                "type_flux": "ENTREE",
                "est_professionnel": True,
                "montant_fcfa": 90000,
                "source_paiement": "ESPECES",
                "statut_validation": "ANNULE",
            },
            {
                "id": "t_c2",
                "entreprise_id": self.ent_id,
                "date_operation": self.today,
                "created_at": f"{self.today}T12:00:00",
                "libelle": "Vente annulée accent",
                "compte_syscohada": "701",
                "type_flux": "ENTREE",
                "est_professionnel": True,
                "montant_fcfa": 45000,
                "source_paiement": "ESPECES",
                "statut_validation": "ANNULÉ",
            },
        ]
        sp = _FakeSupabase({"transactions": tx_rows, "dettes_creances": []})

        solde_txt = ea.executer_consultation_donnees_locale("quel est mon solde en caisse", self.ent_id, sp)
        self.assertIn("15.000", solde_txt)
        self.assertNotIn("150.000", solde_txt)

        ventes_txt = ea.executer_consultation_donnees_locale("combien j'ai vendu aujourd'hui", self.ent_id, sp)
        self.assertIn("15.000", ventes_txt)
        self.assertIn("1", ventes_txt)

        score_txt = ea.executer_consultation_donnees_locale("quel est mon score bancaire", self.ent_id, sp)
        self.assertIsNotNone(score_txt)
        self.assertIn("15.000", score_txt)

    def test_03_expert_assistant_empty_and_supabase_unavailable_fallback(self):
        # Empty Supabase
        sp_empty = _FakeSupabase({"transactions": [], "dettes_creances": []})
        ventes_empty = ea.executer_consultation_donnees_locale("ventes aujourd'hui", self.ent_id, sp_empty)
        self.assertIn("0 FCFA", ventes_empty)

        # Supabase raises -> fallback SQLite still excludes ANNULE / ANNULÉ
        conn = db.get_sqlite_conn()
        conn.execute(
            "INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, est_professionnel, montant_fcfa, source_paiement, statut_validation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("loc_ok", self.ent_id, self.today, "Vente locale", "701", "ENTREE", 1, 12000, "ESPECES", "VALIDE_PME"),
        )
        conn.execute(
            "INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, est_professionnel, montant_fcfa, source_paiement, statut_validation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("loc_c1", self.ent_id, self.today, "Annule locale", "701", "ENTREE", 1, 88000, "ESPECES", "ANNULE"),
        )
        conn.execute(
            "INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, est_professionnel, montant_fcfa, source_paiement, statut_validation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("loc_c2", self.ent_id, self.today, "Annulé locale", "701", "ENTREE", 1, 33000, "ESPECES", "ANNULÉ"),
        )
        conn.commit()
        conn.close()

        sp_fail = _FakeSupabase({}, fail=True)
        ventes_fb = ea.executer_consultation_donnees_locale("combien j'ai vendu aujourd'hui", self.ent_id, sp_fail)
        self.assertIn("12.000", ventes_fb)
        self.assertNotIn("133.000", ventes_fb)

        solde_none = ea.executer_consultation_donnees_locale("mon solde", self.ent_id, None)
        self.assertIn("12.000", solde_none)


if __name__ == "__main__":
    unittest.main(verbosity=2)
