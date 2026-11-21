# Bazzite Shortcuts Manager 4.0.4

Manage shortcuts for controllers, keyboard and SSH from KDE Plasma. Optional Decky and LAN Web interfaces use the same saved mappings.

## Start

1. Extract this ZIP and open `Bazzite-Shortcuts-Manager-4.0.4.pyz` in KDE.
2. Open **Install & updates**. Select the features and input methods you want, then choose **Install selected components**.
3. Choose **Install KDE Application** to add one permanent launcher. You can then delete the downloaded ZIP and extracted files.
4. Open **Action aliases**, **Controller shortcuts** or **Keyboard shortcuts** to configure shortcuts. Select **Save**.

For updates, select a newer complete release ZIP under **Install & updates → Update Manager**. Installed components, including optional interfaces, are updated together. Settings are preserved.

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
| **2026-11-21** | **`v4.0.4` (Git Setup)** | Estratti in chiaro tutti i 61 file sorgente in `sources/`, aggiunto `build_release.py` con validazione automatica `.pyz`/`.zip`, configurate le regole interne sempre attive per l'IA (`.agents/rules/bsm-workflow.md` e `agents.md`) e creato il registro aggiornamenti [`changelog.md`](changelog.md). |
| **2026-11-21** | **`v4.0.4`** | Aggiunto catalogo JSON su SSH (`bsm-action --catalog-json`), supporto Bearer token su LAN Web (`:8765`), cooldown rapido `0.35s` per azioni audio/clipboard e allineamento del controller preferito su Desktop, LAN Web e Decky. |
