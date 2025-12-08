from datetime import datetime, date
from calendar import monthrange

def fix_date_string_ddmmyyyy(date_string: str) -> str:
    try:
        dt = datetime.strptime(date_string, "%d.%m.%Y").date()
        return dt.strftime("%d.%m.%Y")

    except ValueError:
        day, month, year = map(int, date_string.split("."))

        if month == 2 and day == 29:
            fixed = date(year, 2, 28)
            return fixed.strftime("%d.%m.%Y")

        try:
            max_day = monthrange(year, month)[1]
            fixed = date(year, month, min(day, max_day))
            return fixed.strftime("%d.%m.%Y")
        except Exception:
            raise ValueError(f"Unfixable date: {date_string}")
