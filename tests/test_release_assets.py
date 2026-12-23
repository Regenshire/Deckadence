"""Regression checks for the contents of the portable Windows and Linux builds."""
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from release_assets import excluded_asset, write_backup_defaults, write_release_docs
import update_system as updates


class ReleaseAssetsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_filters_match_entire_directory_names(self):
        for name in (r"static\sil\BACKUP\old.studio3", "static/sil/Examples/example.pdf",
                     "db/__pycache__/extra", "modes/old.PYC", "db/other.pyo", "art.PSD"):
            self.assertTrue(excluded_asset(name), name)
        for name in ("static/sil/Studio3/templates.json", "_internal/backup_defaults.json",
                     "templates/_application_backup_controls.html", "ui/backups.py", "app.pyz"):
            self.assertFalse(excluded_asset(name), name)

    def test_defaults_skip_old_backups_without_reading_them(self):
        live = "static/sil/Studio3/active.studio3"
        files = [live, "static/sil/Backup/old.studio3", "static/sil/Examples/document.pdf"]
        (self.root / live).parent.mkdir(parents=True)
        (self.root / live).write_bytes(b"active")
        with patch("release_assets.subprocess.check_output", return_value="\0".join(files).encode()):
            write_backup_defaults(self.root)
        baseline = json.loads((self.root / "backup_defaults.json").read_text(encoding="utf-8"))
        self.assertEqual(list(baseline["files"]), [live])

    def test_packaged_readme_resolves_offline_with_existing_updater_roots(self):
        repo = Path(__file__).resolve().parents[1]
        studio = Path("plugin_src/card-finishing-studio/README.md")
        target = self.root / "_internal" / studio
        target.parent.mkdir(parents=True)
        shutil.copyfile(repo / studio, target)
        write_release_docs(repo, self.root)
        self.assertTrue({p.name for p in self.root.iterdir()} <= updates.MANAGED_ROOTS)
        content = (self.root / "README.md").read_text(encoding="utf-8")
        links = re.findall(r"""(?:\]\(|(?:src|href)=["'])([^)"'\n]+)""", content)
        local = {link for link in links if not link.startswith(("http:", "https:", "mailto:", "#"))}
        self.assertIn("_internal/docs/live-card-scanner.md", local)
        self.assertIn("_internal/docs/commander-decks.md", local)
        for link in local:
            name, _, fragment = link.partition("#")
            path = self.root / name
            self.assertTrue(path.is_file(), link)
            if fragment:
                headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
                self.assertIn(fragment, [h.lower().replace(" ", "-") for h in headings], link)
        files = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(files, {"README.md"} | {link.partition("#")[0] for link in local})

    def test_archive_and_update_manifest_omit_stale_build_files(self):
        for platform, suffix in (("windows-x86_64", ".zip"), ("linux-x86_64", ".tar.gz")):
            with self.subTest(platform=platform):
                app = self.root / platform
                include = {updates.executable_name(platform), updates.helper_name(platform),
                           "_internal/static/sil/Studio3/active.studio3", "_internal/backup_defaults.json"}
                stale = {"_internal/static/sil/Backups/old.pdf", "_internal/static/sil/Examples/test.ai",
                         "_internal/db/__pycache__/extra", "_internal/modes/old.pyc"}
                for name in include | stale:
                    path = app / name
                    path.parent.mkdir(exist_ok=True, parents=True)
                    path.write_bytes(b"template")
                archive = self.root / ("release" + suffix)
                updates.package_release(app, archive, "3.5.0", platform)
                manifest = json.loads((app / updates.INSTALL_MANIFEST).read_text(encoding="utf-8"))
                self.assertEqual(set(manifest["files"]), include)
                if suffix == ".zip":
                    with zipfile.ZipFile(archive) as package:
                        files = package.namelist()
                else:
                    with tarfile.open(archive) as package:
                        files = package.getnames()
                self.assertEqual(set(files), {"Deckadence/" + n for n in include | {updates.INSTALL_MANIFEST}})
                self.assertTrue(all((app / n).exists() for n in stale))
