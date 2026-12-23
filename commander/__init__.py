"""Commander deck reports and print layouts."""

PROVIDERS = {"local": "Deckadence", "arcmind": "ArcMind", "edh": "EDHPowerLevel", "scrycheck": "ScryCheck"}
OPTIONAL_SCORERS = {"arcmind": "commander_arcmind_enabled", "edh": "commander_edh_enabled"}


def scorer_enabled(provider, config):
    return provider not in OPTIONAL_SCORERS or config.get(OPTIONAL_SCORERS[provider]) == "1"
