"""English dictionary of explicit public geographical and institutional mentions."""
import re

from app.entities_v2 import ALIASES as BASE_ALIASES

ORGS = {
    "European Union": ("european union", "eu council", "european commission", "EU"),
    "United Nations": ("united nations", "un security council", "UN", "UNSC"),
    "NATO": ("north atlantic treaty organization", "north atlantic treaty organisation", "NATO"),
    "World Health Organization": ("world health organization", "world health organisation", "WHO"),
    "International Monetary Fund": ("international monetary fund", "IMF"),
    "World Bank": ("world bank",),
    "World Trade Organization": ("world trade organization", "world trade organisation", "WTO"),
    "International Atomic Energy Agency": ("international atomic energy agency", "IAEA"),
    "African Union": ("african union",),
    "ASEAN": ("association of southeast asian nations", "ASEAN"),
    "BRICS": ("BRICS",),
    "G7": ("group of seven", "G7"),
    "G20": ("group of twenty", "G20"),
    "International Committee of the Red Cross": ("international committee of the red cross", "ICRC"),
    "UNHCR": ("united nations high commissioner for refugees", "UNHCR"),
    "World Food Programme": ("world food programme", "world food program", "WFP"),
    "European Central Bank": ("european central bank", "ECB"),
    "Reserve Bank of India": ("reserve bank of india", "RBI"),
    "International Energy Agency": ("international energy agency", "IEA"),
    "OPEC": ("organization of the petroleum exporting countries", "OPEC"),
}
PLACES = {
    "Assam": ("assam",), "Pune": ("pune",), "New Delhi": ("new delhi",),
    "Mumbai": ("mumbai",), "Beijing": ("beijing",), "Moscow": ("moscow",),
    "Kyiv": ("kyiv", "kiev"), "Brussels": ("brussels",), "Tokyo": ("tokyo",),
    "Islamabad": ("islamabad",), "Kathmandu": ("kathmandu",), "Dhaka": ("dhaka",),
    "Tehran": ("tehran",), "Riyadh": ("riyadh",), "Cairo": ("cairo",),
    "Washington, D.C.": ("washington, d.c.", "washington dc"),
    "Red Sea": ("red sea",), "South China Sea": ("south china sea",),
    "Indian Ocean": ("indian ocean",), "Strait of Hormuz": ("strait of hormuz",),
    "Kenya": ("kenya", "kenyan"), "Ethiopia": ("ethiopia", "ethiopian"),
    "Nigeria": ("nigeria", "nigerian"), "Somalia": ("somalia", "somali"),
    "Yemen": ("yemen", "yemeni"), "Oman": ("oman", "omani"), "Qatar": ("qatar", "qatari"),
    "United Arab Emirates": ("united arab emirates", "UAE"),
    "Kazakhstan": ("kazakhstan", "kazakh"), "Uzbekistan": ("uzbekistan", "uzbek"),
    "Argentina": ("argentina", "argentinian"), "Chile": ("chile", "chilean"),
    "Colombia": ("colombia", "colombian"), "Venezuela": ("venezuela", "venezuelan"),
    "United States": (*BASE_ALIASES["United States"], "US", "USA"),
    "United Kingdom": (*BASE_ALIASES["United Kingdom"], "UK"),
}
ALIASES = {**BASE_ALIASES, **PLACES, **ORGS}
# Acronyms are case sensitive, full names case insensitive. WHO/us in ordinary
# prose are not entities. Acronym mentions remain lexical clues, not identity verification.
PATTERNS = {
    name: re.compile(r"(?<!\w)(?:" + "|".join(
        re.escape(alias) if alias.isupper() else "(?i:" + re.escape(alias) + ")"
        for alias in aliases) + r")(?!\w)")
    for name, aliases in ALIASES.items()
}


def entity_kind(name):
    return "organization" if name in ORGS else "place" if name in ALIASES else "unknown"


def mentions(title, excerpt):
    names = set()
    for text in (title, excerpt):
        candidates = [(m.start(), m.end(), name) for name, pattern in PATTERNS.items() for m in pattern.finditer(text)]
        occupied = []
        for start, end, name in sorted(candidates, key=lambda x: (-(x[1]-x[0]), x[0], x[2])):
            if not any(start < b and end > a for a, b in occupied):
                occupied.append((start, end))
                names.add(name)
    return sorted(names)
