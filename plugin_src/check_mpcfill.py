"""Validate the built-in MPCFill Browser before packaging Deckadence."""
import argparse
import ast
from pathlib import Path
import re


APPLICATION_FILES = (
    "settings.py", "app.py",
    "plugin_system/mpcfill.py", "plugin_system/mpcfill_adapter.py",
    "plugin_system/mpcfill_batch.py", "plugin_system/mpcfill_selection.py",
    "static/js/mpcfill_browser.js", "static/js/mpcfill_batch.js",
    "static/css/mpcfill_browser.css", "static/css/mpcfill_batch.css",
    "templates/_mpcfill_browser.html", "templates/_mpcfill_batch.html",
    "templates/_alternate_image_modal.html", "templates/deckbuilder.html",
    "templates/custom_draft_set.html", "templates/campaign_pack_detail.html",
    "templates/chaos_pack_view.html",
)
VERSION_PATTERN = r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?"


def validate_application(root):
    """Check bundled source without importing the app or accessing user data."""
    root = Path(root).resolve()
    for name in APPLICATION_FILES:
        path = root / name
        if not path.is_file():
            raise ValueError(f"Required built-in MPCFill file is missing: {name}")
        content = path.read_bytes()
        if not content.strip():
            raise ValueError(f"Required built-in MPCFill file is empty: {name}")
        if path.suffix == ".py":
            compile(content, name, "exec")
    settings = ast.parse((root / "settings.py").read_bytes())
    for node in settings.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "APP_VERSION" for t in node.targets):
            version = ast.literal_eval(node.value)
            if isinstance(version, str) and re.fullmatch(VERSION_PATTERN, version):
                return version
    raise ValueError("settings.py must define a valid APP_VERSION.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        version = validate_application(Path(__file__).resolve().parent.parent)
    except (OSError, ValueError, TypeError, SyntaxError) as exc:
        parser.exit(1, f"Built-in MPCFill Browser validation failed: {exc}\n")
    print(f"Built-in MPCFill Browser / Deckadence v{version}: {len(APPLICATION_FILES)} source files validated.")


if __name__ == "__main__":
    main()
