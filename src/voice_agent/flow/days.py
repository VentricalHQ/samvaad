"""Visit-day helpers: the call date in India, and how a day is spoken to the customer."""
from datetime import date, datetime, timedelta, timezone

# India has no daylight saving, so a fixed +05:30 offset is exact (and needs no tz database in the container).
IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS_AHEAD = 14  # a visit can be booked 1..14 days ahead; later is a follow-up call

WEEKDAYS_HI = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
MONTHS_HI = ["जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
SLOT_SPOKEN = {1: "सुबह साढ़े नौ से साढ़े ग्यारह", 2: "दोपहर साढ़े बारह से ढाई", 3: "शाम चार से छह"}  # for TTS


def ist_date(timestamp: float) -> date:
    return datetime.fromtimestamp(timestamp, IST).date()


def day_label(day: date, today: date) -> str:
    """How the day is spoken: "कल", "परसों", or "सोमवार, 30 नवंबर"."""
    delta = (day - today).days
    if delta == 1:
        return "कल"
    if delta == 2:
        return "परसों"
    return f"{WEEKDAYS_HI[day.weekday()]}, {day.day} {MONTHS_HI[day.month - 1]}"


HOUR_WORDS_HI = {1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पाँच", 6: "छह", 7: "सात", 8: "आठ", 9: "नौ", 10: "दस", 11: "ग्यारह",
                 12: "बारह"}


def clock_label(at: datetime) -> str:
    """The time of day as it is spoken: "शाम पाँच बजे", "सुबह साढ़े नौ बजे"."""
    period = "सुबह" if at.hour < 12 else "दोपहर" if at.hour < 16 else "शाम" if at.hour < 20 else "रात"
    word = HOUR_WORDS_HI[at.hour % 12 or 12]
    if at.minute == 0:
        said = f"{word} बजे"
    elif at.minute == 15:
        said = f"सवा {word} बजे"
    elif at.minute == 30:
        said = f"साढ़े {word} बजे"
    elif at.minute == 45:
        said = f"पौने {HOUR_WORDS_HI[(at.hour + 1) % 12 or 12]} बजे"
    else:
        said = f"{word} बजकर {at.minute} मिनट"
    return f"{period} {said}"


def callback_label(at: datetime, now: datetime) -> str:
    """"कल शाम पाँच बजे", "आज दोपहर दो बजे", "सोमवार, 30 नवंबर सुबह ग्यारह बजे"."""
    day = "आज" if at.date() == now.date() else day_label(at.date(), now.date())
    return f"{day} {clock_label(at)}"
