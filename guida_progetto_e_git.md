# Guida del Progetto, Contesto per l'IA e Collaborazione Git — Bazzite Shortcuts Manager (BSM)

> [!IMPORTANT]
> **Nota per l'IA (Antigravity / Nuove Chat):**
> Leggi questo file all'inizio di ogni nuova conversazione per avere il quadro completo dell'architettura di **Bazzite Shortcuts Manager (BSM v4.0.5+)**, delle scelte progettuali prese finora, di come sono organizzati i sorgenti nella cartella `sources/` e di come compilare il pacchetto `.pyz` e lo `.zip` di release.

---

## 1. Stato Attuale del Progetto & Scelte Prese

* **Nome Progetto:** **Bazzite Shortcuts Manager (BSM)** — Versione attuale: **`4.0.5`** (`org.bazzite.ShortcutsManager`).
* **Scopo:** Gestore unificato per **Bazzite Linux** (KDE Plasma Desktop + Steam Game Mode) che permette di configurare e sincronizzare scorciatoie da **Controller** (`Steam Controller`, `DualSense`, `DualShock 4`, `Xbox`), **Tastiera**, **Alias SSH** (`~/.local/share/bazzite-shortcuts-manager/bin/bsm-action`), **Plugin Decky Loader** e interfaccia **LAN Web** (`http://<IP_PC>:8765`).
* **Decisione sull'App Mobile (Archiviata/Scartata):**
  * Era stata valutata e testata un'app Android nativa separata, ma è stata **scartata** di comune accordo perché superflua e troppo complessa da mantenere rispetto alle funzioni già integrate in BSM (**LAN Web `mobile.html` sulla porta `:8765`**, **Plugin Decky** in Game Mode e **Scorciatoie Controller**).
  * **Nota tecnica risolta sul PC di Albus:** Un vecchio servizio locale del 9 novembre (`incolla-http.service` -> `/home/Albus/bin/server-incolla.py`) occupava la porta `8765` e incollava a schermo le richieste POST; è stato disabilitato (`systemctl --user disable --now incolla-http.service`) lasciando la porta `8765` libera per il servizio ufficiale `bazzite-shortcuts-lan.service`.
* **Idea futura da integrare direttamente in BSM Desktop (senza app esterna):**
  * Aggiungere in futuro nella scheda **LAN Web** di BSM Desktop un'opzione facoltativa 1-click per abilitare il **Wake-on-LAN** tramite `nmcli` sulla scheda di rete attiva e mostrare comodamente IP LAN / QR Code per aprire la Web App `http://<IP_PC>:8765` dal browser dello smartphone.

---

## 2. Struttura della Cartella `bsm-4.0.5` (Repository Git)

Per permettere a più sviluppatori (Alberto e il suo amico) e all'IA di lavorare insieme con **Git / GitHub** vedendo le modifiche riga per riga (diff), l'archivio eseguibile `.pyz` è stato estratto in chiaro nella sottocartella **`sources/`**:

```text
mughen/
├── bsm-4.0.5.zip                              # Pacchetto ZIP di release pronto per l'Update Manager di BSM
├── guida_progetto_e_git.md                    # Copia di questa guida nella cartella principale mughen
└── bsm-4.0.5/                                 # <-- REPOSITORY GIT PRINCIPALE
    ├── .git/                                  # Repository Git inizializzato (branch: main)
    ├── .gitignore
    ├── guida_progetto_e_git.md                # Questa guida (contesto IA + manuale Git)
    ├── build_release.py                       # Script che ricompila il .pyz e lo .zip a partire da sources/
    ├── canonical_pyz_paths.json               # Mappa dei percorsi case-sensitive ufficiali dentro il .pyz
    ├── bazzite-shortcuts-manager-4.0.5.pyz    # Eseguibile Python zipapp compilato
    ├── readme.md                              # Readme utente della release
    ├── assets/bsm-icon.png                    # Icona ufficiale BSM
    ├── documentation/                         # Guide utente Markdown (controllers, decky, lan_web, ssh, ecc.)
    ├── profiles/controller-defaults.json      # Profili controller predefiniti
    └── sources/                               # <-- CODICE SORGENTE IN CHIARO (modificare i file qui!)
        ├── __main__.py                        # Entrypoint dell'applicazione desktop
        ├── manager.py                         # Logica core BSM, API, cataloghi azioni, profili, hotkeys
        ├── ui.html                            # Interfaccia grafica desktop (KDE WebView / PyWebView)
        ├── mobile.html                        # Interfaccia grafica LAN Web per smartphone (:8765)
        ├── lan_server.py                      # Server HTTP autenticato sulla porta 8765
        ├── lan_auth.py                        # Gestione credenziali LAN (PBKDF2-HMAC-SHA256)
        ├── release_manager.py                 # Validazione pacchetti .pyz/.zip e installazione launcher KDE
        ├── update_install.py                  # Gestore aggiornamenti unificati
        ├── decky_installer.py                 # Installer del plugin Decky Loader
        ├── display_discovery.py               # Rilevamento schermi e stato HDR su KDE
        ├── reset_tool.py                      # Strumento di ripristino
        ├── selective_uninstall.py             # Disinstallazione selettiva dei moduli
        ├── service_maintenance.py             # Manutenzione servizi systemd utente
        ├── button_glyphs.json                 # Icone e glifi dei pulsanti controller
        ├── release.json                       # Metadati versione corrente
        ├── bazzite-complete/                  # Sorgenti di Bazzite-Toolkit (bin/bsm-action, audio, steam, display) e Controller-Shortcuts
        └── decky/bazziteshortcutsmanager/     # Sorgenti del plugin Decky Loader (main.py, bridge.py, dist/index.js)
```

