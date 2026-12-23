"""Render the same HTML faces used by the library at 20 pixels per millimetre."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from print_template_registry import get_print_template_registry
from .browser import browser_session
from .portraits import portrait

BLEED_MM = 3
PX_PER_MM = 20


def templates():
    registry = get_print_template_registry()
    return {paper.template_id: dict(
        name=paper.display_name, width=paper.page_width_mm, height=paper.page_height_mm,
        trim=[paper.finished_card_width_mm, paper.finished_card_height_mm],
        slots=paper.slot_defs,
    ) for paper in registry.list_templates(scope="chaos", include_cutter_profiles=False)}


def render(static, decks, layout, size, compose, progress=None):
    def status(message):
        if progress:
            progress("generate", "Generating PDF", message)

    if layout != "back":
        for index, deck in enumerate(decks, 1):
            status(f"Preparing commander portrait {index} of {len(decks)}")
            if deck["art"]:
                try:
                    deck["image"] = portrait(deck["art"]).resolve().as_uri()
                except ValueError as exc:
                    raise ValueError(f'{deck["commander"]} · {exc}') from exc
    with TemporaryDirectory(prefix="deckadence-reports-") as folder, browser_session() as browser:
        page = browser.new_page(viewport={"width": (63+2*BLEED_MM)*PX_PER_MM, "height": (88+2*BLEED_MM)*PX_PER_MM})
        page.goto((Path(static) / "commander" / "render.html").resolve().as_uri())
        if layout == "roster":
            status(f"Preparing the roster for {len(decks)} decks")
            page.emulate_media(media="print")
            page.evaluate("rows => renderRoster(...rows)", [decks, size])
            return BytesIO(page.pdf(prefer_css_page_size=True, print_background=True))
        paths = []
        for i, deck in enumerate(decks):
            status(f"Rendering card {i+1} of {len(decks)} — {deck['name']}")
            if i and layout == "back":
                paths.append(paths[0])
                continue
            page.evaluate("args => renderCard(...args)", [deck, layout])
            path = str(Path(folder) / f"{i}.png")
            page.screenshot(path=path)
            paths.append(path)
        page.close()
        return compose([], "Commander Decks", prepared_card_paths=paths, prepared_bleed_mm=BLEED_MM,
                       include_pack_labels=False, print_labels_enabled_override=0)
