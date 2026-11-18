import asyncio
import json
import random
import time
from collections import defaultdict
from datetime import datetime, timedelta
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Optional

from aiohttp import ClientSession, ClientTimeout
from aiohttp.client_exceptions import ClientError
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from selenium import webdriver
from utils.date_helper import fix_date_string_ddmmyyyy


class TourvisorManager:
    def __init__(
        self,
        search_url: str,
        result_url: str,
        login: str,
        password: str,
        web_search_url: str,
        web_login: str,
        web_password: str,
        cart_url: str,
        manager_id: int,
        selection_referrer: str,
        dict_rel_path: str,
    ) -> None:
        self.dict_path = Path(__file__).parent.parent.joinpath(dict_rel_path)

        self.departure_dict: dict[str, Any] = {}
        self.country_dict: dict[str, Any] = {}
        self.region_dict: dict[str, Any] = {}
        self.subregion_dict: dict[str, Any] = {}
        self.meal_dict: dict[str, Any] = {}
        self.meal_web_dict: dict[str, Any] = {}
        self.params_in_russian_dict: dict[str, Any] = {}
        self.months_dict: dict[str, Any] = {}
        self.services_dict: dict[str, Any] = {}
        self.populate_dicts()

        self.search_url = search_url
        self.result_url = result_url
        self.login = login
        self.password = password

        self.web_search_url = web_search_url
        self.web_login = web_login
        self.web_password = web_password
        self.cart_url = cart_url
        self.manager_id = manager_id
        self.selection_referrer = selection_referrer
        self._driver: webdriver.Chrome | None = None
        self.selenium_dir = str(Path(__file__).parent.parent / "selenium")

    @property
    def driver(self) -> webdriver.Chrome:
        assert self._driver is not None, "WebDriver is not initialized"
        return self._driver

    @driver.setter
    def driver(self, value: webdriver.Chrome | None) -> None:
        self._driver = value

    @staticmethod
    def promote_minors_16_plus(params: dict[str, Any]) -> dict[str, Any]:
        params = dict(params)

        try:
            child_count = int(str(params.get("child")))
        except ValueError:
            child_count = 0

        ages = []
        for i in range(1, 4):
            if i > child_count:
                break
            try:
                ages.append(int(str(params.get(f"child_age_{i}"))))
            except ValueError:
                ages.append(0)

        promoted_count = sum(1 for age in ages if age >= 16)
        if promoted_count == 0:
            return params

        remaining_ages = [age for age in ages if age < 16]

        adults_str = str(params.get("adults") or "0")
        try:
            adults_base = int(adults_str)
        except ValueError:
            adults_base = 0

        params["adults"] = str(adults_base + promoted_count)
        params["child"] = str(len(remaining_ages))
        for i in range(3):
            params[f"child_age_{i + 1}"] = (
                str(remaining_ages[i]) if i < len(remaining_ages) else "0"
            )

        return params

    def get_request_params(
        self, params: dict[str, Any], services: Optional[dict[str, str]] = None
    ) -> dict[str, dict[str, Any]]:
        params = self.promote_minors_16_plus(params)
        params_processed: dict[str, dict[str, Any]] = {
            "api_params": {},
            "web_params": {},
        }
        departure = params.get("departure")
        if departure:
            params_processed["api_params"]["departure"] = self.departure_dict.get(
                departure.lower()
            )
            if departure.lower() in (
                "санкт-петербург",
                "санкт петербург",
                "спб",
                "с.петербург",
                "питер",
                "петербург",
            ):
                departure = "С.Петербург"
            elif departure.lower() == "нижний новгород":
                departure = "Н.Новгород"
            elif departure.lower() in (
                "петропавловск-камчатский",
                "петропавловск камчатский",
            ):
                departure = "П.Камчатский"
            elif departure.lower() in ("южно-сахалинск", "южно сахалинск"):
                departure = "Ю.Сахалинск"
            elif departure and departure.lower() == "минеральные воды":
                departure = "Мин.Воды"
        else:
            params_processed["api_params"]["departure"] = None

        params_processed["web_params"]["departure"] = departure

        country = params.get("country")
        if country:
            params_processed["api_params"]["country"] = self.country_dict.get(
                country.lower()
            )
        params_processed["web_params"]["country"] = country

        region_value = params.get(
            "regions"
        )  # region value may be 0 if not found in the request
        if region_value and region_value != 0 and region_value != "0" and region_value != "NULL":
            region_code = self.region_dict.get(region_value.lower())
            params_processed["api_params"]["regions"] = region_code
            if region_code:  # meaning if we found it in dictionary. If we didn't we will still search tours so – leave it as 0
                if region_value.lower() == "шарм эль шейх":
                    region_value = "Шарм-Эль-Шейх"
                params_processed["web_params"]["regions"] = region_value
            else:
                params_processed["web_params"]["regions"] = 0
        else:
            params_processed["api_params"]["regions"] = 0
            params_processed["web_params"]["regions"] = 0

        # there are cases when gpt gets region as subregion
        subregion_value = params.get(
            "subregions"
        )  # subregion value is not used in web selection now as we can filter the needed info by hotels
        if subregion_value and subregion_value != 0 and subregion_value != "0":
            subregion = self.subregion_dict.get(subregion_value.lower())
            if subregion is None:
                region = self.region_dict.get(subregion_value.lower())
                if (
                    region is not None
                    and params_processed["api_params"]["regions"] == 0
                    and params_processed["web_params"]["regions"] == 0
                ):
                    params_processed["api_params"]["regions"] = region
                    params_processed["web_params"]["regions"] = subregion_value
                    params_processed["api_params"]["subregions"] = 0
                    params_processed["web_params"]["subregions"] = 0
            else:
                params_processed["api_params"]["subregions"] = subregion
                params_processed["web_params"]["subregions"] = subregion_value
        elif subregion_value:
            params_processed["api_params"]["subregions"] = int(subregion_value)
            params_processed["web_params"]["subregions"] = int(subregion_value)
        else:
            params_processed["api_params"]["subregions"] = None
            params_processed["web_params"]["subregions"] = None

        date_from = params.get("date_from")
        date_to = params.get("date_to")
        date_from = (
            fix_date_string_ddmmyyyy(date_from)
            if date_from and date_from != "NULL"
            else None
        )
        date_to = (
            fix_date_string_ddmmyyyy(date_to) if date_to and date_to != "NULL" else None
        )
        if date_from and not date_to:
            date_to = TourvisorManager.add_days(date_from, 5)
        elif date_to and not date_from:
            date_from = TourvisorManager.subtract_days(date_to, 5)
        params_processed["api_params"]["date_from"] = date_from
        params_processed["web_params"]["date_from"] = date_from
        params_processed["api_params"]["date_to"] = date_to
        params_processed["web_params"]["date_to"] = date_to

        params_processed["api_params"]["nights_from"] = params.get("nights_from")
        params_processed["web_params"]["nights_from"] = params.get("nights_from")

        params_processed["api_params"]["nights_to"] = params.get("nights_to")
        params_processed["web_params"]["nights_to"] = params.get("nights_to")

        params_processed["api_params"]["adults"] = params.get("adults")
        params_processed["web_params"]["adults"] = params.get("adults")

        adults_more_than_n_raw = params.get("adults_more_than_n")
        try:
            adults_more_than_n = int(str(adults_more_than_n_raw))
        except (ValueError, TypeError):
            adults_more_than_n = 0
        params_processed["api_params"]["adults_more_than_n"] = adults_more_than_n
        params_processed["web_params"]["adults_more_than_n"] = adults_more_than_n

        child = params.get("child")
        if child and child != "NULL" and isinstance(child, (int, float, str)):
            params_processed["api_params"]["child"] = int(child)
            params_processed["web_params"]["child"] = int(child)
        else:
            params_processed["api_params"]["child"] = 0
            params_processed["web_params"]["child"] = 0

        child_age_1 = params.get("child_age_1")
        if (
            child_age_1
            and child_age_1 != "NULL"
            and isinstance(child_age_1, (int, float, str))
        ):
            params_processed["api_params"]["child_age_1"] = int(child_age_1)
            params_processed["web_params"]["child_age_1"] = int(child_age_1)
        else:
            params_processed["api_params"]["child_age_1"] = 0
            params_processed["web_params"]["child_age_1"] = 0

        child_age_2 = params.get("child_age_2")
        if (
            child_age_2
            and child_age_2 != "NULL"
            and isinstance(child_age_2, (int, float, str))
        ):
            params_processed["api_params"]["child_age_2"] = int(child_age_2)
            params_processed["web_params"]["child_age_2"] = int(child_age_2)
        else:
            params_processed["api_params"]["child_age_2"] = 0
            params_processed["web_params"]["child_age_2"] = 0

        child_age_3 = params.get("child_age_3")
        if (
            child_age_3
            and child_age_3 != "NULL"
            and isinstance(child_age_3, (int, float, str))
        ):
            params_processed["api_params"]["child_age_3"] = int(child_age_3)
            params_processed["web_params"]["child_age_3"] = int(child_age_3)
        else:
            params_processed["api_params"]["child_age_3"] = 0
            params_processed["web_params"]["child_age_3"] = 0

        params_processed["api_params"]["stars"] = params.get("stars")
        params_processed["web_params"]["stars"] = params.get("stars")

        meal_value = params.get("meal")
        if meal_value and meal_value != 0 and meal_value != "0":
            params_processed["api_params"]["meal"] = self.meal_dict.get(
                meal_value.lower()
            )
            params_processed["web_params"]["meal"] = self.meal_web_dict.get(
                meal_value.lower()
            )
        elif meal_value:
            params_processed["api_params"]["meal"] = int(meal_value)
            params_processed["web_params"]["meal"] = int(meal_value)
        else:
            params_processed["api_params"]["meal"] = None
            params_processed["web_params"]["meal"] = None

        min_budget = params.get("min_budget")
        if isinstance(min_budget, str) and not min_budget == "NULL":
            min_budget_value = int(min_budget)
        else:
            min_budget_value = 0
        params_processed["api_params"]["min_budget"] = min_budget_value
        params_processed["web_params"]["min_budget"] = min_budget_value

        max_budget = params.get("max_budget")
        if isinstance(max_budget, str) and not max_budget == "NULL":
            max_budget_value = int(max_budget)
        else:
            max_budget_value = 0
        params_processed["api_params"]["max_budget"] = max_budget_value
        params_processed["web_params"]["max_budget"] = max_budget_value

        if services:
            services_list_api = []
            services_list_web = []
            for service in services.keys():
                code = self.services_dict.get(service.lower())
                if code:
                    services_list_api.append(code)
                    services_list_web.append(service.capitalize())
            params_processed["api_params"]["services"] = ",".join(services_list_api)
            params_processed["web_params"]["services"] = services_list_web

        cheapest = params.get("cheapest")
        if isinstance(cheapest, str):
            cheapest = int(cheapest)
        else:
            cheapest = 0
        params_processed["api_params"]["cheapest"] = cheapest
        params_processed["web_params"]["cheapest"] = cheapest

        return params_processed

    async def search_tours(
        self, session: ClientSession, params: dict[str, Any]
    ) -> tuple[str | None, list[str] | None, list[str] | None]:
        date_from = params.get("date_from")
        date_to = params.get("date_to")

        params_request = {
            "authlogin": self.login,
            "authpass": self.password,
            "departure": params.get("departure"),
            "country": params.get("country"),
            "datefrom": date_from,
            "dateto": date_to,
            "nightsfrom": params.get("nights_from"),
            "nightsto": params.get("nights_to"),
            "adults": params.get("adults"),
            "rating": 4,
            "hideregular": 1,
            "format": "json",
        }
        regions = params.get("regions")
        if regions:
            params_request["regions"] = regions
        subregions = params.get("subregions")
        if subregions:
            params_request["subregions"] = subregions
        min_budget = params.get("min_budget")
        if isinstance(min_budget, int | float | str):
            if int(min_budget) > 0:
                params_request["pricefrom"] = int(min_budget)
        max_budget = params.get("max_budget")
        if isinstance(max_budget, int | float | str):
            max_budget = int(max_budget)
            if max_budget > 0:
                params_request["priceto"] = round(max_budget * 1.15)
        else:
            max_budget = 0
        child = params.get("child")
        if isinstance(child, int | float | str):
            if int(child) > 0:
                params_request["child"] = child
        child_age_1 = params.get("child_age_1")
        if isinstance(child_age_1, int | float | str):
            if int(child_age_1) > 0:
                params_request["childage1"] = child_age_1
        child_age_2 = params.get("child_age_2")
        if isinstance(child_age_2, int | float | str):
            if int(child_age_2) > 0:
                params_request["childage2"] = child_age_2
        child_age_3 = params.get("child_age_3")
        if isinstance(child_age_3, int | float | str):
            if int(child_age_3) > 0:
                params_request["childage3"] = child_age_3
        stars = params.get("stars")
        if isinstance(stars, int | float | str):
            if int(stars) > 0:
                params_request["stars"] = stars
        meal = params.get("meal")
        if meal:
            params_request["meal"] = meal
        services = params.get("services")
        if services:
            params_request["services"] = services
        cheapest = params.get("cheapest")
        if isinstance(cheapest, int | float | str):
            cheapest = int(cheapest)
        else:
            cheapest = 0

        tries = 5
        while tries > 0:
            try:
                async with session.get(
                    self.search_url,
                    params=params_request,
                    timeout=ClientTimeout(total=10),
                ) as resp:
                    if resp.status == 204:
                        return None, None, None

                    resp.raise_for_status()
                    data = await resp.json()

                request_id = data["result"]["requestid"]

                params_result = {
                    "authlogin": self.login,
                    "authpass": self.password,
                    "requestid": request_id,
                    "type": "status",
                    "format": "json",
                }

                progress = 0
                status = defaultdict(int)
                while progress < 100:
                    async with session.get(
                        self.result_url,
                        params=params_result,
                        timeout=ClientTimeout(total=10),
                    ) as resp:
                        resp.raise_for_status()
                        result_data = await resp.json()

                    status = result_data["data"]["status"]
                    try:
                        progress = status["progress"]
                    except KeyError:
                        progress = 0

                    if progress < 100:
                        await asyncio.sleep(5)

                hotels_found = status["hotelsfound"]
                if hotels_found == 0:
                    return None, None, None

                params_result["type"] = "result"
                params_result["onpage"] = hotels_found

                async with session.get(
                    self.result_url,
                    params=params_result,
                    timeout=ClientTimeout(total=10),
                ) as resp:
                    resp.raise_for_status()
                    search_result = await resp.json()

                selection, hotel_list, tour_ids = self.create_selection(
                    search_result,
                    hotels_found,
                    max_budget,
                    cheapest,
                )

                return selection, hotel_list, tour_ids

            except (ClientError, asyncio.TimeoutError):
                tries -= 1
                await asyncio.sleep(2)

        return None, None, None

    async def get_selection_link_api(
        self, session: ClientSession, tour_ids: list[str], *, require_exact: bool = False
    ) -> str:
        """Create a Tourvisor selection through the private cart endpoint."""
        if not tour_ids:
            raise ValueError("Cannot create a selection without tour IDs")
        if self.manager_id <= 0:
            raise ValueError("TOURVISOR_MANAGER_ID is not configured")

        cart_id = 0
        selection_link: str | None = None
        for tour_id in tour_ids:
            request_params = {
                "format": "json",
                "currency": 0,
                "managerid": self.manager_id,
                "tourid": tour_id,
                "action": "add",
                "cartid": cart_id,
                "referrer": self.selection_referrer,
            }
            async with session.get(
                self.cart_url,
                params=request_params,
                timeout=ClientTimeout(total=20),
            ) as response:
                response.raise_for_status()
                response_data = await response.json()

            status = response_data.get("status") or {}
            new_cart_id = status.get("cartid")
            if not new_cart_id:
                raise ValueError("Tourvisor did not return a cart ID")
            returned_tour_ids = {str(value) for value in status.get("tourids", [])}
            if str(tour_id) not in returned_tour_ids:
                raise ValueError("Tourvisor did not add the requested tour to the cart")
            cart_id = int(new_cart_id)
            selection_link = (response_data.get("info") or {}).get("share", {}).get(
                "link"
            )

        if require_exact and returned_tour_ids != {str(tour_id) for tour_id in tour_ids}:
            raise ValueError("Tourvisor cart does not contain the exact selection")
        return selection_link or f"{self.selection_referrer}#tvcartid={cart_id}"

    def populate_dicts(self) -> None:
        with open(self.dict_path, "r") as dict_file:
            whole_dict = json.load(dict_file)
            self.departure_dict = whole_dict["departures"]
            self.country_dict = whole_dict["countries"]
            self.region_dict = whole_dict["regions"]
            self.subregion_dict = whole_dict["subregions"]
            self.params_in_russian_dict = whole_dict["search_params_in_russian"]
            self.meal_dict = whole_dict["meals"]
            self.meal_web_dict = whole_dict["meals_web"]
            self.months_dict = whole_dict["months_dict"]
            self.services_dict = whole_dict["services"]

    @staticmethod
    def create_selection(
        search_result: dict[str, Any], hotels_found: int, max_budget: int, cheapest: int
    ) -> tuple[str, list[str], list[str]]:
        hotel_list = []
        tour_ids = []

        if cheapest:
            tours_list = search_result["data"]["result"]["hotel"]
        else:
            tours_list = search_result["data"]["result"]["hotel"][::-1]

        selection_message = ""
        number = 0
        tours_above_budget = 0
        for hotel in tours_list:
            tour = hotel["tours"]["tour"][0]
            price = int(tour["price"])
            if price >= max_budget:
                tours_above_budget += 1
                if tours_above_budget > 2 and max_budget != 0:
                    continue

            if number == 4:
                break
            number += 1
            selection_message += "\n{number}. Курорт: {region_name}\nКоличество ночей: {nights}\nДата вылета: {fly_date}\nНазвание отеля: {hotel_name}\nКоличество звёзд отеля: {hotel_stars}\nПитание: {meal_russian}\nСтоимость: {price} рублей\n".format(
                number=number,
                region_name=hotel["regionname"],
                nights=hotel["tours"]["tour"][0]["nights"],
                fly_date=hotel["tours"]["tour"][0]["flydate"],
                hotel_name=hotel["hotelname"],
                hotel_stars=hotel["hotelstars"],
                meal_russian=hotel["tours"]["tour"][0]["mealrussian"],
                price=hotel["tours"]["tour"][0]["price"],
            )
            hotel_list.append(hotel["hotelname"])
            tour_id = tour.get("tourid") or tour.get("tourId") or tour.get("id")
            if tour_id is None:
                raise KeyError("Tourvisor result does not contain a tour ID")
            tour_ids.append(str(tour_id))

        if hotels_found == 1:
            selection_message += f"\nК сожалению, по вашему запросу удалось найти только этот {hotels_found} отель."
        elif hotels_found == 2 or hotels_found == 3:
            selection_message += f"\nК сожалению, по вашему запросу удалось найти только эти {hotels_found} отеля."

        return selection_message, hotel_list, tour_ids

    def _reset_selection_cart(self) -> None:
        """Click 'Новая подборка' → 'Начать новую подборку' to clear the active cart.
        Safe to call even when no cart exists — times out silently in that case."""
        try:
            self.driver.execute_script("window.scrollTo(0, 0);")
            new_selection_button = WebDriverWait(self.driver, 10).until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//button[.//div[normalize-space()='Новая подборка']]")
                )
            )
            self._safe_click(new_selection_button)
            WebDriverWait(self.driver, 10).until(
                EC.visibility_of_element_located((By.CLASS_NAME, "TVActionsModal"))
            )
            start_new_button = WebDriverWait(self.driver, 10).until(
                EC.element_to_be_clickable((By.CLASS_NAME, "TVNewCartConfirmYes"))
            )
            self._safe_click(start_new_button)
            WebDriverWait(self.driver, 10).until(
                EC.invisibility_of_element_located((By.CLASS_NAME, "TVActionsModal"))
            )
        except TimeoutException:
            pass  # no active cart, nothing to reset

    def _safe_click(self, element, retries: int = 3) -> None:
        for attempt in range(retries):
            try:
                element.click()
                return
            except ElementClickInterceptedException:
                if attempt == retries - 1:
                    self.driver.execute_script("arguments[0].click();", element)
                    return
                time.sleep(0.5)

    def get_selection_link(self, params: dict[str, Any], hotels: list[str]) -> str:
        chrome_options = Options()
        chrome_options.add_argument(f"user-data-dir={self.selenium_dir}")
        chrome_options.add_argument("--headless=new")  # or just "--headless"
        chrome_options.add_argument("--window-size=2560,1600")  # <-- set screen size
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        if self._driver:
            self._driver.quit()
        self.driver = webdriver.Chrome(options=chrome_options)

        date_from: str = params["date_from"]
        date_to: str = params["date_to"]
        today = datetime.today().date()
        if datetime.strptime(date_from, "%d.%m.%Y").date() < today:
            date_from = today.strftime("%d.%m.%Y")
        if datetime.strptime(date_to, "%d.%m.%Y").date() < today:
            date_to = today.strftime("%d.%m.%Y")
        departure: str = params["departure"]
        country: str = params["country"]
        nights_from = params["nights_from"]
        nights_to = params["nights_to"]
        child_age_1 = params["child_age_1"]
        child_age_2 = params["child_age_2"]
        child_age_3 = params["child_age_3"]
        adults = params["adults"]
        stars = params["stars"]
        meal = params["meal"]
        regions = params["regions"]
        min_budget = params["min_budget"]
        max_budget = params["max_budget"]
        services = params.get("services")

        wait = WebDriverWait(self.driver, 15)
        self.driver.set_page_load_timeout(30)
        self.driver.get(self.web_search_url)
        if self.driver.current_url != "https://pro.tourvisor.ru/search":
            email_input = wait.until(
                EC.presence_of_element_located((By.XPATH, "//input[@type='email']"))
            )
            email_input.click()
            email_input.send_keys(self.web_login)
            password_input = wait.until(
                EC.presence_of_element_located((By.XPATH, "//input[@type='password']"))
            )
            password_input.click()
            password_input.send_keys(self.web_password)
            password_input.send_keys(Keys.ENTER)

        departure_filter_button = wait.until(
            EC.element_to_be_clickable((By.CLASS_NAME, "TVDepartureFilter"))
        )
        departure_filter_button.click()

        wait.until(
            EC.visibility_of_element_located(
                (By.CSS_SELECTOR, "div.TVTooltip.TVDepartureSelectTooltip")
            )
        )
        departure_exact_button = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    f"//div[contains(@class,'TVDepartureSelectTooltip')]"
                    f"//div[contains(@class,'TVDepartureTableControl')]"
                    f"//*[contains(text(), '{departure}')]",
                )
            )
        )
        departure_exact_button.click()
        time.sleep(0.3)

        country_filter_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVCountryFilter"))
        )
        country_filter_button.click()
        try:
            for _ in range(3):
                try:
                    country_item = wait.until(
                        EC.presence_of_element_located(
                            (
                                By.XPATH,
                                f"//div[contains(@class,'TVCountryAirportList')]//*[normalize-space()='{country}']",
                            )
                        )
                    )
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block:'center', inline:'nearest'});",
                        country_item,
                    )
                    wait.until(EC.element_to_be_clickable(country_item))
                    country_item.click()
                    break
                except StaleElementReferenceException:
                    continue

            time.sleep(0.3)
        except NoSuchElementException as original_exc:
            raise NoSuchElementException(
                "There are no tours to this destination from the chosen city."
            ) from original_exc
        except TimeoutException as original_exc:
            raise NoSuchElementException(
                "Clicker died by timeout while trying to find the chosen country."
            ) from original_exc

        dates_filter_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVFlyDatesFilter"))
        )
        dates_filter_button.click()

        date_from_object = datetime.strptime(date_from, "%d.%m.%Y").date()
        date_from_month_russian = self.months_dict.get(date_from_object.strftime("%B"))

        visible_months = [month for month in self.get_visible_months(wait)]
        while date_from_month_russian not in visible_months:
            current_state = self.get_visible_months(wait)
            visible_months.extend(current_state)

            next_month_button = wait.until(
                EC.presence_of_element_located(
                    (By.CLASS_NAME, "TVCalendarSliderViewRightButton")
                )
            )
            next_month_button.click()

            wait.until(lambda d: self.get_visible_months(wait) != current_state)
            time.sleep(0.3)

        date_from_day = date_from_object.day
        date_from_calendar = wait.until(
            EC.visibility_of_element_located(
                (
                    By.XPATH,
                    f"//div[@class='TVCalendarSheetControl'][.//div[contains(text(), '{date_from_month_russian}')]]",
                )
            )
        )
        date_from_calendar.find_element(
            By.XPATH, f".//t-td[@data-value={date_from_day}]"
        ).click()
        time.sleep(0.3)

        date_to_object = datetime.strptime(date_to, "%d.%m.%Y").date()
        date_to_month_russian = self.months_dict.get(date_to_object.strftime("%B"))

        while date_to_month_russian not in visible_months:
            current_state = self.get_visible_months(wait)
            visible_months.extend(current_state)

            next_month_button = wait.until(
                EC.presence_of_element_located(
                    (By.CLASS_NAME, "TVCalendarSliderViewRightButton")
                )
            )
            next_month_button.click()

            wait.until(lambda d: self.get_visible_months(wait) != current_state)
            time.sleep(0.3)

        date_to_day = date_to_object.day
        date_to_calendar = wait.until(
            EC.visibility_of_element_located(
                (
                    By.XPATH,
                    f"//div[@class='TVCalendarSheetControl'][.//div[contains(text(), '{date_to_month_russian}')]]",
                )
            )
        )
        date_to_calendar.find_element(
            By.XPATH, f".//t-td[@data-value={date_to_day}]"
        ).click()
        time.sleep(0.3)

        nights_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVNightsFilter"))
        )
        nights_button.click()
        time.sleep(0.3)
        nights_from_button = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    f"//div[contains(@class, 'TVRangeTableCell')]//div[@class='TVRangeCellLabel' and text()='{nights_from}']/..",
                )
            )
        )
        nights_from_button.click()
        nights_to_button = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    f"//div[contains(@class, 'TVRangeTableCell')]//div[@class='TVRangeCellLabel' and text()='{nights_to}']/..",
                )
            )
        )
        nights_to_button.click()

        children_age = []
        if int(child_age_1) > 0:
            children_age.append(int(child_age_1))
        if int(child_age_2) > 0:
            children_age.append(int(child_age_2))
        if int(child_age_3) > 0:
            children_age.append(int(child_age_3))

        tourists_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVTouristsFilter"))
        )
        tourists_button.click()
        minus_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVTouristContentMinus"))
        )
        minus_button.click()
        plus_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVTouristContentPlus"))
        )
        for _ in range(int(adults) - 1):
            plus_button.click()

        add_kid_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVTouristDynamic"))
        )
        for child_age in children_age:
            if child_age < 2:
                child_age = "до 2"
            add_kid_button.click()
            age_button = wait.until(
                EC.element_to_be_clickable(
                    (
                        By.XPATH,
                        f"//div[@class='TVSelectChildAgeValue' and text()='{child_age}']/..",
                    )
                )
            )
            age_button.click()
            time.sleep(0.5)
        submit_button = wait.until(
            EC.presence_of_element_located(
                (By.CLASS_NAME, "TVTouristsSelectTooltipSubmit")
            )
        )
        submit_button.click()

        if int(stars) > 0:
            stars_container = wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "div.TVStarsSelect"))
            )
            star_items = stars_container.find_elements(
                By.CSS_SELECTOR, "div.TVStarsSelectItem"
            )
            star_items[int(stars) - 1].click()

        if meal != 0:
            meal_button = wait.until(
                EC.presence_of_element_located((By.CLASS_NAME, "TVMealFilter"))
            )
            meal_button.click()
            radio_blocks = self.driver.find_elements(By.CSS_SELECTOR, ".TVInputRadio")
            for radio in radio_blocks:
                if radio.text.split(" ")[0] == meal:
                    radio.click()
                    break

        rating = "4"
        rating_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVHotelRatingFilter"))
        )
        rating_button.click()
        radio_blocks = self.driver.find_elements(By.CSS_SELECTOR, ".TVInputRadio")
        for radio in radio_blocks:
            if radio.text.split(",")[0] == rating:
                radio.click()
                break

        if services:
            service_categories = ["Пляж и расположение", "В отеле", "В номере", "Детям"]
            services_button = wait.until(
                EC.presence_of_element_located((By.CLASS_NAME, "TVAdvancedFilters"))
            )
            services_button.click()
            for service_category in service_categories:
                section_title = wait.until(
                    EC.presence_of_element_located(
                        (
                            By.XPATH,
                            f"//t-span[contains(@class,'TVAdvancedFiltersListSectionTitle') and normalize-space()='{service_category}']",
                        )
                    )
                )
                section_title.click()
                time.sleep(0.3)

            for service in services:
                service_button = wait.until(
                    EC.element_to_be_clickable(
                        (
                            By.XPATH,
                            f"//div[contains(@class,'TVCheckBox') and normalize-space()='{service}']",
                        )
                    )
                )
                service_button.click()
                time.sleep(0.3)

            select_button = wait.until(
                EC.element_to_be_clickable(
                    (
                        By.XPATH,
                        "//div[contains(@class,'TVAdvancedFiltersSelectModalSelectButton')]"
                        "//div[contains(@class,'TVButtonControl') and normalize-space()='Выбрать']",
                    )
                )
            )
            select_button.click()

        if regions != 0:
            try:
                region_checkbox = wait.until(
                    EC.element_to_be_clickable(
                        (
                            By.XPATH,
                            f"//div[contains(@class,'TVCheckBox') and contains(@class,'TVGapSize-M') and normalize-space()='{regions}']",
                        )
                    )
                )
                region_checkbox.click()
            except TimeoutException:
                checkboxes = self.driver.find_elements(
                    By.CSS_SELECTOR, "div.TVCheckBox.TVGapSize-M"
                )
                names = [cb.text.strip() for cb in checkboxes]
                matches = get_close_matches(regions, names, n=1, cutoff=0.8)
                if matches:
                    matched_checkbox = checkboxes[names.index(matches[0])]
                    matched_checkbox.click()
                else:
                    raise NoSuchElementException(
                        f"Region {regions} not found even after get_close_matches (cutoff=0.8)."
                    )

        hotel_list_container = wait.until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "div.TVHotelList"))
        )
        previous_height = 0
        while True:
            self.driver.execute_script(
                "arguments[0].scrollTop = arguments[0].scrollHeight",
                hotel_list_container,
            )
            time.sleep(0.5)

            hotels_object_list = hotel_list_container.find_elements(
                By.CSS_SELECTOR, "div.TVCheckBox"
            )
            current_height = len(hotels_object_list)

            if current_height == previous_height:
                break
            previous_height = current_height

        for hotel_object in hotels_object_list:
            hotel_name = hotel_object.text.strip()
            if any(hotel_name.startswith(hotel) for hotel in hotels):
                hotel_object.click()

        budget_button = wait.until(
            EC.presence_of_element_located((By.CLASS_NAME, "TVBudgetFilter"))
        )
        budget_button.click()

        min_budget_input = wait.until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "input.TVTourBudgetMinPriceInput")
            )
        )
        min_budget_input.clear()
        min_budget_input.send_keys(str(min_budget))

        max_budget_input = wait.until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "input.TVTourBudgetMaxPriceInput")
            )
        )
        max_budget_input.clear()
        max_budget_input.send_keys(str(max_budget))
        submit_button = wait.until(
            EC.presence_of_element_located(
                (By.CLASS_NAME, "TVBudgetSelectTooltipSubmit")
            )
        )
        submit_button.click()

        find_button = wait.until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    '//div[contains(@class, "TVSearchButton") and text()="Найти туры"]',
                )
            )
        )
        find_button.click()

        WebDriverWait(self.driver, 60).until(
            EC.invisibility_of_element_located((By.CLASS_NAME, "TVProgressBar"))
        )

        num_tours = min(
            len(self.driver.find_elements(By.CLASS_NAME, "TVResultListViewItem")),
            len(hotels),
        )
        if num_tours == 0:
            raise NoSuchElementException("No tour results found on page.")

        tours_added = 0
        for i in range(num_tours):
            try:
                tour = self.driver.find_elements(By.CLASS_NAME, "TVResultListViewItem")[
                    i
                ]
                expand_button = tour.find_element(
                    By.CLASS_NAME, "TVResultItemPriceValueArrow"
                )
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center'});", expand_button
                )
                self._safe_click(expand_button)
                time.sleep(random.uniform(1.2, 1.7))

                tour = self.driver.find_elements(By.CLASS_NAME, "TVResultListViewItem")[
                    i
                ]
                cart_button = tour.find_element(
                    By.CSS_SELECTOR,
                    ".TVTourResultItemCart[title='Добавить тур в подборку'] .tv-button",
                )
                self._safe_click(cart_button)
                tours_added += 1
                time.sleep(random.uniform(1.2, 1.7))
            except (NoSuchElementException, StaleElementReferenceException):
                continue

        if tours_added == 0:
            raise NoSuchElementException(
                "Failed to add any tours to the selection cart."
            )

        self.driver.execute_script(
            "document.querySelectorAll('.TVOverLay').forEach(function(el) { el.style.display = 'none'; });"
        )
        selection_button = wait.until(
            EC.element_to_be_clickable(
                (By.CLASS_NAME, "floating-cart-preview-component")
            )
        )
        self._safe_click(selection_button)

        cart_id = (
            WebDriverWait(self.driver, 30)
            .until(
                EC.visibility_of_element_located(
                    (By.CLASS_NAME, "TVCartCustomerInfoId")
                )
            )
            .text
        )
        selection_link = "https://dscv.ru/" + "#tvcartid=" + cart_id

        self.driver.execute_script("""
                    const modal = document.querySelector('.TVModalContainer');
                    if (modal) {
                        const closeBtn = modal.querySelector('.TVClosePopUp');
                        if (closeBtn) {
                            closeBtn.click();
                        } else {
                            console.warn('Close button not found inside modal');
                        }
                    } else {
                        console.warn('Cart modal not found');
                    }
                """)

        try:
            self._reset_selection_cart()
        finally:
            self.driver.quit()

        return selection_link

    @staticmethod
    def get_visible_months(wait: WebDriverWait) -> list[str]:
        month_elements = wait.until(
            EC.presence_of_all_elements_located(
                (By.CSS_SELECTOR, "div.TVCalendarTitleControlMonth")
            )
        )
        return [m.text.strip().capitalize() for m in month_elements]

    @staticmethod
    def add_days(date: str, number_of_days: int) -> str:
        new_date = (
            datetime.strptime(date, "%d.%m.%Y").date() + timedelta(days=number_of_days)
        ).strftime("%d.%m.%Y")
        return new_date

    @staticmethod
    def subtract_days(date: str, number_of_days: int) -> str:
        new_date = datetime.strptime(date, "%d.%m.%Y").date() - timedelta(
            days=number_of_days
        )

        if new_date < datetime.today().date():
            new_date = datetime.today().date()

        return new_date.strftime("%d.%m.%Y")


