---
trigger: always_on
description: Guida interna obbligatoria per l'IA sul progetto Bazzite Shortcuts Manager (BSM), architettura, compilazione e aggiornamento automatico del Changelog su GitHub.
---

# Regole Interne per l'IA — Progetto Bazzite Shortcuts Manager (BSM)

Queste istruzioni sono **sempre attive** per qualsiasi conversazione avviata in questo workspace. Seguile rigorosamente in ogni intervento.

---

## 1. Contesto e Obiettivo del Progetto

* **Progetto:** **Bazzite Shortcuts Manager (BSM)** (`org.bazzite.ShortcutsManager`), sviluppato su Bazzite Linux in collaborazione su GitHub (`git@github.com:AlbiB97/bazzite-shortcuts-manager.git`).
* **Cosa fa BSM:** Gestisce da un'unica applicazione desktop KDE Plasma (e opzionalmente via **Decky Loader** in Steam Game Mode e **LAN Web** sulla porta `:8765`) le scorciatoie per:
  * **Controller** (`Steam Controller`, `DualSense`, `DualShock 4`, `Xbox`)
  * **Tastiera** (`hotkeys.json`)
  * **Alias SSH & Azioni Rapide** (`~/.local/share/bazzite-shortcuts-manager/bin/bsm-action`)
  * **Moduli di sistema Bazzite:** Audio/Media, Profili Display & HDR, Session Switch (`KDE Plasma <-> Steam Game Mode`), Clipboard Bridge, Power, Bluetooth/Wi-Fi e Custom Actions.
* **Scelte Architetturali Importanti:**
  * **Niente App Mobile Nativa Separata:** L'idea di un'app Android separata è stata **definitivamente scartata** perché superflua rispetto alla **LAN Web (`mobile.html` su `:8765`)**, al plugin **Decky** e alle combo del controller già presenti in BSM. Non proporre né ricreare app mobile separate; qualsiasi miglioramento mobile va fatto dentro `sources/mobile.html` o `sources/lan_server.py`.

---

## 2. Dove si Trova il Codice e Come Modificarlo

> [!IMPORTANT]
> **NON modificare mai direttamente il file binario `.pyz` senza passare da `sources/`!**

1. **Cartella del Repository Git:**
   `/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.4`
2. **Sorgenti in chiaro (`sources/`):**
   Tutti i file sorgente che compongono l'eseguibile `.pyz` si trovano dentro `bsm-4.0.4/sources/`:
   * `sources/__main__.py` — Entrypoint dell'app desktop
   * `sources/manager.py` — Logica principale, API, cataloghi azioni, gestione controller/tastiera/alias
   * `sources/ui.html` — Interfaccia grafica desktop (KDE)
   * `sources/mobile.html` — Interfaccia web mobile LAN (`:8765`)
   * `sources/lan_server.py` & `sources/lan_auth.py` — Server HTTP LAN e autenticazione
   * `sources/release_manager.py` & `sources/update_install.py` — Validazione `.pyz`/`.zip`, installazione launcher KDE e Update Manager
   * `sources/decky/bazziteshortcutsmanager/` — Plugin Decky Loader (`main.py`, `bridge.py`, `dist/index.js`, `package.json`, `plugin.json`)
   * `sources/bazzite-complete/` — Script di `Bazzite-Toolkit` (`bin/bsm-action`, `bin/bsm_action_registry.py`, `audio-control`, `display_profiles.py`, `session-switch`, `steam-actions.py`, `clipboard_bridge.py`) e driver `Bazzite-Controller-Shortcuts`.
3. **Regola filesystem NTFS (`lowntfs-3g`):**
   Il disco `/run/media/Albus/4C5AEBDD5AEBC236` usa un mount NTFS case-insensitive che normalizza i nomi su disco in **minuscolo**.
   * Quando crei nuovi file o cartelle su disco, usa sempre nomi in **minuscolo**.
   * Se aggiungi un nuovo file dentro `sources/` che nel `.pyz` finale deve avere lettere maiuscole, registralo in `canonical_pyz_paths.json`.

---

## 3. Flusso di Lavoro Obbligatorio ad Ogni Modifica (Build + Changelog + GitHub)

Ogni volta che completi una modifica al codice o alla documentazione di BSM, **DEVI eseguire tutti i seguenti passaggi in ordine**:

1. **Sincronizzazione iniziale (se si inizia una nuova sessione di lavoro):**
   * Esegui `git pull --rebase` dentro `bsm-4.0.4` per scaricare eventuali modifiche fatte dal collaboratore su GitHub.
2. **Compilazione e Verifica del Pacchetto (`.pyz` e `.zip`):**
   * Dalla cartella `bsm-4.0.4`, esegui:
     ```bash
     /usr/bin/python3 build_release.py
     ```
     *(oppure `/usr/bin/python3 build_release.py --version X.Y.Z` se è stato richiesto un cambio di versione)*.
   * Assicurati che `build_release.py` stampi `OK! BSM v... compilato e verificato con successo` (che valida il pacchetto tramite `release_manager.inspect_archive`).
3. **Aggiornamento Obbligatorio del Changelog (su GitHub):**
   * Aggiorna **SEMPRE** entrambi i seguenti punti con la data odierna, la versione e una spiegazione chiara in italiano di cosa è stato modificato:
     1. La sezione **`## 📋 Registro degli Aggiornamenti (Changelog)`** in fondo a [`readme.md`](../../readme.md) (così è subito visibile nella home page del repository GitHub).
     2. Il file storico completo [`changelog.md`](../../changelog.md) aggiungendo in cima la nuova voce dettagliata (file toccati, nuove funzioni, bug risolti).
4. **Commit e Push su GitHub:**
   * Quando la modifica è pronta e testata, esegui `git add -A`, crea un commit descrittivo in italiano (`git commit -m "..."`) ed esegui `git push origin main` per tenere GitHub e il collaboratore sempre allineati.
