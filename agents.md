# Regole Interne per l'IA — Progetto Bazzite Shortcuts Manager (BSM)

Queste istruzioni sono **sempre attive** per qualsiasi conversazione avviata in questo workspace.

## 1. Contesto del Progetto
* **Progetto:** **Bazzite Shortcuts Manager (BSM)** (`org.bazzite.ShortcutsManager`), repository GitHub: `https://github.com/AlbiB97/bazzite-shortcuts-manager`.
* **Cartella di lavoro principale:** `/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.4`
* **Sorgenti sbloccati:** Tutti i file sorgente del pacchetto `.pyz` sono estratti in chiaro dentro `bsm-4.0.4/sources/`. **Modifica sempre i file dentro `sources/`**, mai solo il `.pyz`.
* **App Mobile Separata Scartata:** L'app Android nativa separata è stata abbandonata perché superflua; usa esclusivamente l'interfaccia web integrata `sources/mobile.html` (`:8765`), il plugin Decky (`sources/decky/`) e le scorciatoie controller.
* **Avvertenza NTFS:** Il disco `/run/media/Albus/4C5AEBDD5AEBC236` normalizza i nomi dei file in minuscolo su disco. Lo script `build_release.py` usa `canonical_pyz_paths.json` per ripristinare i nomi case-sensitive ufficiali dentro il `.pyz`.

## 2. Procedura Obbligatoria per l'IA ad Ogni Aggiornamento
Ogni volta che applichi una modifica al progetto BSM, **devi sempre**:
1. **Modificare i sorgenti** dentro `bsm-4.0.4/sources/`.
2. **Ricostruire e verificare il `.pyz` e lo `.zip`** eseguendo:
   ```bash
   /usr/bin/python3 "/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.4/build_release.py"
   ```
   *(usa `--version X.Y.Z` se viene incrementata la versione)*.
3. **Aggiornare la sezione Changelog per GitHub:**
   * Aggiungi la descrizione delle modifiche effettuate in cima a **`bsm-4.0.4/changelog.md`**.
   * Aggiorna la tabella/lista nella sezione **`## 📋 Registro degli Aggiornamenti (Changelog)`** dentro **`bsm-4.0.4/readme.md`** (visibile nella pagina principale di GitHub).
4. **Sincronizzare con GitHub:**
   * Esegui `git add -A`, `git commit -m "..."` e `git push origin main` nella cartella `bsm-4.0.4`.
