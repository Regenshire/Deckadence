"""Dated Commander guidance. Oracle IDs verified against the printed Wizards list."""

ANNOUNCEMENTS = "https://magic.wizards.com/en/news/announcements"
FORMAT = "https://magic.wizards.com/en/formats/commander"
CURRENT = "2026-12-14"
SOURCE = ANNOUNCEMENTS + "/commander-brackets-beta-update-december-14-2026"
PREVIOUS_SOURCE = ANNOUNCEMENTS + "/commander-brackets-beta-update-february-9-2026"
PREVIOUS_PACE = ANNOUNCEMENTS + "/commander-brackets-beta-update-october-21-2025"

# Card membership immediately before and after the December announcement.
GAME_CHANGERS = {  # oracle_id: (previously listed, new category)
    "447de961-106c-4189-83ce-ca63d487e1cd": (True, None),  # Biorhythm
    "e9e25800-9ee7-40c9-b22d-611c7281c125": (True, None),  # Coalition Victory
    "311a449d-dc74-46e6-9a47-6a597931f736": (True, None),  # Consecrated Sphinx
    "505cb78d-b292-4d16-b3f2-110164b4cc93": (True, None),  # Panoptic Mirror
    "2bd111bb-ce02-414c-b5b7-e0e037d8d96b": (True, 'advantage'),  # Bolas's Citadel
    "aa959340-c869-4caa-92c7-572bd8d23eef": (True, 'advantage'),  # Field of the Dead
    "f759d112-76db-4091-a22b-b9f19ab6fa5f": (False, 'advantage'),  # Griselbrand
    "0fd114c4-092b-4e28-b0dc-ef529f3bc73e": (True, 'advantage'),  # Jeska's Will
    "74d3277a-38e5-4732-afed-084a56148f20": (False, 'advantage'),  # Mana Drain
    "94a844d2-0574-45a7-b347-e0e329767c42": (True, 'advantage'),  # Necropotence
    "53236dd7-845a-444c-96d5-f41ed7325d8f": (True, 'advantage'),  # Rhystic Study
    "463865bc-087e-477b-9e86-84e77f1ad931": (True, 'advantage'),  # Seedborn Muse
    "153376c9-dffd-458c-8ce3-a4c8269bc4e9": (True, 'advantage'),  # Smothering Tithe
    "52b88034-bf0f-4d29-b776-40ce421f1107": (False, 'advantage'),  # Sylvan Primordial
    "3aa83ed2-f48b-4ce6-a614-2c54ddf50538": (True, 'advantage'),  # The One Ring
    "981b0e21-e5e6-4a1e-bfde-679d56623f7f": (True, 'combo'),  # Ad Nauseam
    "09ef446c-a13d-49d9-a94c-cd5f5a2d440b": (False, 'combo'),  # Displacer Kitten
    "1de1b591-a73f-4974-b507-8c63e07a0868": (True, 'combo'),  # Thassa's Oracle
    "27e0948b-9916-473b-8d8c-a51bdfbc7457": (True, 'combo'),  # Underworld Breach
    "8d03d050-391c-4311-8c42-4ee632d40fdc": (True, 'disruption'),  # Aura Shards
    "d85aa59b-c6aa-4b2f-885c-59d6e5e6e8b9": (True, 'disruption'),  # Braids, Cabal Minion
    "d75b9c82-1b49-4c3e-a1b5-aeef57d6644b": (True, 'disruption'),  # Cyclonic Rift
    "aadd10d0-6dd0-4bdc-8d93-ff08e29a5863": (True, 'disruption'),  # Drannith Magistrate
    "4eb813fd-2d5a-4b02-8193-662681ef4e7d": (True, 'disruption'),  # Farewell
    "d09c9cba-fdd2-479b-ad5d-d05181c3e3f9": (True, 'disruption'),  # Fierce Guardianship
    "956381ba-6d37-4a8a-846c-bad79222dbee": (True, 'disruption'),  # Force of Will
    "73e7a2ad-d11c-4867-b97d-f971809da778": (True, 'disruption'),  # Glacial Chasm
    "1f8d4d5f-e82f-45f3-823e-1bb6b536eb18": (True, 'disruption'),  # Grand Arbiter Augustin IV
    "ed7bdb3e-5c51-4547-9266-76a791e0b2b0": (True, 'disruption'),  # Humility
    "ab26fbe2-e808-48b9-8d0d-3fbb6c3d554f": (True, 'disruption'),  # Narset, Parter of Veils
    "f8dab16e-1d50-443e-9431-8b6f1cf61c9c": (True, 'disruption'),  # Notion Thief
    "1f438b8f-fe23-4f3b-ab2e-f6c33676c462": (True, 'disruption'),  # Opposition Agent
    "ea5103f5-27e0-4eb1-902c-7f34652d6bf3": (True, 'disruption'),  # Orcish Bowmasters
    "0d4ecdb1-ec90-497f-a7a4-1c68092b8757": (True, 'disruption'),  # Teferi's Protection
    "8485cfaa-1dbf-432b-b5d0-92a6aa6a329b": (True, 'disruption'),  # Tergrid, God of Fright // Tergrid's Lantern
    "69b409b3-fa16-4c79-8b46-215a7036ed46": (True, 'disruption'),  # The Tabernacle at Pendrell Vale
    "23467047-6dba-4498-b783-1ebc4f74b8c2": (True, 'fastmana'),  # Ancient Tomb
    "ec3d4466-547c-4e02-b1b5-a156ec4637e9": (True, 'fastmana'),  # Chrome Mox
    "7c427c3d-ecd8-45ef-bebd-8f10f4a311db": (True, 'fastmana'),  # Gaea's Cradle
    "c0adbddc-b070-4c5f-afe0-0474c72a9251": (False, 'fastmana'),  # Gemstone Caverns
    "229d6627-1292-4ae1-8849-b0f956fa6540": (True, 'fastmana'),  # Grim Monolith
    "ee6099b0-fb1f-42f1-b862-7708c6e36d05": (True, 'fastmana'),  # Lion's Eye Diamond
    "736892cb-a34b-4bb9-b56c-e26e3db207a2": (True, 'fastmana'),  # Mana Vault
    "ba284fe6-bb29-455c-8321-9714a0cdc05e": (True, 'fastmana'),  # Mishra's Workshop
    "7a43bd27-fdd8-41f0-9bc4-92568f3408f1": (False, 'fastmana'),  # Mox Amber
    "f3c5978a-70fa-431f-933b-b954bd0db0ea": (True, 'fastmana'),  # Mox Diamond
    "de2440de-e948-4811-903c-0bbe376ff64d": (False, 'fastmana'),  # Mox Opal
    "34187c71-6033-4058-aadc-2bc266f762be": (True, 'fastmana'),  # Serra's Sanctum
    "28b46183-c62f-47b1-9fee-3ba148202cab": (True, 'tutor'),  # Crop Rotation
    "9a1412db-45ad-46ea-8f12-a85d203113d8": (False, 'tutor'),  # Demonic Consultation
    "82004860-e589-4e38-8d61-8c0210e4ea39": (True, 'tutor'),  # Demonic Tutor
    "c5229c17-b7be-4b05-b683-f2277edc4849": (True, 'tutor'),  # Enlightened Tutor
    "299fc083-0834-4064-8344-f895aff68867": (False, 'tutor'),  # Entomb
    "a54f0869-94c8-42af-9080-166efb9486a4": (True, 'tutor'),  # Gamble
    "58aec411-167d-4709-8560-793eaaed62c5": (True, 'tutor'),  # Gifts Ungiven
    "16cd0b90-f70c-4efa-b252-8de8784ef9a3": (True, 'tutor'),  # Imperial Seal
    "3c9faba7-f2d3-4978-be94-020dc8003dc0": (True, 'tutor'),  # Intuition
    "fb81f95c-70f8-4eb7-8d15-15d0ae23ec03": (True, 'tutor'),  # Mystical Tutor
    "8c1fe337-375a-4add-93b6-0ac39ed72b4f": (True, 'tutor'),  # Natural Order
    "119d719d-e965-45b4-9bc9-ac03211b10c2": (True, 'tutor'),  # Survival of the Fittest
    "1a85ba2b-ae10-4917-954a-7709b75a9740": (False, 'tutor'),  # Tainted Pact
    "ededbdae-d9dc-4206-9335-d7158f2d7700": (True, 'tutor'),  # Vampiric Tutor
    "e8863518-0bfa-49c3-8c6e-6c9116a81051": (True, 'tutor'),  # Worldly Tutor
}

