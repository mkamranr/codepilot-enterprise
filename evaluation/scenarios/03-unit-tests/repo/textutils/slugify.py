import re
import unicodedata


def slugify(text: str, max_length: int = 50) -> str:
    """URL slug: ASCII, lower case, words joined by single hyphens, at most ``max_length`` characters,
    never ending in a hyphen. Raises ValueError when nothing usable is left."""
    if max_length < 1:
        raise ValueError("max_length must be positive")
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    words = re.findall(r"[a-z0-9]+", ascii_text.lower())
    if not words:
        raise ValueError("text has no letters or digits")
    slug = "-".join(words)[:max_length]
    return slug.rstrip("-")
