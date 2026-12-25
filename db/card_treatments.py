"""Printing treatments shared by the catalogue and Collection Helper."""
import json

# A specialty foil uses the foil quote and ownership slot of its exact printing.
# The same collector number can also have a nonfoil version.
FOILS = {
    "surgefoil": "Surge Foil",
    "chocobotrackfoil": "Chocobo Track Foil",
    "confettifoil": "Confetti Foil",
    "cosmicfoil": "Cosmic Foil",
    "dazzlefoil": "Dazzle Foil",
    "doublerainbow": "Double Rainbow Foil",
    "dragonscalefoil": "Dragon Scale Foil",
    "embossed": "Embossed Foil",
    "facetfoil": "Facet Foil",
    "firstplacefoil": "First Place Foil",
    "fracturefoil": "Fracture Foil",
    "galaxyfoil": "Galaxy Foil",
    "gilded": "Gilded Foil",
    "halofoil": "Halo Foil",
    "manafoil": "Mana Foil",
    "neonink": "Neon Ink",
    "oilslick": "Oil Slick Foil",
    "rainbowfoil": "Rainbow Foil",
    "raisedfoil": "Raised Foil",
    "ripplefoil": "Ripple Foil",
    "silverfoil": "Silver Foil",
    "singularityfoil": "Singularity Foil",
    "stepandcompleat": "Step-and-Compleat Foil",
    "textured": "Textured Foil",
}

TREATMENTS = {
    "borderless": "Borderless",
    "traditionalfoil": "Traditional Foil",
    "artcard": "Art Card",
    "fullart": "Full Art",
    "chocobotrackfoil": FOILS["chocobotrackfoil"],
    "default": "Default",
    "scene": "Scene Card",
    "showcase": "Showcase",
    "extendedart": "Extended Art",
    "surgefoil": FOILS["surgefoil"],
    "neonink": FOILS["neonink"],
    "serialized": "Serialized",
    "etched": "Etched Foil",
    **FOILS,
}

# Some boosters mix scene cards with unrelated cards on one sheet. Use the
# numbered scene runs for those sets, never every card on the mixed sheet.
SCENE_RUNS = {
    "HOB": range(199, 214),
    "MSH": range(314, 352),
    "SPM": range(199, 208),
    "TLA": range(297, 316),
}


def has_named_back(layout, dual=False):
    """Meld parts share a back even though neither part has a separate flip image."""
    return bool(dual) or layout in {
        "meld", "transform", "modal_dfc", "double_faced_token", "reversible_card", "art_series",
    }


def scene_printings(db):
    """Resolve exact IDs from local scene-only sheets and Scene Box contents."""
    tables = {name for name, in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
        "('chaos_booster_sheets','chaos_booster_sheet_cards','simulator_misc_products')"
    )}
    ids = set()
    if {"chaos_booster_sheets", "chaos_booster_sheet_cards"} <= tables:
        ids.update(uid for uid, in db.execute("""
            SELECT k.card_uuid
            FROM chaos_booster_sheets s CROSS JOIN chaos_booster_sheet_cards k
              USING(set_code,booster_name,sheet_name)
            WHERE s.sheet_name IN ('borderlessScene','partyScenePromo','scene','sceneCard')
        """))
    if "simulator_misc_products" in tables:
        ids.update(uid for uid, in db.execute("""
            SELECT json_extract(card.value, '$.uuid')
            FROM simulator_misc_products p, json_each(p.recipe_json) pack,
                 json_each(pack.value, '$.cards') card
            WHERE p.name LIKE '%Scene Box%' AND json_valid(p.recipe_json)
              AND json_extract(pack.value, '$.booster_name')='included-cards'
        """))
    return ids


def treatment_tags(raw):
    try:
        values = json.loads(raw or "[]")
    except (ValueError, TypeError):
        return set()
    return {v.lower() for v in values if isinstance(v, str)} if isinstance(values, list) else set()


def foil_treatments(tags):
    foils = tags.intersection(FOILS)
    if any(k.startswith("neonink") for k in tags):
        foils.add("neonink")
    return sorted(foils)


def printing_treatments(scenes, uid, code, number, layout, border, full_art, effects, promos):
    """Return printing-wide styles separately from foil-only treatments."""
    frame, promo = treatment_tags(effects), treatment_tags(promos)
    styles = frame & {"extendedart", "showcase", "fullart"}
    if border == "borderless":
        styles.add("borderless")
    if full_art:
        styles.add("fullart")
    if layout == "art_series":
        styles.add("artcard")
    if "serialized" in promo:
        styles.add("serialized")
    run = SCENE_RUNS.get(code)
    in_run = run and border == "borderless" and str(number).isdecimal() and int(number) in run
    if uid in scenes or in_run or (promo | frame) & {"scene", "scenecard"}:
        styles.add("scene")
    return sorted(styles), foil_treatments(promo)