# Limits are evidence for discussion, never a score or an assigned bracket.
# The previous edition did not apply a separate fast mana cap.
EDITIONS = (
    {"date": "2026-02-09", "source": PREVIOUS_SOURCE, "names": ["Exhibition", "Core", "Upgraded", "Optimized", "cEDH"],
     "limits": [0, 0, 3, None, None], "fast": [None]*5,
     "setup": [9, 8, 6, 4, None], "paceSource": PREVIOUS_PACE},
    {"date": CURRENT, "source": SOURCE, "names": ["Exhibition", "Battlecruiser", "Clash", "High-Power", "Unlimited"],
     "limits": [0, 0, 3, 6, None], "fast": [0, 0, 0, 3, None],
     "setup": [9, 8, 7, 5, None],
     # Brackets where the play pattern matters. A match calls for a
     # conversation, never a numeric penalty or an automatic assignment.
     "review": {"pair": [1, 2, 3], "turn": [1, 2, 3], "land": [1, 2, 3, 4]},
     "intent": [
         "Give everyone time to show off a theme or unusual idea.",
         "Build a board and give each deck room to develop its plan.",
         "Expect more interaction and stronger ways to close out the game.",
         "Expect efficient threats, explosive starts and fast finishes.",
         "Bring your strongest plan and prioritize winning.",
     ],
     "changes": {
         "pair": "The earlier B3 guidance focused on timing. The December edition asks whether the two-card combo is intentional, even if played late.",
         "turn": "The focus shifted from chaining turns to planning multiple extra turns over the whole game.",
         "land": "B4 now has a mass land denial restriction.",
     },
     "guidance": {
         "pair": "B1–B3 assume players aren’t aiming for a two-card combo. Check whether this is a planned line.",
         "turn": "B1–B3 assume you plan to take at most one extra turn. Recurring a single spell can change that.",
         "land": "B1–B4 assume players avoid mass land denial. Check how many lands this can affect in play.",
     }},
)


