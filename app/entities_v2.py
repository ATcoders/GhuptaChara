"""Frozen original lexical dictionary."""
import re

# Explicit terms only. Ambiguous abbreviations and ordinary words are excluded.
ALIASES = {
    "India": ("india", "indian"), "Pakistan": ("pakistan", "pakistani"),
    "China": ("china", "chinese"), "Russia": ("russia", "russian"),
    "United States": ("united states", "u.s.", "u.s.a."),
    "United Kingdom": ("united kingdom", "britain", "british", "u.k."),
    "European Union": ("european union", "eu council", "european commission"),
    "Ukraine": ("ukraine", "ukrainian"), "Japan": ("japan", "japanese"),
    "South Korea": ("south korea", "south korean"), "North Korea": ("north korea", "north korean"),
    "Taiwan": ("taiwan", "taiwanese"), "Iran": ("iran", "iranian"),
    "Israel": ("israel", "israeli"), "Palestine": ("palestine", "palestinian"),
    "Gaza": ("gaza",), "Saudi Arabia": ("saudi arabia", "saudi arabian"),
    "Türkiye": ("turkey", "türkiye", "turkish"), "Syria": ("syria", "syrian"),
    "Iraq": ("iraq", "iraqi"), "Afghanistan": ("afghanistan", "afghan"),
    "Bangladesh": ("bangladesh", "bangladeshi"), "Sri Lanka": ("sri lanka", "sri lankan"),
    "Nepal": ("nepal", "nepali", "nepalese"), "Myanmar": ("myanmar", "burmese"),
    "Australia": ("australia", "australian"), "Canada": ("canada", "canadian"),
    "Brazil": ("brazil", "brazilian"), "Mexico": ("mexico", "mexican"),
    "France": ("france", "french"), "Germany": ("germany", "german"),
    "Italy": ("italy", "italian"), "Poland": ("poland", "polish"),
    "South Africa": ("south africa", "south african"), "Egypt": ("egypt", "egyptian"),
    "Sudan": ("sudan", "sudanese"), "Singapore": ("singapore", "singaporean"),
    "Indonesia": ("indonesia", "indonesian"), "Vietnam": ("vietnam", "vietnamese"),
    "Philippines": ("philippines", "philippine", "filipino"),
    "United Nations": ("united nations", "un security council"),
    "NATO": ("nato", "north atlantic treaty organization"),
}
# Avoid common-noun 'turkey' and adjective 'polish' false positives.
ALIASES["Türkiye"] = ("türkiye", "turkish", "republic of turkey")
ALIASES["Poland"] = ("poland",)
PATTERNS = {
    name: re.compile(r"(?<!\w)(?:" + "|".join(re.escape(alias) for alias in aliases) + r")(?!\w)", re.IGNORECASE)
    for name, aliases in ALIASES.items()
}


def mentions(title: str, excerpt: str) -> list[str]:
    # Don't create phrase matches across title/excerpt boundary.
    return sorted(name for name, pattern in PATTERNS.items() if pattern.search(title) or pattern.search(excerpt))
