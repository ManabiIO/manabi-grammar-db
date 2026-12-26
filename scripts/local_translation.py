"""Keep local AI wording distinct from an externally published Japanese sentence."""

AI_PREFIX = "AI translation: "


def without_variant(item):
    """Separate the lesson annotation validated by content.validate_source_content."""
    if "illustratedVariant" not in item:
        return item
    return {key: value for key, value in item.items() if key != "illustratedVariant"}


def source_only(item):
    """Compare publisher fields after separating locally reviewed variant links and AI English."""
    item = without_variant(item)
    if "translations" not in item and "translationOrigin" not in item:
        return item
    translations = item.get("translations", {})
    english = translations.get("en")
    if (item.get("translationOrigin") != "ai" or set(translations) != {"en"}
            or not isinstance(english, str) or not english.startswith(AI_PREFIX)
            or not english.removeprefix(AI_PREFIX).strip()):
        raise ValueError("Local English requires an explicit AI translation label and origin")
    return {key: value for key, value in item.items() if key not in {"translations", "translationOrigin"}}
