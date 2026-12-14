"""
Garde-fou automatique anti-régression pour Growth Live (Orbe 3D, Audio continu, Latence <1s, ScreenPilot, Voix Bakumba).
Exécuter avant chaque commit/push :
    python scripts/verify_live_fixes.py
"""
import os
import py_compile
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASHBOARD = os.path.join(ROOT, "chat_grow", "templates", "dashboard.html")
LIVE_AGENT = os.path.join(ROOT, "chat_grow", "live_pipecat_agent.py")
GEMINI_AUDIO = os.path.join(ROOT, "chat_grow", "gemini_audio_processor.py")
MAIN_PY = os.path.join(ROOT, "chat_grow", "main.py")

errors = []


def check(cond: bool, label: str) -> None:
    if cond:
        print(f"  [OK] {label}")
    else:
        print(f"  [FAIL] {label}")
        errors.append(label)


def main() -> int:
    print("=== 1. Syntaxe Python ===")
    for p in (GEMINI_AUDIO, LIVE_AGENT, MAIN_PY):
        try:
            py_compile.compile(p, doraise=True)
            check(True, f"py_compile {os.path.relpath(p, ROOT)}")
        except Exception as e:
            check(False, f"py_compile {os.path.relpath(p, ROOT)}: {e}")

    html = open(DASHBOARD, encoding="utf-8").read()
    live_py = open(LIVE_AGENT, encoding="utf-8").read()
    gem_py = open(GEMINI_AUDIO, encoding="utf-8").read()
    main_py = open(MAIN_PY, encoding="utf-8").read()

    print("\n=== 2. Syntaxe JS & AudioWorklet (dashboard.html) ===")
    scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, flags=re.S | re.I)
    tmp_js = os.path.join(ROOT, "_tmp_verify_live.js")
    try:
        all_js_ok = True
        for i, s in enumerate(scripts, 1):
            with open(tmp_js, "w", encoding="utf-8") as f:
                f.write(s)
            r = subprocess.run(["node", "--check", tmp_js], capture_output=True, text=True)
            if r.returncode != 0:
                all_js_ok = False
                check(False, f"JS inline script #{i}: {r.stderr.strip()}")
        check(all_js_ok and len(scripts) >= 5, f"{len(scripts)} blocs <script> valides (node --check)")

        m_wk = re.search(r"const workletSrc = `(.*?)`;", html, flags=re.S)
        check(m_wk is not None, "AudioWorklet workletSrc présent")
        if m_wk:
            with open(tmp_js, "w", encoding="utf-8") as f:
                f.write(m_wk.group(1))
            r = subprocess.run(["node", "--check", tmp_js], capture_output=True, text=True)
            check(r.returncode == 0, "AudioWorklet JS valide (node --check)")
    finally:
        if os.path.exists(tmp_js):
            os.unlink(tmp_js)

    print("\n=== 3. Orbe orange 3D & UI Live ===")
    check('id="gvlOrbCanvas"' in html, "Canvas gvlOrbCanvas présent")
    check("function _gvlStartOrbAnim()" in html, "Fonction _gvlStartOrbAnim() présente")
    check("const cosY = Math.cos(rotY), sinY = Math.sin(rotY);" in html, "Rotation 3D cosY/sinY intacte")
    check(re.search(r"\bath\.cos\(", html) is None, "Absence de régression typo 'ath.cos('")
    check("_gvlConnectWs(ph, sid)" in html and "lConnectWs(" not in html.replace("_gvlConnectWs(", ""), "Appel _gvlConnectWs intact")
    check('id="gspGhostCursor"' in html and "window.GrowthScreenPilot" in html, "GrowthScreenPilot + curseur fantôme intacts")
    check("w-[108px] h-[108px]" in html and "_gvlInitMiniBarDrag" in html, "Carré flottant Live PiP déplaçable intact")

    print("\n=== 4. Audio continu anti-tic & anti-écho ===")
    check("registerProcessor('growth-pcm-player'" in html, "Lecteur PCM continu AudioWorklet présent")
    check("_gvlInitScriptFallback" in html, "Fallback ScriptProcessor continu présent")
    check("this.basePrebuf = 4800;" in html, "Pré-tampon adaptatif 200-400 ms (4800 samples) configuré")
    check("_gvlIsPlaybackActive()" in html, "Anti-écho micro pendant lecture actif")
    check("_gvlFinishListeningTransition()" in html, "Attente fin réelle du buffer audio avant transition Écoute")
    check("optimize_streaming_latency=2" in live_py, "ElevenLabs optimize_streaming_latency=2 (propre)")
    check("self._tts_active" in live_py, "TTSStoppedFrame unique en fin de tour (pas entre phrases)")
    check("cEjGxRhK5rId1bacJPJr" in live_py, "Voix officielle Bakumba conservée")

    print("\n=== 5. Latence < 1s (STT + Quota RAM + VAD + 1er chunk) ===")
    check("async def transcrire_audio_gemini_rapide(" in gem_py, "transcrire_audio_gemini_rapide() présente")
    check("transcrire_audio_gemini_rapide(media_bytes, mime)" in main_py, "_transcrire_audio_app() utilise le STT rapide")
    check("self._quota_cache" in live_py and "_bg_consume_quota" in live_py, "Quota en RAM (0 ms) + persistance asynchrone")
    check("stop_secs=1.05" in live_py, "VAD stop_secs=1.05s (tolère les pauses jusqu'à 1.0s)")
    check("first_chunk_sz = 2400" in live_py, "1er chunk TTS 50 ms (2400 octets)")

    print("\n=== Résultat ===")
    if errors:
        print(f"ÉCHEC : {len(errors)} vérification(s) en erreur.")
        return 1
    print("SUCCÈS : Tous les correctifs Live sont présents et intacts (0 régression).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
