"""Offline check for the actual scanner and phone libraries in a built app."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


def check_scanner():
    import cv2
    import numpy as np
    from cryptography.hazmat.primitives.asymmetric import ec
    from ui.mobile_tls import _load_server
    from . import live, models, vision

    from .reader_runtime import ensure_reader

    ensure_reader()
    models.release_files()
    _load_server()
    ec.generate_private_key(ec.SECP256R1())
    # An isolated, empty printing index exercises live startup without touching
    # the user's library, opening a network port or requesting a camera.
    with TemporaryDirectory() as folder:
        database = Path(folder) / "check.db"
        with closing(sqlite3.connect(database)) as db:
            db.execute("""CREATE TABLE chaos_cards(card_uuid, card_name, set_code,
                collector_number, face_name, front_face_name, back_face_name,
                scryfall_id, layout, type_line)""")
        counts = live.prepare(database)
        engine = live.vision_reader(database)
        if not all(counts.values()) or not engine.mark_model or not engine.treatment_model:
            raise RuntimeError("The scanner could not load all four Deckadence models.")
        line = np.full((80, 360, 3), 255, np.uint8)
        cv2.putText(line, "Forest", (14, 59), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3, cv2.LINE_AA)
        boxes, _ = vision.detector(256)(line)
        readings = engine.reader.lines([line])
        if boxes is None or not len(boxes) or not readings or readings[0][0].casefold() != "forest":
            raise RuntimeError("PP-OCRv4 failed the scanner text check.")
        print(f"Scanner ready: {counts['illustrations']} artwork references, "
              f"{counts['titles']} titles, stamps, art treatments, PP-OCRv4 and phone TLS.")
