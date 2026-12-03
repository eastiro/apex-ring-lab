"""Canonical map-code mapping.

The replay API reports versioned codes (mu1/mu3/mu5) while our POI/atlas data
uses the unversioned codes. King's Canyon stays out of scope (no official POI
polygon set for it) but we record it so nothing is silently dropped.
"""
REPLAY_TO_CANON = {
    "mp_rr_tropic_island_mu2": "mp_rr_tropic_island_mu2",
    "mp_rr_tropic_island": "mp_rr_tropic_island_mu2",
    "mp_rr_district_mu1": "mp_rr_district",
    "mp_rr_district_mu1_breach": "mp_rr_district",
    "mp_rr_district": "mp_rr_district",
    "mp_rr_desertlands_mu5": "mp_rr_desertlands_hu",
    "mp_rr_desertlands_hu": "mp_rr_desertlands_hu",
    "mp_rr_desertlands_mu3": "mp_rr_desertlands_hu",
    "mp_rr_desertlands_mu4": "mp_rr_desertlands_hu",
    "mp_rr_olympus_mu3": "mp_rr_olympus_mu3",
    "mp_rr_olympus": "mp_rr_olympus_mu3",
    "mp_rr_canyonlands_mu3": "OUT_OF_SCOPE_kc",
    "mp_rr_canyonlands_hu": "OUT_OF_SCOPE_kc",
}
MAPNAME = {"mp_rr_desertlands_hu": "World's Edge",
           "mp_rr_tropic_island_mu2": "Storm Point",
           "mp_rr_district": "E-District",
           "mp_rr_olympus_mu3": "Olympus"}
MAPZH = {"mp_rr_desertlands_hu": "世界尽头",
         "mp_rr_tropic_island_mu2": "风暴点",
         "mp_rr_district": "电力区域",
         "mp_rr_olympus_mu3": "奥林匹斯"}
def canon(code):
    return REPLAY_TO_CANON.get(code, code)
