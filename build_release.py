#!/usr/bin/env python3
"""Build script for Bazzite Shortcuts Manager (.pyz executable and release .zip).

Allows collaborating on unpacked source files inside `src/` via Git/GitHub
(even across case-insensitive or lowercase-normalized NTFS drives) and
rebuilding the verified `.pyz` and release `.zip` with a single command:

    python3 build_release.py
    python3 build_release.py --version 4.0.5
"""
from __future__ import annotations
import argparse
import io
import json
from pathlib import Path
import re
import sys
import zipfile

HERE = Path(__file__).resolve().parent
SRC_DIR = HERE / "sources"
MAP_FILE = HERE / "canonical_pyz_paths.json"
SHEBANG = b"#!/usr/bin/env python3\n"

PREFIX_CASE_FIXES = [
    ("bazzite-complete/bazzite-controller-shortcuts/", "Bazzite-Complete/Bazzite-Controller-Shortcuts/"),
    ("bazzite-complete/bazzite-toolkit/", "Bazzite-Complete/Bazzite-Toolkit/"),
    ("bazzite-complete/", "Bazzite-Complete/"),
    ("decky/bazziteshortcutsmanager/", "Decky/BazziteShortcutsManager/"),
]


def load_canonical_map() -> dict[str, str]:
    if MAP_FILE.is_file():
        return json.loads(MAP_FILE.read_text(encoding="utf-8"))
    return {}


def canonical_pyz_name(rel_posix: str, canonical_map: dict[str, str]) -> str:
    lower = rel_posix.lower()
    if lower in canonical_map:
        return canonical_map[lower]
    for low_prefix, canon_prefix in PREFIX_CASE_FIXES:
        if lower.startswith(low_prefix):
            return canon_prefix + rel_posix[len(low_prefix):]
    return rel_posix


def bump_version(new_version: str) -> None:
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", new_version):
        raise SystemExit(f"Versione non valida '{new_version}' (usa formato X.Y.Z, es. 4.0.5)")

    # 1. src/release.json
    rel_json = SRC_DIR / "release.json"
    data = json.loads(rel_json.read_text(encoding="utf-8"))
    data["version"] = new_version
    rel_json.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    # 2. src/decky/bazziteshortcutsmanager/package.json
    pkg_candidates = [
        SRC_DIR / "Decky/BazziteShortcutsManager/package.json",
        SRC_DIR / "decky/bazziteshortcutsmanager/package.json",
    ]
    for pkg_file in pkg_candidates:
        if pkg_file.is_file():
            pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
            pkg["version"] = new_version
            pkg_file.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")
            break

    # 3. src/release_manager.py & src/manager.py
    for py_name, var_name in [("release_manager.py", "VERSION"), ("manager.py", "APP_VERSION")]:
        py_file = SRC_DIR / py_name
        if py_file.is_file():
            text = py_file.read_text(encoding="utf-8")
            text = re.sub(
                rf"^({var_name}\s*=\s*['\"])([^'\"]+)(['\"])",
                rf"\g<1>{new_version}\g<3>",
                text,
                flags=re.M,
            )
            py_file.write_text(text, encoding="utf-8")


def current_version() -> str:
    rel_json = SRC_DIR / "release.json"
    data = json.loads(rel_json.read_text(encoding="utf-8"))
    return data["version"]


def build_pyz(version: str) -> Path:
    canonical_map = load_canonical_map()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(SRC_DIR.rglob("*")):
            if not file_path.is_file() or "__pycache__" in file_path.parts:
                continue
            rel = file_path.relative_to(SRC_DIR).as_posix()
            arcname = canonical_pyz_name(rel, canonical_map)
            info = zipfile.ZipInfo(arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if file_path.suffix in ("", ".sh", ".py") else 0o100644) << 16
            zf.writestr(info, file_path.read_bytes())

    pyz_bytes = SHEBANG + buf.getvalue()
    pyz_out = HERE / f"bazzite-shortcuts-manager-{version}.pyz"
    pyz_out.write_bytes(pyz_bytes)
    pyz_out.chmod(0o755)
    for old_pyz in HERE.glob("bazzite-shortcuts-manager-*.pyz"):
        if old_pyz != pyz_out and old_pyz.is_file() and not old_pyz.is_symlink():
            old_pyz.unlink(missing_ok=True)
    return pyz_out


def build_release_zip(version: str, pyz_path: Path) -> Path:
    import shutil
    repo_zip = HERE / f"bsm-{version}.zip"
    parent_zip = HERE.parent / f"bsm-{version}.zip"
    with zipfile.ZipFile(repo_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(pyz_path, f"Bazzite-Shortcuts-Manager-{version}.pyz")
        readme = HERE / "readme.md"
        if readme.is_file():
            zf.write(readme, "readme.md")
        icon = SRC_DIR / "assets/bsm-icon.png"
        if icon.is_file():
            zf.write(icon, "assets/bsm-icon.png")
        for folder_name in ("documentation", "profiles"):
            folder = HERE / folder_name
            if folder.is_dir():
                for item in sorted(folder.rglob("*")):
                    if item.is_file():
                        rel = item.relative_to(HERE).as_posix()
                        zf.write(item, rel)
    shutil.copy2(repo_zip, parent_zip)
    for folder, keep in ((HERE, repo_zip), (HERE.parent, parent_zip)):
        for old_zip in folder.glob("bsm-*.zip"):
            if old_zip != keep and old_zip.is_file() and not old_zip.is_symlink():
                old_zip.unlink(missing_ok=True)
    return repo_zip


def verify_build(pyz_path: Path, zip_path: Path) -> dict:
    sys.path.insert(0, str(SRC_DIR))
    import release_manager  # type: ignore

    pyz_meta = release_manager.inspect_pyz(pyz_path)
    zip_meta = release_manager.inspect_archive(zip_path)
    return {"pyz": pyz_meta, "zip": zip_meta}


def main() -> int:
    ap = argparse.ArgumentParser(description="Build BSM .pyz and release .zip from unpacked src/")
    ap.add_argument("--version", help="Aggiorna la versione (es. 4.0.5) prima di compilare")
    ap.add_argument("--install", action="store_true", help="Aggiorna anche l'installazione locale di BSM sul PC")
    args = ap.parse_args()

    if not SRC_DIR.is_dir():
        raise SystemExit(f"Cartella sorgenti non trovata: {SRC_DIR}")

    if args.version:
        bump_version(args.version)

    version = current_version()
    pyz_path = build_pyz(version)
    zip_path = build_release_zip(version, pyz_path)
    verified = verify_build(pyz_path, zip_path)

    print(f"OK! BSM v{version} compilato e verificato con successo:")
    print(f"  - Eseguibile PYZ: {pyz_path} (SHA-256: {verified['pyz']['sha256'][:12]}...)")
    print(f"  - Release ZIP:    {zip_path} ({verified['zip']['size']} bytes)")
    if args.install:
        import update_install  # type: ignore
        print(f"\n=== Aggiornamento installazione locale a BSM v{version} ===")
        update_install.apply(pyz_path, "manager")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
