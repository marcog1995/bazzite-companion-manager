# 📋 Registro degli Aggiornamenti (Changelog) — Bazzite Shortcuts Manager

> *Questo documento viene aggiornato automaticamente dall'IA e dai collaboratori ad ogni modifica del progetto per tenere traccia chiara dell'evoluzione di **Bazzite Shortcuts Manager (BSM)** su GitHub.*

---

## [v4.0.5 — Finestra Desktop Dedicata su PC & Aggiornamento Rapido 1-Click] — 21 Novembre 2026

### Finestra Desktop Dedicata su PC (`sources/manager.py`, `sources/release_manager.py`, `sources/ui.html`)
* **Finestra Nativa Qt6 (`PySide6.QtWebEngineWidgets` / `PyQt6`):**
  * Su PC Bazzite, BSM non si apre più in una scheda del browser generico ma in una **finestra desktop dedicata** con titolo `Bazzite Shortcuts Manager 4.0.5`, icona ufficiale (`assets/bsm-icon.png`), `DesktopFileName` / `StartupWMClass=bazzite-shortcuts-manager` integrati con KDE Plasma, tema scuro nativo (`#10141c`), accesso diretto agli appunti di sistema e finestra di dialogo KDE nativa per il salvataggio dei PDF e dei profili esportati.
  * Chiudendo la finestra con la `X` o cliccando **Exit manager**, il server locale `127.0.0.1` termina automaticamente senza lasciare processi in background.
  * Aggiunto fallback automatico in modalità finestra standalone (`--app=URL`) per browser Chromium/Chrome/Brave (nativi o Flatpak) e opzione CLI `--browser` qualora si volesse forzare l'apertura nel browser di sistema.

### Aggiornamento Semplificato per Chi Ha Già BSM Installato (`sources/update_install.py`, `sources/manager.py`, `sources/ui.html`, `build_release.py`)
* **Aggiornamento 1-Click senza selezionare file (`/api/update/self`):**
  * Aprendo il nuovo `bazzite-shortcuts-manager-4.0.5.pyz` su un PC con una versione precedente installata, compare subito un banner **1-Click Update Available** in **Overview** (e il pulsante dedicato in **Install & updates**) per aggiornare l'app KDE permanente e tutti i componenti installati con un solo clic.
* **Supporto sia `.zip` che `.pyz` nell'Update Manager:**
  * Il selettore file in **Install & updates → Update the complete Manager** accetta ora sia il pacchetto `bsm-4.0.5.zip` (incluso direttamente anche nel repository GitHub) sia l'eseguibile `bazzite-shortcuts-manager-4.0.5.pyz`.
* **Aggiornamento da Terminale in 1 comando:**
  * Aggiunti i comandi `./bazzite-shortcuts-manager-4.0.5.pyz --update` e `python3 build_release.py --install`.
* **Eliminazione richieste `sudo` ridondanti in aggiornamento (`install-components.py`, `decky_installer.py`):**
  * Durante `--upgrade`, se i file di sistema (`keyboard_hotkeys.py`, regole `sudoers` e file runtime del plugin Decky) sono già installati e invariati, non viene richiesta inutilmente la password `sudo`.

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
