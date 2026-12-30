"""Coarse geographic display anchors, never event or person coordinates.

These rounded display anchors are approximate regional centers. Labels are
geographical only, not statements about boundaries or sovereignty.
"""

REGION_ANCHORS = {
    "India": (22, 79), "Pakistan": (30, 70), "China": (35, 104), "Russia": (60, 95),
    "United States": (39, -98), "United Kingdom": (55, -3), "Ukraine": (49, 32),
    "Japan": (36, 138), "South Korea": (36, 128), "North Korea": (40, 127),
    "Taiwan": (24, 121), "Iran": (32, 54), "Israel": (31, 35), "Palestine": (31, 35),
    "Saudi Arabia": (24, 45), "Türkiye": (39, 35), "Syria": (35, 38), "Iraq": (33, 44),
    "Afghanistan": (34, 66), "Bangladesh": (24, 90), "Sri Lanka": (7, 81),
    "Nepal": (28, 84), "Myanmar": (21, 96), "Australia": (-25, 134), "Canada": (57, -106),
    "Brazil": (-10, -53), "Mexico": (23, -102), "France": (46, 2), "Germany": (51, 10),
    "Italy": (42, 13), "Poland": (52, 19), "South Africa": (-29, 24), "Egypt": (27, 30),
    "Sudan": (16, 30), "Singapore": (1, 104), "Indonesia": (-2, 118),
    "Vietnam": (16, 108), "Philippines": (13, 122), "Kenya": (0, 38),
    "Ethiopia": (9, 40), "Nigeria": (9, 8), "Somalia": (6, 47), "Yemen": (16, 48),
    "Oman": (21, 57), "Qatar": (25, 51), "United Arab Emirates": (24, 54),
    "Kazakhstan": (48, 68), "Uzbekistan": (41, 64), "Argentina": (-35, -64),
    "Chile": (-35, -71), "Colombia": (4, -73), "Venezuela": (7, -66),
    "Red Sea": (20, 38), "South China Sea": (13, 115), "Indian Ocean": (-15, 80),
    # Display the broad water region instead of marking a narrow choke point.
    "Persian Gulf / Gulf of Oman region": (25, 56),
    "Western Europe": (49, 8),
}
# City and subnational mentions are deliberately generalized to country/region.
REGION_ALIASES = {
    "Assam": "India", "Pune": "India", "New Delhi": "India", "Mumbai": "India",
    "Beijing": "China", "Moscow": "Russia", "Kyiv": "Ukraine", "Brussels": "Western Europe",
    "Tokyo": "Japan", "Islamabad": "Pakistan", "Kathmandu": "Nepal", "Dhaka": "Bangladesh",
    "Tehran": "Iran", "Riyadh": "Saudi Arabia", "Cairo": "Egypt", "Washington, D.C.": "United States",
    "Gaza": "Palestine", "Strait of Hormuz": "Persian Gulf / Gulf of Oman region",
}


def region_for(mention):
    region = REGION_ALIASES.get(mention, mention)
    return region if region in REGION_ANCHORS else None