> [!WARNING]
> **Avvertenza tecnica per l'IA sulla partizione NTFS (`/run/media/Albus/4C5AEBDD5AEBC236`):**
> Il disco su cui si trova `mughen` è montato con driver FUSE `lowntfs-3g` (`ignore_case`), che normalizza tutti i nomi di file e cartelle su disco in **minuscolo** (es. `bazzite-complete`, `decky`).
> * Quando crei nuove cartelle su questo disco, usa sempre nomi in **minuscolo**.
> * Lo script [`build_release.py`](build_release.py) usa [`canonical_pyz_paths.json`](canonical_pyz_paths.json) per riconvertire automaticamente i percorsi nei nomi case-sensitive richiesti da `release_manager.MINIMUM_CONTENT` (`Bazzite-Complete/...`, `Decky/BazziteShortcutsManager/...`) quando genera il `.pyz`!

---

## 3. Come Testare e Compilare una Nuova Versione dopo una Modifica

1. **Modifica i file dentro `sources/`** (ad esempio `sources/manager.py`, `sources/ui.html`, `sources/mobile.html`).
2. **Per testare al volo senza ricompilare:**
   ```bash
   python3 sources/__main__.py
   ```
3. **Per ricompilare e verificare `bazzite-shortcuts-manager-4.0.5.pyz` e `../bsm-4.0.5.zip`:**
   ```bash
   python3 build_release.py
   ```
4. **Per passare a una nuova versione (es. `4.0.5`) aggiornando in automatico tutti i file (`release.json`, `manager.py`, `release_manager.py`, `Decky/package.json`):**
   ```bash
   python3 build_release.py --version 4.0.5
   ```

---

## 4. Come Metterlo su GitHub e Lavorarci in Due col tuo Amico

Il repository Git locale dentro `bsm-4.0.5` è **già inizializzato e pronto con il primo commit** (`branch: main`).

### Passo A — Collegarlo al tuo GitHub (una sola volta)
1. Vai su **[github.com/new](https://github.com/new)** col tuo account **`AlbiB97`**.
2. Come **Repository name** scrivi: `bazzite-shortcuts-manager`
3. Scegli **Private** (così non compare sul tuo portfolio pubblico finché non lo vorrai tu) e **NON** spuntare *"Add a README file"*.
4. Clicca **Create repository**.
5. Apri **Konsole** nella cartella `bsm-4.0.5` (o dillo all'IA in chat!) ed esegui:
   ```bash
   cd "/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.5"
   git remote add origin git@github.com:AlbiB97/bazzite-shortcuts-manager.git
   git push -u origin main
   ```
6. Per dare accesso al tuo amico (solo a questo progetto!):
   * Sulla pagina GitHub di `bazzite-shortcuts-manager`, vai in **Settings → Collaborators → Add people** e inserisci il nome utente GitHub del tuo amico.

### Passo B — Come lavorarci insieme ogni giorno (Tu e il tuo Amico)
* **Il tuo amico (la prima volta sul suo PC):**
  ```bash
  git clone git@github.com:AlbiB97/bazzite-shortcuts-manager.git
  ```
* **Prima di iniziare a fare modifiche (scaricare le novità dell'altro):**
  ```bash
  git pull
  ```
* **Dopo aver fatto una modifica in `sources/` e aver lanciato `python3 build_release.py` (inviare le modifiche all'altro):**
  ```bash
  git add -A
  git commit -m "Descrizione della modifica fatta"
  git push
  ```

---

## 5. Prompt Pronto per Avviare una Nuova Chat con l'IA

Quando apri una nuova chat su Antigravity, incolla semplicemente questa frase:

```text
Leggi il file "/run/media/Albus/4C5AEBDD5AEBC236/d-bazzite/progetti antigravity/mughen/bsm-4.0.5/guida_progetto_e_git.md" per avere tutto il contesto sul progetto Bazzite Shortcuts Manager (BSM), la struttura dei sorgenti in sources/ e lo script build_release.py.
```