if __name__ == "__main__":

    async def main():
        from api.core.dependencies import session_manager
        from utils.config_reader import ConfigReader

        await session_manager.init_session()

        config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
        tourvisor_manager = TourvisorManager(
            search_url=config["TOURVISOR_SEARCH_URL"],
            result_url=config["TOURVISOR_RESULT_URL"],
            login=config["TOURVISOR_LOGIN"],
            password=config["TOURVISOR_PASSWORD"],
            web_search_url=config["TOURVISOR_WEB_SEARCH_URL"],
            web_login=config["TOURVISOR_WEB_LOGIN"],
            web_password=config["TOURVISOR_WEB_PASSWORD"],
            cart_url=config["TOURVISOR_CART_URL"],
            manager_id=int(config["TOURVISOR_MANAGER_ID"]),
            selection_referrer=config["TOURVISOR_SELECTION_REFERRER"],
            dict_rel_path=config["TOURVISOR_DICT_REL_PATH"],
        )
        #
        #         # params_processed = {"api_params": {'departure': '1', 'country': '16', 'regions': 0, 'subregions': 0, 'date_from': '29.12.2025', 'date_to': '03.01.2026', 'nights_from': '5', 'nights_to': '9', 'adults': '2', 'child': '0', 'child_age_1': '0', 'child_age_2': '0', 'child_age_3': '0', 'stars': '0', 'meal': 0, 'min_budget': 0, 'max_budget': 0, 'cheapest': 1}}
        #         # selection, hotel_list = tourvisor_manager.search_tours(params_processed["api_params"])
        #         # if selection is None:
        #         #     new_date_from = tourvisor_manager.subtract_days(params_processed["api_params"]["date_from"], 4)
        #         #     new_date_to = tourvisor_manager.add_days(params_processed["api_params"]["date_to"], 4)
        #         #     params_processed["api_params"]["date_from"] = new_date_from
        #         #     params_processed["api_params"]["date_to"] = new_date_to
        #         #     selection, hotel_list = tourvisor_manager.search_tours(params_processed["api_params"])
        #         #
        #         #     if selection is None:
        #         #         print(f"Couldn't find selection for {params_processed}. Returning 204.")
        #
        # results = await tourvisor_manager.search_tours(session=session_manager.session, params={'departure': '9', 'country': '2', 'regions': 0, 'subregions': 0, 'date_from': '10.04.2026', 'date_to': '15.04.2026', 'nights_from': '10', 'nights_to': '15', 'adults': '2', 'child': '0', 'child_age_1': '0', 'child_age_2': '0', 'child_age_3': '0', 'stars': '0', 'meal': 0, 'min_budget': 0, 'max_budget': 0, 'cheapest': 1})
        # results = tourvisor_manager.search_tours({'departure': '1', 'country': '2', 'regions': 0, 'subregions': 0, 'date_from': '07.02.2026', 'date_to': '15.02.2026', 'nights_from': '10', 'nights_to': '14', 'adults': '1', 'child': '0', 'child_age_1': '0', 'child_age_2': '0', 'child_age_3': '0', 'stars': '0', 'meal': 0, 'min_budget': 0, 'max_budget': 0, 'services': '15', 'cheapest': 1})
        link = tourvisor_manager.get_selection_link(
            {
                "departure": "Москва",
                "country": "Вьетнам",
                "regions": 0,
                "subregions": 0,
                "date_from": "01.10.2026",
                "date_to": "31.10.2026",
                "nights_from": "5",
                "nights_to": "9",
                "adults": "2",
                "child": "0",
                "child_age_1": "0",
                "child_age_2": "0",
                "child_age_3": "0",
                "stars": "0",
                "meal": 0,
                "min_budget": 0,
                "max_budget": 0,
                "cheapest": 1,
            },
            [
                "HOANG HAI (GOLDEN SEA) HOTEL",
                "NANG VANG (EX. THANH BINH 2)",
                "BOSS HOTEL",
                "SMILE",
            ],
        )
        print(link)

    asyncio.run(main())
