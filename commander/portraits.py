"""Keep the same Scryfall illustration for the library and subsequent print jobs."""
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image
import requests

from deck_art import DeckArtRenderer
from download_identity import get_download_user_agent
from paths import DECK_ART_CACHE_DIR


def portrait(scryfall_id):
    url = DeckArtRenderer.build_scryfall_artwork_url(scryfall_id)
    if not url:
        raise ValueError("Invalid portrait identifier.")
    directory = Path(DECK_ART_CACHE_DIR) / "commander"
    path = directory / (scryfall_id + ".jpg")
    if path.is_file():
        return path
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / (uuid4().hex + ".tmp")
    try:
        with requests.get(url, headers={"User-Agent": get_download_user_agent()}, timeout=(5, 12)) as response:
            response.raise_for_status()
            with Image.open(BytesIO(response.content), formats=["JPEG", "PNG", "WEBP"]) as image:
                image.convert("RGB").save(temporary, "JPEG", quality=96)
        temporary.replace(path)
        return path
    except (OSError, requests.RequestException) as exc:
        raise ValueError("Commander art is unavailable. Reconnect to Scryfall and try again.") from exc
    finally:
        temporary.unlink(missing_ok=True)
