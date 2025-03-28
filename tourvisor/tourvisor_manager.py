import requests
import json
import time
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict


class TourvisorManager:
    def __init__(self, search_url, result_url, login, password, dict_rel_path):
        self.dict_path = Path(__file__).parent.parent.joinpath(dict_rel_path)

        self.departure_dict = {}
        self.country_dict = {}
        self.region_dict = {}
        self.meal_dict = {}
        self.params_in_russian_dict = {}
        self.populate_dicts()

        self.search_url = search_url
        self.result_url = result_url
        self.login = login
        self.password = password

        self.actual_max_budget = 0
        self.cheapest = 0

    def get_request_params(self, params: dict[str: any]):
        departure = self.departure_dict.get(params.get("departure").lower())
        country = self.country_dict.get(params.get("country").lower())
        region_value = params.get("regions") # region value may be 0 if not found in the request
        if region_value != 0:
            regions = self.region_dict.get(region_value.lower())
        else:
            regions = region_value
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        nights_from = params.get("nights_from")
        nights_to = params.get("nights_to")
        adults = params.get("adults")
        child = params.get("child")
        child_age_1 = params.get("child_age_1")
        child_age_2 = params.get("child_age_2")
        child_age_3 = params.get("child_age_3")
        stars = params.get("stars")
        meal_value = params.get("meal")
        if meal_value != 0:
            meal = self.meal_dict.get(meal_value.lower())
        else:
            meal = meal_value
        min_budget = params.get("min_budget")
        self.actual_max_budget = int(params.get("max_budget"))
        max_budget = round(self.actual_max_budget * 1.15)
        self.cheapest = int(params.get("cheapest"))

        params_dict = {
            "departure": departure,
            "country": country,
            "regions": regions,
            "date_from": date_from,
            "date_to": date_to,
            "nights_from": nights_from,
            "nights_to": nights_to,
            "adults": adults,
            "child": child,
            "child_age_1": child_age_1,
            "child_age_2": child_age_2,
            "child_age_3": child_age_3,
            "stars": stars,
            "meal": meal,
            "min_budget": min_budget,
            "max_budget": max_budget
        }

        return departure, country, regions, date_from, date_to, nights_from, nights_to, adults, child, child_age_1, child_age_2, child_age_3, stars, meal, min_budget, max_budget, params_dict

    def search_tours(self, departure, country, regions, date_from, date_to, nights_from, nights_to, adults, child, child_age_1, child_age_2, child_age_3, stars, meal, min_budget, max_budget, extended_dates=0):
        today = datetime.today().date()
        if datetime.strptime(date_from, "%d.%m.%Y").date() < today:
            date_from = datetime.strftime(today, "%d.%m.%Y")
        if datetime.strptime(date_to, "%d.%m.%Y").date() < today:
            date_to = datetime.strftime(today, "%d.%m.%Y")

        params_request = {
            "authlogin": self.login,
            "authpass": self.password,
            "departure": departure,
            "country": country,
            "regions": regions,
            "datefrom": date_from,
            "dateto": date_to,
            "nightsfrom": nights_from,
            "nightsto": nights_to,
            "adults": adults,
            "rating": 4,
            "hideregular": 1,
            "format": "json"
        }
        if int(min_budget) > 0:
            params_request["pricefrom"] = min_budget
        if int(max_budget) > 0:
            params_request["priceto"] = max_budget
        if int(child) > 0:
            params_request["child"] = child
        if int(child_age_1) > 0:
            params_request["child_age_1"] = child_age_1
        if int(child_age_2) > 0:
            params_request["child_age_2"] = child_age_2
        if int(child_age_3) > 0:
            params_request["child_age_3"] = child_age_3
        if int(stars) > 0:
            params_request["stars"] = stars
        if int(meal) != 0:
            params_request["meal"] = meal

        # add handling of all kinds of request exceptions here and in other places
        tries = 5
        while tries > 0:
            try:
                request_response = requests.get(self.search_url, params_request, timeout=10).text
                request_id = json.loads(request_response)["result"]["requestid"]

                params_result = {
                    "authlogin": self.login,
                    "authpass": self.password,
                    "requestid": request_id,
                    "type": "status",
                    "format": "json"
                }

                progress = 0
                status = defaultdict(int)
                while progress < 100:
                    status = json.loads(requests.get(self.result_url, params_result, timeout=10).text)["data"]["status"]
                    progress = status["progress"]
                    time.sleep(1)

                hotels_found = status["hotelsfound"]
                if hotels_found == 0:
                    return None

                params_result["type"] = "result"
                params_result["onpage"] = hotels_found
                search_result = json.loads(requests.get(self.result_url, params_result, timeout=10).text)

                selection = self.create_selection(search_result, hotels_found, extended_dates)

                return selection

            except requests.exceptions.ConnectionError or requests.exceptions.Timeout:
                tries -= 1
                time.sleep(2)
        else:
            return None

    def populate_dicts(self):
        with open(self.dict_path, "r") as dict_file:
            whole_dict = json.load(dict_file)
            self.departure_dict = whole_dict["departures"]
            self.country_dict = whole_dict["countries"]
            self.region_dict = whole_dict["regions"]
            self.params_in_russian_dict = whole_dict["search_params_in_russian"]
            self.meal_dict = whole_dict["meals"]

    def create_selection(self, search_result, hotels_found, extended_dates):
        if extended_dates:
            selection_message = "На конкретную дату, к сожалению, нет рейсов, поэтому я подобрал для Вас туры в промежутке 4-х дней от выбранной даты:\n\n"
        else:
            selection_message = "Вот подборка туров по вашему запросу:\n\n"

        if self.cheapest:
            tours_list = search_result["data"]["result"]["hotel"]
        else:
            tours_list = search_result["data"]["result"]["hotel"][::-1]

        number = 0
        tours_above_budget = 0
        for hotel in tours_list:
            price = int(hotel["tours"]["tour"][0]["price"])
            if price >= self.actual_max_budget:
                tours_above_budget += 1
                if tours_above_budget > 2:
                    continue

            if number == 4:
                break
            number += 1
            selection_message += "{number}. Страна: {country_name}\nКурорт: {region_name}\nКоличество ночей: {nights}\nДата вылета: {fly_date}\nНазвание отеля: {hotel_name}\nКоличество звёзд отеля: {hotel_stars}\nОписание отеля: {hotel_description}\nПитание: {meal_russian}\nСтоимость: {price} рублей\n\n".format(
                number=number,
                country_name=hotel["countryname"],
                region_name=hotel["regionname"],
                nights=hotel["tours"]["tour"][0]["nights"],
                fly_date=hotel["tours"]["tour"][0]["flydate"],
                hotel_name=hotel["hotelname"],
                hotel_stars=hotel["hotelstars"],
                hotel_description=hotel["hoteldescription"],
                meal_russian=hotel["tours"]["tour"][0]["mealrussian"],
                price=hotel["tours"]["tour"][0]["price"]
            )

        if hotels_found == 1:
            selection_message += f"К сожалению, по вашему запросу удалось найти только этот {hotels_found} отель."
        elif hotels_found == 2 or hotels_found == 3:
            selection_message += f"К сожалению, по вашему запросу удалось найти только эти {hotels_found} отеля."

        return  selection_message

    @staticmethod
    def add_days(date: str, number_of_days: int):
        new_date = datetime.strftime(datetime.strptime(date, "%d.%m.%Y").date() + timedelta(days=number_of_days),
                                     "%d.%m.%Y")
        return  new_date

    @staticmethod
    def subtract_days(date: str, number_of_days: int):
        new_date = datetime.strftime(datetime.strptime(date, "%d.%m.%Y").date() - timedelta(days=number_of_days),
                                     "%d.%m.%Y")
        return new_date

if __name__ == "__main__":
    from utils.config_reader import ConfigReader
    config = ConfigReader(config_rel_path="resources/config.yaml").get_config()
    tourvisor_manager = TourvisorManager(
        search_url=config.get("TOURVISOR_SEARCH_URL"),
        result_url=config.get("TOURVISOR_RESULT_URL"),
        login=config.get("TOURVISOR_LOGIN"),
        password=config.get("TOURVISOR_PASSWORD"),
        dict_rel_path=config.get("TOURVISOR_DICT_REL_PATH")
    )
    results = tourvisor_manager.search_tours("Москва", "Вьетнам", "09.02.2025", "12.02.2025", "8", "8", "2", "2", "0")
    print(results)
