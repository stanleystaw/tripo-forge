# tripo-forge

Usine de génération d'assets 3D (GLB) via Tripo H3.0 — 100% gratuit, automatisée.

- `register_account.py` — crée un compte Tripo jetable (guerrillamail + Playwright)
- `gen_assets.py` — text_to_model → GLB + couvertures
- `rig_character.py` — auto-rigging biped (squelette)
- `prompts.json` — file d'attente des assets
- Workflow **Forge** : N jobs parallèles, chacun = 1 compte neuf + 5 assets, artifacts GLB.
