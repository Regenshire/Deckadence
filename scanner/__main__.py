"""Read-only developer harness. Run python -m scanner --help from Deckadence."""
import argparse
import json

from .recognition import identify
from .retrieval import PrintingIndex, Reading


def main():
    parser = argparse.ArgumentParser(description="Look up a card from scanner readings in the local printing library.")
    parser.add_argument("--database", help="Path to a Deckadence cards.db (opened read-only)")
    parser.add_argument("--name", default="", help="Printed name or face name")
    parser.add_argument("--set", dest="set_code", default="", help="Printed set code")
    parser.add_argument("--number", default="", help="Collector number, including any suffix")
    parser.add_argument("--footer", default="", help="Multi-line collector and set/language text")
    parser.add_argument("--symbol-crop", help="Isolated local PNG or JPEG of the expansion symbol")
    parser.add_argument("--card-crop", help="Optional upright card image for a separate local art comparison")
    parser.add_argument("--cache", help="Existing original image cache folder for --card-crop")
    parser.add_argument("--token", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--list-mark", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args()
    index = PrintingIndex.open(args.database)
    symbols = crop = None
    if args.symbol_crop:
        from PIL import Image
        from .symbols import SymbolIndex
        with Image.open(args.symbol_crop, formats=("PNG", "JPEG")) as image:
            crop = image.convert("RGBA")
        symbols = SymbolIndex.open(args.database)
    reading = Reading(args.name, args.set_code, args.number, is_token=args.token, list_mark=args.list_mark)
    result = identify(index, reading, footer=args.footer, symbol_index=symbols, symbol_crop=crop)
    if args.card_crop:
        # This diagnostic harness waits for background preparation. Live recognition
        # should skip a cold comparison rather than holding up the queue.
        from PIL import Image
        from .confirmation import ArtConfirmation
        cache = ArtConfirmation(args.cache)
        cache.discover()
        cache.prepare(result)
        with Image.open(args.card_crop, formats=("PNG", "JPEG")) as image:
            result["visual_support"] = cache.compare(result, image)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