def compare(cards, observed, monitor):
    """Replay the same list against pinned editions, independent of provider results."""
    previous, current, fast = [], [], []
    for i, card in enumerate(cards):
        if card.get("layout") in ("token", "double_faced_token", "emblem"):
            continue
        old, category = GAME_CHANGERS.get(card.get("oracleId"), (False, None))
        if old:
            previous.append(i)
        if category:
            current.append(i)
        if category == "fastmana":
            fast.append(i)

    def evaluate(edition, rows, mana):
        total = sum(cards[i]["quantity"] for i in rows)
        accelerated = sum(cards[i]["quantity"] for i in mana)
        over = []
        for n, (cap, subcap) in enumerate(zip(edition["limits"], edition["fast"]), 1):
            if (cap is not None and total > cap) or (subcap is not None and accelerated > subcap):
                over.append(n)
        return dict(edition, total=total, fastCount=accelerated, over=over)

    expected = {oid: category for oid, (_, category) in GAME_CHANGERS.items() if category}
    return dict(previous=evaluate(EDITIONS[0], previous, []), current=evaluate(EDITIONS[1], current, fast),
                added=[i for i in current if i not in previous], removed=[i for i in previous if i not in current],
                fast=fast, listed=current, catalogChanged=observed != expected, monitor=monitor)
