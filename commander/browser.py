"""Run the provider and the local print renderer in separate short-lived sessions."""
from contextlib import contextmanager
from pathlib import Path


class BrowserUnavailable(RuntimeError):
    pass


@contextmanager
def browser_session():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise BrowserUnavailable("Install the Deckadence Playwright dependency to enable reports and printing.") from exc
    with sync_playwright() as playwright:
        chromium = playwright.chromium
        # Packaged Windows installs can use the system browser without downloading Chromium.
        channels = [None] if Path(chromium.executable_path).is_file() else []
        for channel in [*channels, "msedge", "chrome"]:
            try:
                browser = chromium.launch(channel=channel, headless=True)
                break
            except Error:
                continue
        else:
            raise BrowserUnavailable("Install Microsoft Edge, Chrome, or Playwright Chromium for reports and printing.")
        try:
            yield browser
        finally:
            browser.close()
