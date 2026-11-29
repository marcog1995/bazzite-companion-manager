#!/usr/bin/env python3
"""Build and verify the portable Manager and complete release ZIP."""
from __future__ import annotations
import argparse
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
SRC_DIR = HERE / "sources"
MAP_FILE = HERE / "canonical_pyz_paths.json"
SHEBANG = b"#!/usr/bin/env python3\n"

def bump_version(new_version: str) -> None:
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", new_version):
        raise SystemExit(f"Invalid version '{new_version}' (expected X.Y.Z)")

    rel_json = SRC_DIR / "release.json"
    data = json.loads(rel_json.read_text(encoding="utf-8"))
    data["version"] = new_version
    rel_json.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    pkg_file = SRC_DIR / "decky/bazziteshortcutsmanager/package.json"
    pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
    pkg["version"] = new_version
    pkg_file.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")

    py_file = SRC_DIR / "release_manager.py"
    text, count = re.subn(
        r"^(VERSION\s*=\s*['\"])([^'\"]+)(['\"])",
        rf"\g<1>{new_version}\g<3>",
        py_file.read_text(encoding="utf-8"),
        flags=re.M,
    )
    if count != 1:
        raise ValueError("Expected one release version in release_manager.py")
    py_file.write_text(text, encoding="utf-8")


def current_version() -> str:
    rel_json = SRC_DIR / "release.json"
    data = json.loads(rel_json.read_text(encoding="utf-8"))
    return data["version"]


def build_pyz(version: str, output_dir: Path = HERE) -> Path:
    canonical_map = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, arcname in sorted(canonical_map.items()):
            file_path = SRC_DIR / rel
            if not file_path.is_file() or file_path.is_symlink():
                raise ValueError(f"Missing or unsafe release source: {rel}")
            info = zipfile.ZipInfo(arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if file_path.suffix in ("", ".sh", ".py") else 0o100644) << 16
            zf.writestr(info, file_path.read_bytes())

    pyz_bytes = SHEBANG + buf.getvalue()
    pyz_out = output_dir / f"bazzite-shortcuts-manager-{version}.pyz"
    pyz_out.write_bytes(pyz_bytes)
    pyz_out.chmod(0o755)
    return pyz_out


def build_release_zip(version: str, pyz_path: Path, output_dir: Path = HERE.parent) -> Path:
    parent_zip = output_dir / f"bsm-{version}.zip"
    with zipfile.ZipFile(parent_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(pyz_path, f"Bazzite-Shortcuts-Manager-{version}.pyz")
        for name in ("readme.md", "changelog.md"):
            zf.write(HERE / name, name)
        icon = HERE / "assets/bsm-icon.png"
        if icon.read_bytes() != (SRC_DIR / "assets/bsm-icon.png").read_bytes():
            raise ValueError("The distribution icon and the application icon differ")
        zf.write(icon, "assets/bsm-icon.png")
        for folder_name in ("documentation", "profiles"):
            folder = HERE / folder_name
            if folder.is_dir():
                for item in sorted(folder.rglob("*")):
                    if item.is_file():
                        rel = item.relative_to(HERE).as_posix()
                        zf.write(item, rel)
    return parent_zip


def verify_build(pyz_path: Path, zip_path: Path) -> dict:
    sys.path.insert(0, str(SRC_DIR))
    import release_manager  # type: ignore

    pyz_meta = release_manager.inspect_pyz(pyz_path)
    zip_meta = release_manager.inspect_archive(zip_path)
    if (pyz_meta != {key: zip_meta[key] for key in pyz_meta}
            or pyz_meta["channel"] != release_manager.CHANNEL
            or pyz_meta["version"] != current_version()):
        raise ValueError("Build artifacts do not match the stable release metadata")
    return {"pyz": pyz_meta, "zip": zip_meta}


def main() -> int:
    ap = argparse.ArgumentParser(description="Build BSM .pyz and release .zip from unpacked sources/")
    ap.add_argument("--version", help="Update the X.Y.Z version before building")
    ap.add_argument("--install", action="store_true", help="Also update the local BSM installation on this PC")
    args = ap.parse_args()

    if not SRC_DIR.is_dir():
        raise SystemExit(f"Sources directory not found: {SRC_DIR}")

    previous = current_version()
    if args.version and args.version != previous:
        bump_version(args.version)

    version = current_version()
    with (
        tempfile.TemporaryDirectory(prefix=".bsm-build-", dir=HERE) as pyz_stage,
        tempfile.TemporaryDirectory(prefix=".bsm-build-", dir=HERE.parent) as zip_stage,
    ):
        staged_pyz = build_pyz(version, Path(pyz_stage))
        staged_zip = build_release_zip(version, staged_pyz, Path(zip_stage))
        verified = verify_build(staged_pyz, staged_zip)
        pyz_path = HERE / staged_pyz.name
        zip_path = HERE.parent / staged_zip.name
        os.replace(staged_zip, zip_path)
        os.replace(staged_pyz, pyz_path)
    if version != previous:
        old_pyz = HERE / f"bazzite-shortcuts-manager-{previous}.pyz"
        if old_pyz.is_file() and not old_pyz.is_symlink():
            old_pyz.unlink()

    print(f"OK! BSM v{version} built and verified successfully:")
    print(f"  - Executable PYZ: {pyz_path} (SHA-256: {verified['pyz']['sha256'][:12]}...)")
    print(f"  - Release ZIP:    {zip_path} ({verified['zip']['size']} bytes)")
    if args.install:
        import update_install  # type: ignore
        print(f"\n=== Updating local installation to BSM v{version} ===")
        update_install.apply(pyz_path, "manager")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
