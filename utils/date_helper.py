from calendar import monthrange
from datetime import date, datetime


def add_one_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:
        return d.replace(month=2, day=28, year=d.year + 1)

def fix_date_string_ddmmyyyy(date_string: str) -> str:
    today = date.today()
    try:
        dt = datetime.strptime(date_string, "%d.%m.%Y").date()
        while dt < today:
            dt = add_one_year(dt)

        return dt.strftime("%d.%m.%Y")

    except ValueError:
        day, month, year = map(int, date_string.split("."))

        if month == 2 and day == 29:
            fixed = date(year, 2, 28)
            while fixed < today:
                fixed = add_one_year(fixed)
            return fixed.strftime("%d.%m.%Y")

        try:
            max_day = monthrange(year, month)[1]
            fixed = date(year, month, min(day, max_day))
            while fixed < today:
                fixed = add_one_year(fixed)
            return fixed.strftime("%d.%m.%Y")
        except Exception:
            raise ValueError(f"Unfixable date: {date_string}")
