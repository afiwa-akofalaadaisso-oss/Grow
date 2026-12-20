# Gemini API Guidelines

- Before writing or modifying Gemini API code, consult the `geminiDocs` MCP server (`gemini_search_docs` / `gemini_get_doc`) or `https://aistudio.google.com/llms.txt`.
- Always use the current Google Gen AI SDK (`google-genai` for Python, `@google/genai` for TypeScript/JavaScript). Never use legacy SDKs (`google-generativeai` or `@google/generative-ai`).
- For Gemini Live API (`gemini-3.1-flash-live-preview` and newer), configure `NON_BLOCKING` tool declarations, never `await` tool execution inside the `session.receive()` loop, and use `realtime_input_config` (`AutomaticActivityDetection`) and `SessionResumptionConfig` for resilient streaming.
- Use current recommended models (see https://aistudio.google.com/docs/models) and avoid deprecated models.

# Live Audio & System Stability Lock

- **Warn Before Touching Live**: Never modify `chat_grow/live_pipecat_agent.py` (audio pump, `48000 Hz`, 10 ms fade-in, VAD, Gemini Live loop, LiveKit adapter) or the Live WebRTC/Audio sections of `chat_grow/templates/dashboard.html` without explicitly warning the user first, explaining the system-wide repercussions, and getting explicit approval.
- **Mandatory Lock Checks**: After any approved change touching Live or the 8 pillars, always run `python tests/test_live_sales_lock.py`, `python tests/test_live_all_pillars_lock.py`, and `python tests/audit_official_doc_100.py` before committing.
