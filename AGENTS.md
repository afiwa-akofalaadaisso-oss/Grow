# Gemini API Guidelines

- Before writing or modifying Gemini API code, consult the `geminiDocs` MCP server (`gemini_search_docs` / `gemini_get_doc`) or `https://aistudio.google.com/llms.txt`.
- Always use the current Google Gen AI SDK (`google-genai` for Python, `@google/genai` for TypeScript/JavaScript). Never use legacy SDKs (`google-generativeai` or `@google/generative-ai`).
- For Gemini Live API (`gemini-3.1-flash-live-preview` and newer), configure `NON_BLOCKING` tool declarations, never `await` tool execution inside the `session.receive()` loop, and use `realtime_input_config` (`AutomaticActivityDetection`) and `SessionResumptionConfig` for resilient streaming.
- Use current recommended models (see https://aistudio.google.com/docs/models) and avoid deprecated models.
