# 📋 Registro degli Aggiornamenti (Changelog) — Bazzite Shortcuts Manager

> *Questo documento viene aggiornato automaticamente dall'IA e dai collaboratori ad ogni modifica del progetto per tenere traccia chiara dell'evoluzione di **Bazzite Shortcuts Manager (BSM)** su GitHub.*

---

## [v4.0.4 — Setup Repository Git & Sorgenti in Chiaro] — 21 Novembre 2026

### Novità Architetturali & Collaborazione Git
* **Sorgenti estratti in chiaro (`sources/`):** Tutti i 61 file interni dell'eseguibile `bazzite-shortcuts-manager-4.0.4.pyz` (`manager.py`, `ui.html`, `mobile.html`, `lan_server.py`, `Decky`, `Bazzite-Toolkit`, `Bazzite-Controller-Shortcuts`) sono stati estratti in chiaro nella cartella `sources/` per permettere lo sviluppo collaborativo su GitHub con diff riga per riga.
* **Script di Build e Validazione (`build_release.py`):** Aggiunto lo script automatico che ricompila i sorgenti di `sources/` generando sia `bazzite-shortcuts-manager-4.0.4.pyz` sia lo `.zip` di release (`bsm-4.0.4.zip`), verificandone l'integrità tramite `release_manager.inspect_archive()` e supportando il bump automatico di versione (`--version X.Y.Z`).
* **Regole Interne Automatiche per l'IA (`.agents/rules/bsm-workflow.md` & `agents.md`):** Configurata la memoria permanente del workspace per Antigravity: ogni nuova chat conosce già la struttura del progetto, lo script di build e l'obbligo di aggiornare questo Changelog ad ogni modifica.
* **Fix Servizio LAN Porta `8765`:** Disabilitato il vecchio servizio utente locale `incolla-http.service` che occupava la porta `8765`, ripristinando il funzionamento nativo di `bazzite-shortcuts-lan.service` (**LAN Web**).

---

## [v4.0.4] — 21 Novembre 2026

### Miglioramenti Backend, LAN Web & SSH
* **LAN Web (`lan_server.py`):**
  * Supporto per autenticazione sia tramite cookie `bsm_session` sia tramite header token (`Authorization: Bearer <token>` / `X-BSM-Session`) e risposta JSON `/api/login` arricchita con `token`, `expiresIn` e `version`.
  * Cooldown differenziato in `/api/actions-test/run`: ridotto a **`0.35s`** per le azioni rapide `audio` e `clipboard` (mantenendo `2.0s` per le altre categorie).
* **Dispatcher SSH (`bsm-action`):**
  * Aggiunto il flag `--catalog-json` (`~/.local/share/bazzite-shortcuts-manager/bin/bsm-action --catalog-json`) che esporta in JSON strutturato tutte le azioni installate, lo stato della sessione (`Plasma` / `Game Mode`) e il `preferredController`.
* **Gestione Controller Preferito & Decky Loader:**
  * Sincronizzazione dell'ordine di visualizzazione dei controller partendo dal `preferred_controller` scelto su KDE Desktop, LAN Web e plugin Decky (**View Mappings** con scorrimento L1/R1).
