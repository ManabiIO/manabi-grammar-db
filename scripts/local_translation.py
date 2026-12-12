"""Keep local AI wording distinct from an externally published Japanese sentence."""

AI_PREFIX = "AI translation: "


def source_only(item):
    """Exclude only explicitly labeled local English from the publisher comparison."""
    if "translations" not in item and "translationOrigin" not in item:
        return item
    translations = item.get("translations", {})
    english = translations.get("en")
    if (item.get("translationOrigin") != "ai" or set(translations) != {"en"}
            or not isinstance(english, str) or not english.startswith(AI_PREFIX)
            or not english.removeprefix(AI_PREFIX).strip()):
        raise ValueError("Local English requires an explicit AI translation label and origin")
    return {key: value for key, value in item.items() if key not in {"translations", "translationOrigin"}}
