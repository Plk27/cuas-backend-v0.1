SUPPORTED_BANDS = (
    ("band_420_450", "420-450 MHz"),
    ("band_860_930", "860-930 MHz"),
    ("band_1170_1280", "1170-1280 MHz"),
    ("band_1560_1620", "1560-1620 MHz"),
    ("band_2400_2500", "2400-2500 MHz"),
    ("band_5700_5900", "5700-5900 MHz"),
)

SUPPORTED_BAND_IDS = frozenset(identifier for identifier, _ in SUPPORTED_BANDS)
MAX_SESSION_DURATION_SECONDS = 30

