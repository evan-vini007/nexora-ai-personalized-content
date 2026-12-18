# Browser tests for the NEXORA pages

Real clicks in headless Chrome (or Edge) through the DevTools protocol;
no extra packages beyond `websockets`. Each run starts its own server on
port 5001 with a throwaway history database, so your own history is
never touched.

```bash
python tools/ui_test/scenarios.py     # fast: rule-based answers, verifier off (about 2 min)
python tools/ui_test/real_models.py   # the real models (Ollama + verifier), about 5 min
python tools/ui_test/theme_check.py   # colours, text contrast and overflow on every page at 4 sizes
```

Screenshots are written to `tools/ui_test/shots/`. Set
`NEXORA_TEST_BROWSER` to a browser executable if it is not found.
