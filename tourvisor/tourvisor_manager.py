import requests
import json
import time
from pathlib import Path
from collections import defaultdict


class TourvisorManager:
    def __init__(self, search_url, result_url, login, password, dict_rel_path):
        self.dict_path = Path(__file__).parent.parent.joinpath(dict_rel_path)

        self.departure_dict = {}
        self.country_dict = {}
        self.region_dict = {}
        self.populate_dicts()

        self.search_url = search_url
        self.result_url = result_url
        self.login = login
        self.password = password

    def search_tours(self, departure, country, date_from, date_to, nights_from, nights_to, adults, child, budget):
        params_request = {
            "authlogin": self.login,
            "authpass": self.password,
            "departure": self.departure_dict.get(departure),
            "country": self.country_dict.get(country),
            "datefrom": date_from,
            "dateto": date_to,
            "nightsfrom": nights_from,
            "nightsto": nights_to,
            "adults": adults,
            "child": child,
            "rating": 4,
            "hideregular": 1,
            "format": "json"
        }
        if int(budget) > 0:
            params_request["price_to"] = budget

        # add handling of all kinds of request exceptions here and in other places
        request_response = requests.get(self.search_url, params_request).text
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
            status = json.loads(requests.get(self.result_url, params_result).text)["data"]["status"]
            progress = status["progress"]
            time.sleep(1)

        if status["hotelsfound"] == 0:
            return None

        params_result["type"] = "result"
        search_result = json.loads(requests.get(self.result_url, params_result).text)

        selection = self.create_selection(search_result)

        return selection

    def populate_dicts(self):
        with open(self.dict_path, "r") as dict_file:
            whole_dict = json.load(dict_file)
            self.departure_dict = whole_dict["departures"]
            self.country_dict = whole_dict["countries"]
            self.region_dict = whole_dict["regions"]

    @staticmethod
    def create_selection(search_result):
        selection_message = "Вот подборка туров по вашему запросу:\n\n"
        for number, hotel in enumerate(search_result["data"]["result"]["hotel"]):
            if number == 4:
                break

            selection_message += "{number}. Страна: {country_name}\nКурорт: {region_name}\nКоличество ночей: {nights}\nДата вылета: {fly_date}\nНазвание отеля: {hotel_name}\nКоличество звёзд отеля: {hotel_stars}\nОписание отеля: {hotel_description}\nПитание: {meal_russian}\nСтоимость: {price} рублей\n\n".format(
                number=number + 1,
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

        return  selection_message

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
