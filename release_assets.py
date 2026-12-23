"""Build-time rules shared by PyInstaller and the release archive writer."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess


EXCLUDED_DIRECTORIES = {"backup", "backups", "example", "examples", "__pycache__"}
DEFAULT_PREFIXES = ("print/templates/", "static/sil/", "static/img/card_backs/", "static/img/pack_art/")
DEFAULT_TYPES = {".ini", ".json", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf", ".dxf", ".fcm", ".studio3"}


def excluded_asset(name):
    """Match complete path components in both Windows and POSIX build output."""
    name = name.replace("\\", "/").casefold()
    return (name.endswith((".psd", ".pyc", ".pyo", ".bak"))
            or not EXCLUDED_DIRECTORIES.isdisjoint(name.split("/")))


def write_backup_defaults(root):
    """Only baseline tracked assets that actually ship, including staged changes."""
    listing = subprocess.check_output(["git", "ls-files", "--cached", "-z", "--", *DEFAULT_PREFIXES], cwd=root)
    files, cutting = {}, {}
    for name in listing.decode().split("\0"):
        suffix = Path(name).suffix.lower()
        if suffix not in DEFAULT_TYPES or excluded_asset(name):
            continue
        data = (root / name).read_bytes()
        if suffix in {".ini", ".json", ".svg"}:
            data = data.replace(b"\r\n", b"\n")
        files[name] = hashlib.sha256(data).hexdigest()
        if name == "static/sil/Studio3/templates.json":
            cutting = {item["filename"]: item for item in json.loads(data).get("templates", [])}
    payload = {"files": files, "cutting_templates": cutting}
    (root / "backup_defaults.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# Restrict copies to the guides and images linked from the public README.
# Keep them below _internal, a root recognized by already-installed updaters.
README_LINK = re.compile(r"""(\]\(|(?:src|href)=["'])(docs/[\w./-]+|plugin_src/[\w./-]+)(?=[#)"'])""")


def write_release_docs(root, distribution):
    shipped = distribution / "_internal"
    shutil.copy2(root / "LICENSE.txt", distribution / "LICENSE.txt")

    def relocate(link):
        prefix, name = link.groups()
        if ".." in name.split("/") or excluded_asset(name):
            raise ValueError(f"Invalid release documentation link: {name}")
        target = shipped / name
        if name.startswith("docs/"):
            source = root / name
            if not source.resolve().is_relative_to((root / "docs").resolve()):
                raise ValueError(f"Documentation link leaves the docs folder: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        # Studio's own README already ships with its validated plugin sources.
        if not target.is_file():
            raise FileNotFoundError(f"Missing packaged README target: {name}")
        return prefix + "_internal/" + name

    readme = (root / "README.md").read_text(encoding="utf-8")
    (distribution / "README.md").write_text(README_LINK.sub(relocate, readme), encoding="utf-8")
