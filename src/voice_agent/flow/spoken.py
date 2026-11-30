"""Facts said back to the customer in spoken Devanagari: amounts in number words and a short summary of what they told us."""
from typing import Any

_UNDER_100 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस "
    "चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ "
    "साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी "
    "अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
assert len(_UNDER_100) == 100


def hindi_number(n: int) -> str:
    """4200 -> "चार हज़ार दो सौ" (up to ninety-nine lakh; beyond that, the digits)."""
    if n < 100:
        return _UNDER_100[n]
    for unit, name in ((100000, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= unit:
            head, rest = divmod(n, unit)
            if head >= 100:
                break
            said = f"{_UNDER_100[head]} {name}"
            return said if rest == 0 else f"{said} {hindi_number(rest)}"
    return str(n)


def spoken_amount(n: int) -> str:
    """Money the way people say it: 1500 "डेढ़ हज़ार", 2500 "ढाई हज़ार", 3500 "साढ़े तीन हज़ार", 3000 "तीन हज़ार"."""
    if 1000 <= n < 10000 and n % 1000 == 500:
        thousands = n // 1000
        return {1: "डेढ़ हज़ार", 2: "ढाई हज़ार"}.get(thousands, f"साढ़े {_UNDER_100[thousands]} हज़ार")
    return hindi_number(n)


_ROOF = {"rcc": "लेंटर वाली", "tin_square": "टीन की"}  # what they said, never a verdict on it


def summary_text(fields: dict[str, Any]) -> str | None:
    """"आपका bill लगभग तीन हज़ार आता है, छत लेंटर वाली और लगभग चार सौ square feet की है और आप Pune में हैं": what they told us,
    for "तो {summary}" before the visit slots. None if there are fewer than two facts to say back."""
    parts = []
    if (bill := fields.get("bill_amount")) is not None:
        parts.append(f"आपका bill लगभग {spoken_amount(bill)} आता है")
    roof, area = _ROOF.get(fields.get("roof_type")), fields.get("roof_area_sqft")
    if roof and area:
        parts.append(f"छत {roof} और लगभग {hindi_number(area)} square feet की है")
    elif roof:
        parts.append(f"छत {roof} है")
    elif area:
        parts.append(f"छत लगभग {hindi_number(area)} square feet की है")
    if city := fields.get("city"):
        parts.append(f"आप {city} में हैं")
    if len(parts) < 2:
        return None
    return ", ".join(parts[:-2] + [" और ".join(parts[-2:])]) if len(parts) > 2 else " और ".join(parts)
