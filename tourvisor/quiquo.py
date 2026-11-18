"""Оформление подборок Моисея (Discovery, 70abaf9) для выдачи Надежды."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import html
import http.cookiejar
import json
import logging
import math
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

SITE = "https://qui-quo.ru"
ADDON_VERSION = "2.3.10"
CITY_GENITIVE = {"Новосибирск": "Новосибирска", "Москва": "Москвы", "Иркутск": "Иркутска", "Астана": "Астаны"}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
          "октября", "ноября", "декабря"]
CONFIG_FILE = Path(__file__).resolve().parents[1] / ".env"
QUOTE_URL = re.compile(r"https://qui-quo\.ru/[A-Z0-9]{4}-[A-Z0-9]{4}")
logger = logging.getLogger(__name__)

RECOMMEND = "⭐ Discovery рекомендует - отель проверен нашими туристами"
MEALS = {"RO": "RO - Без питания", "BB": "BB - Только завтрак", "HB": "HB - Завтрак и ужин", "FB": "FB - Полный пансион",
         "AI": "AI - Всё включено", "UAI": "UAI - Ультра всё включено"}
MEAL_PHRASES = {"RO": "без питания", "BB": "завтраки включены", "HB": "завтраки и ужины включены",
                "FB": "полный пансион", "AI": "всё включено", "UAI": "ультра всё включено"}
IN_COUNTRY = {   # «Интернет в Таиланде…»: где — с правильным предлогом
    "Таиланд": "в Таиланде", "Египет": "в Египте", "Турция": "в Турции", "Вьетнам": "во Вьетнаме", "ОАЭ": "в ОАЭ",
    "Шри-Ланка": "на Шри-Ланке", "Мальдивы": "на Мальдивах", "Китай": "в Китае", "Индия": "в Индии",
    "Индонезия": "в Индонезии", "Маврикий": "на Маврикии", "Сейшелы": "на Сейшелах", "Танзания": "в Танзании",
    "Оман": "в Омане", "Абхазия": "в Абхазии", "Грузия": "в Грузии", "Армения": "в Армении", "Куба": "на Кубе",
    "Доминикана": "в Доминикане", "Мексика": "в Мексике", "Тунис": "в Тунисе", "Кипр": "на Кипре", "Греция": "в Греции",
    "Черногория": "в Черногории", "Иордания": "в Иордании", "Катар": "в Катаре", "Бахрейн": "в Бахрейне",
    "Малайзия": "в Малайзии", "Филиппины": "на Филиппинах", "Япония": "в Японии", "Южная Корея": "в Южной Корее",
    "Узбекистан": "в Узбекистане", "Казахстан": "в Казахстане", "Кения": "в Кении", "ЮАР": "в ЮАР",
    "Израиль": "в Израиле", "Марокко": "в Марокко", "Камбоджа": "в Камбодже", "Сербия": "в Сербии",
}


class QuiQuoError(RuntimeError):
    pass


def nice(name: str) -> str:
    """PATTAYA PARK BEACH RESORT → Pattaya Park Beach Resort: у Турвизора API названия заглавными."""
    if name != name.upper():
        return name
    return " ".join(word.capitalize() for word in name.split())


def _segments(legs: list[dict], back: bool) -> list[dict]:
    out = []
    for leg in legs:
        start, end = leg["departure"], leg["arrival"]
        segment = {"airline": (leg.get("company") or {}).get("name", ""), "plane": leg.get("plane") or "",
                   "departureTime": start["time"], "arrivalTime": end["time"].split()[0],   # «00:25 +1» → «00:25»
                   "departureAirport": start["port"]["name"], "departureAirportID": start["port"]["id"],
                   "arrivalAirport": end["port"]["name"], "arrivalAirportID": end["port"]["id"],
                   "flightNumber": leg.get("number") or None, "departureDate": start["date"], "arrivalDate": end["date"],
                   "baggage": f'{leg["baggage"]} кг' if leg.get("baggage") else (leg.get("carryOn") or "")}
        if not back:
            segment["arrivalCity"] = end["port"]["name"]
        out.append(segment)
    return out


def item(info: dict, hotel: dict, flight: dict | None, recommended: bool) -> dict:
    """Тур qui-quo (поля — как у расширения, createItems) из актуализации тура, описания отеля и рейса Турвизора."""
    images = (hotel.get("images") or {}).get("image") or []
    images = [f"https:{src}" if src.startswith("//") else src for src in ([images] if isinstance(images, str) else images)][:10]
    adults = int(info.get("adults") or 2)
    total = int(info["price"])
    placement = info.get("placement", "").replace("взрослых", "взр").replace("взрослый", "взр")
    return {
        "checkin": "-".join(reversed(info["flydate"].split("."))), "nights": int(info["nights"]), "extra_nights": 0,
        "name": f'{nice(info["hotelname"])} {info["hotelstars"]}*', "href": info.get("fulldesclink"), "hrefUpdated": None,
        "resort": info.get("hotelregionname", ""), "board": MEALS.get(info.get("meal", ""), info.get("meal", "")),
        "room": f'{info.get("room", "")} / {placement}' if placement else info.get("room", ""),
        "price": math.ceil(total / adults), "currency": info["currency"], "country": info.get("countryname", ""),
        "operator": f'Tourvisor / {info.get("operatorname", "")}', "initial_price": total, "old_price": None,
        "crossed_out_price": None, "comment": RECOMMEND if recommended else "", "city_from": info.get("departurename", ""),
        "adults": adults, "children": int(info.get("child") or 0), "child_ages": "", "operator_sletat_id": None,
        "thumbnail": images[0] if images else info.get("hotelpicturebig"), "images": images, "tour_url": None,
        "tour_name": info.get("tourname"), "excursion": False, "book_tour_url": None, "agency_website": False,
        "pageUrl": "https://pro.tourvisor.ru/search", "competitorExts": None, "hotel_id": None,
        "hotel_desc": html.unescape(info.get("hoteldescription") or ""),
        "flight": {"sectors": [{"segments": _segments(flight["forward"], False)},
                               {"segments": _segments(flight["backward"], True)}]} if flight else None,
        "product_type": "Package", "has_discount": False, "custom_thumbnail": None,
    }


def _nights(count: int, genitive: bool = False) -> str:
    if genitive:   # «от 7 до 11 ночей», «до 21 ночи»
        return f"{count} {'ночи' if count % 10 == 1 and count % 100 != 11 else 'ночей'}"
    word = "ночь" if count % 10 == 1 and count % 100 != 11 else (
        "ночи" if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14) else "ночей")
    return f"{count} {word}"


def _day(iso: str) -> tuple[int, int]:
    year, month, day = (int(part) for part in iso.split("-"))
    return day, month


def _direct(flight: dict | None) -> bool:
    return bool(flight) and all(len(sector["segments"]) == 1 for sector in flight["sectors"])


def trip_text(items: list[dict]) -> str:
    """Коротко про поездку, только то, что общее у всех туров: куда, откуда, ночи, вылет, прямой рейс, питание.
    «Паттайя из Новосибирска: 6 ночей, вылет 8 ноября, прямой рейс, завтраки включены.»"""
    resorts = {it["resort"] for it in items}
    where = resorts.pop() if len(resorts) == 1 else items[0]["country"]
    city = items[0]["city_from"]
    nights = sorted({it["nights"] for it in items})
    parts = [_nights(nights[0]) if len(nights) == 1 else f"от {nights[0]} до {_nights(nights[-1], genitive=True)}"]
    dates = sorted({it["checkin"] for it in items})
    (d1, m1), (d2, m2) = _day(dates[0]), _day(dates[-1])
    if len(dates) == 1:
        parts.append(f"вылет {d1} {MONTHS[m1 - 1]}")
    elif m1 == m2:
        parts.append(f"вылеты с {d1} по {d2} {MONTHS[m2 - 1]}")
    else:
        parts.append(f"вылеты с {d1} {MONTHS[m1 - 1]} по {d2} {MONTHS[m2 - 1]}")
    if all(_direct(it["flight"]) for it in items):
        parts.append("прямой рейс")
    boards = {it["board"].split(" - ")[0] for it in items}
    if len(boards) == 1 and boards & MEAL_PHRASES.keys():
        parts.append(MEAL_PHRASES[boards.pop()])
    departure = f"из {CITY_GENITIVE[city]}" if city in CITY_GENITIVE else f"с вылетом из города {city}"
    return f"{where} {departure}: {', '.join(parts)}.".replace("—", "-").replace("–", "-")


def top_text(items: list[dict]) -> str:
    """Над турами (HTML: простой перенос строки qui-quo склеивает): про поездку и за кого цена (Сергей, 30.10.2026)."""
    pairs = all(it["adults"] == 2 and not it["children"] for it in items)
    note = ("❗️Стоимость указана за одного взрослого при двухместном проживании в номере." if pairs   # ❗️ — важно (Сергей)
            else "❗️Стоимость указана за всех туристов.")
    return f"<p>{html.escape(trip_text(items), quote=False)}</p><p>{note}</p>"


def esim_text(country: str) -> str:
    """Плашка под зарубежными турами со ссылкой на JusteSIM и промокодом Discovery."""
    if country == "Россия":
        return ""
    return (f"📶 Интернет {IN_COUNTRY.get(country, 'в поездке')} с первой минуты: при покупке тура у нас - "
            '<a href="https://app.justesim.com/?promocode=DISCOVERYNSK">бесплатная eSIM</a> и 250 МБ в подарок.')


class Site:
    """HTTP к qui-quo с куками кабинета: form() → (путь, куда привёл ответ; текст ответа)."""

    def __init__(self, timeout: float = 60):
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def form(self, path: str, data: dict, headers: dict | None = None) -> tuple[str, str]:
        request = urllib.request.Request(SITE + path, urllib.parse.urlencode(data).encode(),
                                         {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                where = urllib.parse.urlsplit(response.geturl())
                return where.path + (f"?{where.query}" if where.query else ""), response.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as error:
            raise QuiQuoError(f"qui-quo: {path} — HTTP {error.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise QuiQuoError(f"qui-quo: {path} — {type(error).__name__}") from None


    def check_public_page(self, url: str, top: str, bottom: str) -> None:
        """Тексты в кабинете сохраняются отдельно от создания тура."""
        try:
            with urllib.request.urlopen(url, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", "ignore")
                if response.geturl() != url:
                    raise QuiQuoError("Гостевая ссылка не открылась")
        except OSError:
            raise QuiQuoError("Гостевая ссылка не открылась") from None

        def plain(value):
            return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())

        public_text = plain(body)
        paragraphs = re.findall(r"<p>(.*?)</p>", top, flags=re.DOTALL)
        if any(plain(paragraph) not in public_text for paragraph in paragraphs):
            raise QuiQuoError("Вводная подборки не сохранилась")
        if bottom and (plain(bottom) not in public_text or "promocode=DISCOVERYNSK" not in body):
            raise QuiQuoError("Плашка eSIM не сохранилась")


class Client:
    """Создание подборки и текстов через тот же протокол, что использует Моисей."""

    def __init__(self, login: str, password: str, manager: str, addon_guid: str, site=None):
        self.login, self.password, self.manager, self.addon_guid = login, password, manager, addon_guid
        self.site = site or Site()
        self._agency = None   # (id агентства, токен, id менеджера)
        self._cabinet = False

    def _json(self, body: str, what: str) -> dict:
        try:
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError
            return result
        except ValueError:
            raise QuiQuoError(f"qui-quo: непонятный ответ ({what})") from None

    def _connect(self) -> tuple[str, str, int]:
        if self._agency:
            return self._agency
        _, body = self.site.form("/info/get-agency", {"json": json.dumps({
            "managerId": None, "addonGuid": self.addon_guid, "browser": "Firefox 130", "addonVersion": ADDON_VERSION,
            "operatingSystem": "Linux", "login": self.login, "password": self.password})})
        agency = self._json(body, "вход")
        if agency.get("error") or not agency.get("idToken"):
            raise QuiQuoError("qui-quo: вход агентства не удался")
        manager = next((m["id"] for m in agency.get("managers") or [] if m.get("name") == self.manager), None)
        if manager is None:
            raise QuiQuoError(f"qui-quo: нет менеджера «{self.manager}» (настройка quiquo_manager)")
        self._agency = (agency["id"], agency["idToken"], manager)
        return self._agency

    def create(self, items: list[dict], top: str, bottom: str) -> str:
        agency, token, manager = self._connect()
        _, body = self.site.form("/quote/add", {"json": json.dumps({
            "quoteDetails": None, "sms": None, "dontSendEmail": True, "items": items, "agency": agency, "notes": "",
            "addonVersion": ADDON_VERSION, "operatingSystem": "Linux", "browser": "Firefox 130", "postponed": False,
            "managerId": manager, "addonGuid": self.addon_guid, "quote": None, "ord": 0}, ensure_ascii=False)},
            {"Authorization": f"Token {token}"})
        answer = self._json(body, "подборка")
        if answer.get("error"):
            raise QuiQuoError("Qui-Quo отклонил создание подборки")
        quote_id = answer.get("id")
        if not isinstance(quote_id, str) or not QUOTE_URL.fullmatch(f"{SITE}/{quote_id}"):
            raise QuiQuoError("qui-quo не создал подборку")
        self._texts(quote_id, top, bottom)
        url = f"{SITE}/{quote_id}"
        self.site.check_public_page(url, top, bottom)
        return url

    def _texts(self, quote_id: str, top: str, bottom: str) -> None:
        if not self._cabinet:
            where, _ = self.site.form("/login", {"login": self.login, "password": self.password, "goto": ""})
            if where.startswith("/login"):
                raise QuiQuoError("qui-quo: вход в кабинет не удался")
            self._cabinet = True
        where, _ = self.site.form("/agency/quote/comment", {"agency-view": "true", "quote-id": quote_id,
                                                             "advanced_text": top, "advanced_bottom_text": bottom})
        if not where.startswith("/agency/quote"):
            raise QuiQuoError(f"qui-quo: тексты подборки {quote_id} не сохранились")


class TourDetails:
    """Актуализация выбранных ID тем же аккаунтом, которым выполнялся поиск."""

    def __init__(self, manager):
        self.auth = {"authlogin": manager.login, "authpass": manager.password, "format": "json"}
        origin = urllib.parse.urlsplit(manager.search_url)
        if origin.hostname not in {"tourvisor.ru", "www.tourvisor.ru", "api.tourvisor.ru"}:
            raise QuiQuoError("Неизвестный адрес API Турвизора")
        self.base = urllib.parse.urljoin(origin._replace(scheme="https").geturl(), "./")

    def call(self, script, **params):
        url = urllib.parse.urljoin(self.base, script)
        query = urllib.parse.urlencode({**self.auth, **params})
        try:
            with urllib.request.urlopen(f"{url}?{query}", timeout=8) as response:
                data = json.load(response)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


@dataclass(frozen=True)
class Selection:
    url: str
    hotels: list[str]


@dataclass(frozen=True)
class Delivery:
    url: str | None
    hotels: list[str]
    text: str


def card(tourvisor, tour_id, sold_codes, params):
    info = (tourvisor.call("actualize.php", tourid=tour_id).get("data") or {}).get("tour")
    if not info or not info.get("price"):
        return None

    try:
        if not re.fullmatch(r"[A-Z]{3}", info.get("currency") or "") or int(info["price"]) <= 0:
            return None
        adults, children = int(info["adults"]), int(info.get("child") or 0)
        expected_adults = int(params.get("adults") or adults)
        expected_children = int(params.get("child") or 0) if "child" in params else children
        if adults < 1 or children < 0 or (adults, children) != (expected_adults, expected_children):
            return None
        code = info["hotelcode"]
        hotel = (tourvisor.call("hotel.php", hotelcode=code, imgbig=1, reviews=0).get("data") or {}).get("hotel") or {}
        data = tourvisor.call("actdetail.php", tourid=tour_id)
        flights = [] if data.get("iserror") else data.get("flights") or []
        flight = next((entry for entry in flights if entry.get("isdefault")), flights[0] if flights else None)
        if not flight or not flight.get("forward") or not flight.get("backward"):
            flight = None
        try:
            return item(info, hotel, flight, str(code) in sold_codes)
        except (IndexError, KeyError, TypeError, ValueError):
            # Тур может быть доступен, даже если оператор не передал полные данные рейса.
            return item(info, hotel, None, str(code) in sold_codes)
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def make_selection(tourvisor, client, tour_ids, sold_codes, params):
    """Публикуем только выбранные поиском туры, с ценами на момент актуализации."""
    if not tour_ids:
        raise QuiQuoError("Пустой список ID")
    with ThreadPoolExecutor(max_workers=min(len(tour_ids), 4)) as pool:
        fresh = list(pool.map(lambda tour_id: card(tourvisor, tour_id, sold_codes, params), tour_ids))
    cards = [entry for entry in fresh if entry is not None]
    if len(cards) != len(tour_ids):
        raise QuiQuoError("Не все выбранные туры актуальны")

    pairs = all(entry["adults"] == 2 and not entry["children"] for entry in cards)
    ages = [str(params[key]) for key in ("child_age_1", "child_age_2", "child_age_3") if params.get(key)]
    for entry in cards:
        if not pairs:
            entry["price"] = entry["initial_price"]
        entry["child_ages"] = ",".join(ages[:entry["children"]])
    # В одной валюте цена даёт естественный порядок. Для несопоставимых валют сохраняем порядок поиска.
    if len({entry["currency"] for entry in cards}) == 1:
        cards.sort(key=lambda entry: entry["price"])
    url = client.create(cards, top_text(cards), esim_text(cards[0]["country"]))
    if not QUOTE_URL.fullmatch(url):
        raise QuiQuoError("Некорректный адрес подборки")
    return Selection(url, [entry["name"].rsplit(" ", 1)[0] for entry in cards])


def settings(path=None):
    path = path or CONFIG_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    values = {
        key.strip(): value.strip()
        for key, separator, value in (line.partition("=") for line in lines)
        if separator and not key.lstrip().startswith("#")
    }
    return values if values.get("NADEZHDA_QUOTE_PROVIDER") == "quiquo" else None


def from_settings(config, manager, tour_ids, params):
    client = Client(config["QUIQUO_LOGIN"], config["QUIQUO_PASSWORD"], config["QUIQUO_MANAGER"],
                    config["QUIQUO_GUID"], Site(timeout=12))
    sold = set(config.get("QUIQUO_SOLD_CODES", "").split(","))
    return make_selection(TourDetails(manager), client, tour_ids, sold, params)


async def publish(tourvisor, tour_ids, hotels, original, params, prefix="", *, session=None):
    """При включённом Qui-Quo: ссылка Qui-Quo, корзина с теми же ID или исходный текст."""
    tour_ids = tour_ids or []
    try:
        config = settings()
        if config is None:
            return None
        selection = await asyncio.to_thread(from_settings, config, tourvisor, tour_ids, params)
    except Exception as error:
        logger.warning("Подборка Qui-Quo не сформирована: %s", type(error).__name__)
    else:
        logger.info("Сформирована подборка Qui-Quo")
        return Delivery(selection.url, selection.hotels, prefix + f"Вот подборка туров по вашему запросу:\n{selection.url}")

    if tour_ids:
        try:
            cart_url = await asyncio.wait_for(tourvisor.get_selection_link_api(session, tour_ids, require_exact=True), timeout=40)
            if not isinstance(cart_url, str) or urllib.parse.urlsplit(cart_url).scheme != "https":
                raise ValueError("Турвизор не вернул защищённую ссылку")
        except Exception as error:
            logger.warning("Резервная корзина Турвизора недоступна: %s", type(error).__name__)
        else:
            logger.info("Отправляется резервная корзина Турвизора")
            return Delivery(cart_url, hotels or [], prefix + f"Вот подборка туров по вашему запросу:\n{cart_url}")
    return Delivery(None, hotels or [], prefix + "Ссылку на подборку сейчас открыть не получится. "
                    "Отправляю найденные варианты текстом. Цены нужно перепроверить.\n" + original)
