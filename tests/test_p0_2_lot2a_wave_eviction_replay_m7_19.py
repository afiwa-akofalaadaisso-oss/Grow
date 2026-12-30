"""Tests isolés MISSION 7-SEIZE OCTODECIES-QUINQUIES : Protection durable contre les rejeux Wave après éviction (>50 refs)."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow import database as db


class _FakeTableM719:
    def __init__(self, name: str, state: dict, flags: dict):
        self.name = name
        self.state = state
        self.flags = flags
        self._op = "select"
        self._eqs = {}
        self._ilikes = {}
        self._payload = None

    def select(self, *_a, **_kw):
        self._op = "select"
        return self

    def eq(self, col, val):
        self._eqs[col] = val
        return self

    def ilike(self, col, val):
        self._ilikes[col] = val
        return self

    def limit(self, *_a, **_kw):
        return self

    def order(self, *_a, **_kw):
        return self

    def range(self, *_a, **_kw):
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def upsert(self, payload):
        self._op = "upsert"
        self._payload = payload
        return self

    def execute(self):
        if self.name == "wave_abo_applied_refs" and self._op == "select":
            if self.flags.get("ref_net_err"):
                raise RuntimeError("Simulated Supabase network timeout on wave_abo_applied_refs")
            if self.flags.get("ref_perm_err"):
                raise RuntimeError("403 Forbidden: 42501 permission denied for table wave_abo_applied_refs")

        tbl = self.state.setdefault(self.name, [])
        if self.name == "entreprises":
            if self._op == "update" and isinstance(self._payload, dict):
                self.flags["ent_updates"] = int(self.flags.get("ent_updates", 0)) + 1
                for row in tbl:
                    if row.get("id") == self._eqs.get("id") and "donnees_onboarding" in self._payload:
                        row["donnees_onboarding"] = dict(self._payload["donnees_onboarding"])
                return type("R", (), {"data": tbl[:1]})()
            if self._ilikes:
                val = str(next(iter(self._ilikes.values()))).replace("%", "")
                matched = [dict(r) for r in tbl if val in str(r.get("telephone_whatsapp") or "")]
                return type("R", (), {"data": matched[:1]})()
            return type("R", (), {"data": [dict(r) for r in tbl[:1]]})()

        if self._op == "upsert" and isinstance(self._payload, dict):
            pk_val = self._payload.get("tx_ref")
            existing = next((r for r in tbl if r.get("tx_ref") == pk_val), None)
            if existing:
                existing.update(self._payload)
            else:
                tbl.append(dict(self._payload))
            return type("R", (), {"data": [dict(self._payload)]})()

        matched = [dict(r) for r in tbl if all(r.get(k) == v for k, v in self._eqs.items())] if self._eqs else [dict(r) for r in tbl]
        return type("R", (), {"data": matched})()


class _FakeSupabaseM719:
    def __init__(self, state: dict, flags: dict):
        self.state = state
        self.flags = flags

    def table(self, name: str):
        return _FakeTableM719(name, self.state, self.flags)


def run_eviction_replay_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m719_")
    tmp_db = os.path.join(tmpdir, "test_m719.db")
    orig_db_path = db.SQLITE_DB_PATH
    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()

    try:
        phone = "221771112233"
        # Simuler 55 renouvellements après wv_init_000 (donc wv_init_000 est évincé des 50 dernières refs)
        recent_50 = [f"wv_ren_{i:03d}" for i in range(6, 56)]
        assert "wv_init_000" not in recent_50 and len(recent_50) == 50

        state = {
            "entreprises": [
                {
                    "id": "ent-m719",
                    "telephone_whatsapp": phone,
                    "donnees_onboarding": {
                        "abonnement_valide": True,
                        "last_wave_tx_ref": "wv_ren_055",
                        "wave_tx_refs_applied": list(recent_50),
                        "voice_seconds_remaining": 330000,
                        "date_expiration_abonnement": "2030-07-15 00:00:00",
                        "supabase_sync_pending": False,
                    },
                }
            ],
            "wave_abo_applied_refs": [
                {"tx_ref": "wv_init_000", "phone": phone, "montant_fcfa": 3500.0, "status": "ACTIF"},
                {"tx_ref": "wv_ren_050", "phone": phone, "montant_fcfa": 3500.0, "status": "ACTIF"},
                {"tx_ref": "wv_mismatch_01", "phone": "221779999999", "montant_fcfa": 9500.0, "status": "ACTIF"},
            ],
            "abonnements_growth_remote": [
                {"tx_ref": "wv_init_000", "phone": phone, "plan": "Starter", "montant_fcfa": 3500.0, "operateur": "WAVE", "statut": "PAYE"},
            ],
            "wave_abo_reconciliation_queue": [],
        }
        flags = {"ref_net_err": False, "ref_perm_err": False, "ent_updates": 0}
        sp = _FakeSupabaseM719(state, flags)

        with patch.object(db, "_wake_sync_worker", return_value=None):
            # 1. Référence déjà présente dans les 50 dernières refs locales (wv_ren_050)
            old_payload_50 = {
                "last_wave_tx_ref": "wv_ren_050",
                "voice_seconds_remaining": 12000,
                "date_expiration_abonnement": "2027-01-01 00:00:00",
            }
            db.enregistrer_wave_reconciliation_pending("wv_ren_050", phone, 3500, "Starter", old_payload_50, sp=sp)
            res1 = db.reconcilier_wave_abo_queue(sp)
            assert res1["done"] == 1 and res1["failed"] == 0
            don1 = state["entreprises"][0]["donnees_onboarding"]
            assert don1["voice_seconds_remaining"] == 330000
            assert don1["date_expiration_abonnement"] == "2030-07-15 00:00:00"
            assert don1["last_wave_tx_ref"] == "wv_ren_055"
            assert flags["ent_updates"] == 0

            # 2, 3, 4 & 10. Référence ancienne (wv_init_000) évincée après 55 renouvellements, présente dans wave_abo_applied_refs
            old_payload_init = {
                "last_wave_tx_ref": "wv_init_000",
                "voice_seconds_remaining": 6000,
                "date_expiration_abonnement": "2026-02-01 00:00:00",
            }
            db.enregistrer_wave_reconciliation_pending("wv_init_000", phone, 3500, "Starter", old_payload_init, sp=sp)
            res2 = db.reconcilier_wave_abo_queue(sp)
            assert res2["done"] == 1 and res2["failed"] == 0
            don2 = state["entreprises"][0]["donnees_onboarding"]
            assert don2["voice_seconds_remaining"] == 330000
            assert don2["date_expiration_abonnement"] == "2030-07-15 00:00:00"
            assert don2["last_wave_tx_ref"] == "wv_ren_055"
            assert flags["ent_updates"] == 0
            assert sum(1 for r in state["abonnements_growth_remote"] if r["tx_ref"] == "wv_init_000") == 1

            # 5. Vérification Supabase indisponible (erreur réseau) -> ne réapplique pas, reste PENDING avec backoff
            db.enregistrer_wave_reconciliation_pending("wv_net_err_01", phone, 3500, "Starter", old_payload_init, sp=sp)
            flags["ref_net_err"] = True
            res5 = db.reconcilier_wave_abo_queue(sp, respect_backoff=True)
            flags["ref_net_err"] = False
            assert res5["failed"] == 1 and res5["done"] == 0
            assert state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"] == 330000
            assert flags["ent_updates"] == 0
            conn = sqlite3.connect(tmp_db)
            row5 = conn.execute("SELECT status, attempts, next_retry_at FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_net_err_01'").fetchone()
            conn.execute("DELETE FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_net_err_01'")
            conn.commit()
            conn.close()
            assert row5[0] == "PENDING" and row5[1] == 1 and row5[2] is not None
            state["wave_abo_reconciliation_queue"] = [r for r in state["wave_abo_reconciliation_queue"] if r["tx_ref"] != "wv_net_err_01"]

            # 6. Erreur de permission Supabase -> ne réapplique pas, reste PENDING avec backoff
            db.enregistrer_wave_reconciliation_pending("wv_perm_err_01", phone, 3500, "Starter", old_payload_init, sp=sp)
            flags["ref_perm_err"] = True
            res6 = db.reconcilier_wave_abo_queue(sp, respect_backoff=True)
            flags["ref_perm_err"] = False
            assert res6["failed"] == 1 and res6["done"] == 0
            assert state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"] == 330000
            conn = sqlite3.connect(tmp_db)
            row6 = conn.execute("SELECT status, attempts, last_error FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_perm_err_01'").fetchone()
            conn.execute("DELETE FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_perm_err_01'")
            conn.commit()
            conn.close()
            assert row6[0] == "PENDING" and row6[1] == 1 and "42501" in row6[2]
            state["wave_abo_reconciliation_queue"] = [r for r in state["wave_abo_reconciliation_queue"] if r["tx_ref"] != "wv_perm_err_01"]

            # 8. Référence distante incohérente (WaveRefMismatchError) -> passe FAILED immédiatement, aucun écrasement
            db.enregistrer_wave_reconciliation_pending("wv_mismatch_01", phone, 3500, "Starter", old_payload_init, sp=sp)
            res8 = db.reconcilier_wave_abo_queue(sp, respect_backoff=True)
            assert res8["failed"] == 1 and res8["done"] == 0
            assert state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"] == 330000
            conn = sqlite3.connect(tmp_db)
            row8 = conn.execute("SELECT status, attempts FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_mismatch_01'").fetchone()
            conn.close()
            assert row8 == ("FAILED", 1), row8

            # 9. Chemin sync_onboarding_cb : bloqué pour wv_init_000 (ACTIF dans wave_abo_applied_refs), appelé pour wv_fresh_cb (absente)
            cb_calls = []
            db.enregistrer_wave_reconciliation_pending("wv_init_000", phone, 3500, "Starter", old_payload_init, sp=sp)
            res9a = db.reconcilier_wave_abo_queue(sp, sync_onboarding_cb=lambda ph, pl: cb_calls.append((ph, pl)))
            assert res9a["done"] == 1 and len(cb_calls) == 0

            # 7 & 9b. Référence distante réellement absente (wv_fresh_cb) -> payload appliqué via callback et enregistré
            fresh_payload = {
                "last_wave_tx_ref": "wv_fresh_cb",
                "voice_seconds_remaining": 336000,
                "date_expiration_abonnement": "2030-08-14 00:00:00",
            }
            db.enregistrer_wave_reconciliation_pending("wv_fresh_cb", phone, 3500, "Starter", fresh_payload, sp=sp)
            res7 = db.reconcilier_wave_abo_queue(sp, sync_onboarding_cb=lambda ph, pl: cb_calls.append((ph, pl)))
            assert res7["done"] == 1 and len(cb_calls) == 1
            assert cb_calls[0][1]["last_wave_tx_ref"] == "wv_fresh_cb"
            assert any(r["tx_ref"] == "wv_fresh_cb" and r["status"] == "ACTIF" for r in state["wave_abo_applied_refs"])
            assert any(r["tx_ref"] == "wv_fresh_cb" and r["statut"] == "PAYE" for r in state["abonnements_growth_remote"])

        print("ALL_M7_19_EVICTION_REPLAY_TESTS_PASSED=100%")
    finally:
        db.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = orig_db_path


if __name__ == "__main__":
    run_eviction_replay_tests()
