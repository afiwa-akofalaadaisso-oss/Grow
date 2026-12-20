"""Tests de verrouillage global — garantit la non-régression de tous les piliers & correctifs Live."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = (ROOT / "chat_grow" / "live_pipecat_agent.py").read_text(encoding="utf-8")
MAIN = (ROOT / "chat_grow" / "main.py").read_text(encoding="utf-8")
DASH = (ROOT / "chat_grow" / "templates" / "dashboard.html").read_text(encoding="utf-8")
DOC = ROOT / "DOCUMENT_OFFICIEL_GROWTH.md"


def test_official_doc_present():
    assert DOC.exists(), "DOCUMENT_OFFICIEL_GROWTH.md manquant"
    txt = DOC.read_text(encoding="utf-8")
    for sec in ("Encaissements", "Frais Marchands", "Virements Internes", "Charges d'Exploitation"):
        assert sec in txt, f"Section manquante dans DOCUMENT_OFFICIEL_GROWTH.md : {sec}"


def test_live_audio_48k_and_vad_locked():
    assert "rtc.AudioSource(48000, 1, queue_size_ms=1000)" in AGENT
    assert "samples_per_channel=960" in AGENT
    assert "frame_bytes = 1920" in AGENT
    assert "START_SENSITIVITY_HIGH" in AGENT
    assert "silence_duration_ms=450" in AGENT
    assert 'ev.get("type") == "justificatif_uploaded"' in AGENT
    assert "await sess.send_realtime_input(audio_stream_end=True)" in AGENT
    assert "self._cold_start = True" in AGENT
    assert "n_ramp = min(480, s_arr.size)" in AGENT
    assert "self._in_odd_byte" in AGENT
    assert "m.type === 'pong'" in DASH
    assert "except (Exception, asyncio.CancelledError):" in AGENT


def test_pillars_tools_and_fees_locked():
    for fn_name in (
        "enregistrer_vente_direct",
        "consulter_soldes_direct",
        "enregistrer_depense_direct",
        "enregistrer_transfert_direct",
        "enregistrer_immobilisation_direct",
        "consulter_immobilisations_direct",
        "consulter_charges_direct",
        "consulter_notifications_direct",
        "configurer_canal_ou_solde_direct",
        "interroger_donnees_growth_direct",
        "enregistrer_carnet_direct",
        "regler_dette_ou_creance_direct",
    ):
        assert f'name="{fn_name}"' in AGENT, f"Outil manquant : {fn_name}"
    assert "Immobilisations" in DOC.read_text(encoding="utf-8")
    assert "Immobilisations →" in DASH
    assert 'line_im.get("amort_cumule")' in AGENT
    for av_type in ("AVANCE_CLIENT", "AVANCE_FOURNISSEUR", "AVANCE_SALAIRE"):
        assert av_type in AGENT, f"Type avance manquant : {av_type}"
    assert "_preloaded_txs" in AGENT
    assert "AVANCES & ACOMPTES (4191/4091/421)" in AGENT
    assert "PÉRIMÈTRE STRICT (FINANCE, COMPTABILITÉ & GESTION PME UNIQUEMENT)" in AGENT
    assert "CHAMPS DU STOCK FIXES" in AGENT
    assert "frais_marchand_config" in MAIN
    assert "frais_marchand_config" in AGENT
    assert '"compte_syscohada": "631"' in MAIN
    assert '"compte_syscohada": "631"' in AGENT


def test_live_ui_and_ios_audio_locked():
    assert 'id="gvlReminderMenu"' in DASH
    assert "w-72 h-72 md:w-80 md:h-80" in DASH
    assert "const N = 1050;" in DASH
    assert "publishDefaults: { dtx: false, red: true }" in DASH
    assert "if (_gvlIsIos)" in DASH and "_unlockVocalChimeAudio" in DASH
    assert "msg.type === 'llm_start'" in DASH
    assert "gvlBtnDesktopClip" in DASH
    assert "gvlJustifFileInput" in DASH


if __name__ == "__main__":
    test_official_doc_present()
    test_live_audio_48k_and_vad_locked()
    test_pillars_tools_and_fees_locked()
    test_live_ui_and_ios_audio_locked()
    print("ALL_GROWTH_PILLARS_LOCK_TESTS_PASSED")
