"""Resolve optional scanner packages for a source launch under the base Python."""
from functools import lru_cache
from importlib import import_module
from importlib.machinery import PathFinder
from importlib.util import find_spec
from pathlib import Path
import sys
from threading import Lock

_READER_PACKAGES = ("onnxruntime", "pyclipper", "rapidocr_onnxruntime")
_lock = Lock()


def _matching_site():
    # Only use the project environment created from this very interpreter.
    # Never mix Python ABIs or replace the catalogue's NumPy or OpenCV.
    project = Path(__file__).resolve().parents[1] / ".venv"
    if getattr(sys, "frozen", False) or Path(sys.prefix).resolve() == project:
        return None
    try:
        lines = (project / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
        config = dict(line.split(" = ", 1) for line in lines if " = " in line)
        if not Path(config["executable"]).samefile(sys.executable):
            return None
    except (KeyError, OSError, ValueError):
        return None
    site = project / ("Lib/site-packages" if sys.platform=="win32" else
                      f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages")
    return site if site.is_dir() else None


class _ReaderPackages:
    def __init__(self, site):
        self.site = str(site)

    def find_spec(self, fullname, path=None, target=None):
        if path is None and fullname in _READER_PACKAGES:
            return PathFinder.find_spec(fullname, [self.site])
        return None


@lru_cache(maxsize=1)
def ensure_reader():
    with _lock:
        if all(find_spec(name) is not None for name in _READER_PACKAGES):
            return
        site = _matching_site()
        if site is None:
            raise ImportError("Scanner packages are missing in this Python environment")
        finder = _ReaderPackages(site)
        sys.meta_path.append(finder)
        try:
            for name in _READER_PACKAGES:
                import_module(name)
        finally:
            sys.meta_path.remove(finder)

