# Bazzite Shortcuts Manager 4.0.5

Manage shortcuts for controllers, keyboard and SSH from a dedicated KDE Plasma desktop window. Optional Decky and LAN Web interfaces use the same saved mappings.

## Start

1. Extract this ZIP and open `Bazzite-Shortcuts-Manager-4.0.5.pyz` in KDE (opens in its own dedicated desktop window).
2. Open **Install & updates**. Select the features and input methods you want, then choose **Install selected components**.
3. Choose **Install KDE Application** to add one permanent launcher. You can then delete the downloaded ZIP and extracted files.
4. Open **Action aliases**, **Controller shortcuts** or **Keyboard shortcuts** to configure shortcuts. Select **Save**.

### Easy Update for Existing Users (`v4.0.3` / `v4.0.4` → `v4.0.5`)

* **Metodo 1 (1-Click diretto dal nuovo `.pyz`):** Apri `Bazzite-Shortcuts-Manager-4.0.5.pyz` e clicca il pulsante **`Update Installed Manager Now (1-Click)`** che compare subito in alto in **Overview** (oppure in **Install & updates**).
* **Metodo 2 (Da BSM già installato):** Apri il tuo BSM attuale, vai in **Install & updates → Update the complete Manager** e seleziona **`bsm-4.0.5.zip`** (già pronto nella cartella del progetto e su GitHub) oppure `Bazzite-Shortcuts-Manager-4.0.5.pyz`.
* **Metodo 3 (Da Terminale / Git):**
  ```bash
  python3 build_release.py --install
  # oppure direttamente:
  ./bazzite-shortcuts-manager-4.0.5.pyz --update
  ```
Tutti i componenti installati (inclusi Decky e LAN Web) vengono aggiornati insieme preservando tutte le impostazioni e scorciatoie salvate.

The **Preferred Controller** is set only under **Controller shortcuts** (Steam Controller by default). Its mappings appear first in KDE, LAN Web and Decky. The Decky **View Mappings** page can scroll through every saved entry, with on-screen scroll controls and L1/R1 controller switching.

See [documentation/readme.md](documentation/readme.md) for short guides on daily use, SSH, installation and recovery.

---

## 🛠️ Sviluppo Collaborativo & Compilazione (Git / GitHub)

Tutti i file sorgente che compongono l'applicazione sono estratti in chiaro nella cartella **[`sources/`](sources/)** per lavorare insieme tramite Git:

* **Modificare il codice:** edita direttamente i file dentro `sources/` (es. `sources/manager.py`, `sources/ui.html`, `sources/mobile.html`, `sources/lan_server.py`).
* **Testare al volo senza ricompilare:**
  ```bash
  python3 sources/__main__.py
  ```
* **Ricostruire e verificare il pacchetto `.pyz` e lo `.zip` di release:**
  ```bash
  python3 build_release.py
  ```
* **Cambiare versione in automatico (es. `4.0.5`):**
  ```bash
  python3 build_release.py --version 4.0.5
  ```
* **Guida completa per sviluppatori e IA:** vedi **[`guida_progetto_e_git.md`](guida_progetto_e_git.md)** e **[`agents.md`](agents.md)**.

---

## 📋 Registro degli Aggiornamenti (Changelog)

> *Questa sezione viene aggiornata automaticamente ad ogni modifica. Per lo storico completo e dettagliato consulta **[`changelog.md`](changelog.md)**.*

| Data | Versione | Descrizione delle Modifiche |
| :--- | :--- | :--- |
| **2026-11-21** | **`v4.0.5`** | **Finestra Desktop Dedicata & Aggiornamento Rapido 1-Click:** BSM su PC ora si apre in una finestra desktop dedicata nativa Qt6 (`PySide6.QtWebEngineWidgets` con fallback app-mode) invece che nel browser generico; aggiunto aggiornamento 1-Click diretto dal pacchetto in esecuzione (`/api/update/self` e CLI `--update` / `build_release.py --install`), supporto `.zip` e `.pyz` nell'Update Manager, eliminazione delle richieste `sudo` ridondanti durante gli aggiornamenti e pacchetto `bsm-4.0.5.zip` incluso direttamente nel repository GitHub. |
| **2026-11-21** | **`v4.0.4` (Git Setup)** | Estratti in chiaro tutti i 61 file sorgente in `sources/`, aggiunto `build_release.py` con validazione automatica `.pyz`/`.zip`, configurate le regole interne sempre attive per l'IA (`.agents/rules/bsm-workflow.md` e `agents.md`) e creato il registro aggiornamenti [`changelog.md`](changelog.md). |
| **2026-11-21** | **`v4.0.4`** | Aggiunto catalogo JSON su SSH (`bsm-action --catalog-json`), supporto Bearer token su LAN Web (`:8765`), cooldown rapido `0.35s` per azioni audio/clipboard e allineamento del controller preferito su Desktop, LAN Web e Decky. |
