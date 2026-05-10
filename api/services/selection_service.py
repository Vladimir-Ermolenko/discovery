import asyncio
import json
from requests.exceptions import ReadTimeout, Timeout, RequestException
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
)

from api.core.dependencies import (
    logger,
    chatgpt_manager,
    tourvisor_manager,
    session_manager,
    InternalServerError,
    UnprocessableEntityError,
)


async def process_webhook_selection(payload: dict, pool):
    update = payload
    text = update.get("text")

    try:
        params_not_found = {}

        messages_main = chatgpt_manager.build_messages(
            [{"role": "user", "text": text}], "main"
        )
        cgpt_response_data_main = await chatgpt_manager.send_request(
            session=session_manager.session, messages=messages_main
        )
        messages_services = chatgpt_manager.build_messages(
            [{"role": "user", "text": text}], "services"
        )
        cgpt_response_data_services = await chatgpt_manager.send_request(
            session=session_manager.session, messages=messages_services
        )

        if (
            cgpt_response_data_main in ("no response", "timeout", "error")
            or "error" in cgpt_response_data_main.keys()
            or cgpt_response_data_services in ("no response", "timeout", "error")
            or "error" in cgpt_response_data_services.keys()
        ):
            logger.error(
                f"Got no response / timeout / other error from GPT: {cgpt_response_data_main, cgpt_response_data_services}."
            )
            raise InternalServerError("GPT internal error")
        else:
            text_main = chatgpt_manager.preprocess_for_sending(cgpt_response_data_main)
            text_services = chatgpt_manager.preprocess_for_sending(
                cgpt_response_data_services
            )
            try:
                params = json.loads(text_main)
                services = json.loads(text_services)
            except ValueError:
                logger.error(
                    f"Didn't receive correct JSON from ChatGPT. Received: {text_main} and {text_services}. Trying to fix."
                )
                try:
                    params = json.loads(text_main.replace("NULL", '"NULL"'))
                    services = json.loads(
                        text_services[
                            text_services.find("{") : text_services.find("}") + 1
                        ]
                    )
                except ValueError:
                    logger.error(
                        "Couldn't parse params or services JSON from ChatGPT, sending 500."
                    )
                    raise InternalServerError("GPT internal error")

            params_processed = tourvisor_manager.get_request_params(params, services)
            if (
                params_processed["api_params"]["adults"] == "2+"
                or params_processed["web_params"]["adults"] == "2+"
            ):
                params_processed["api_params"]["adults"] = 2
                params_processed["web_params"]["adults"] = 2

            logger.info(f"Params found: {params_processed}")
            if (
                "NULL" in params_processed["api_params"].values()
                or None in params_processed["api_params"].values()
            ):
                null_params = {}
                params_in_russian = tourvisor_manager.params_in_russian_dict
                for param_name, param_value in params_processed["api_params"].items():
                    if param_value == "NULL" or param_value is None:
                        if param_name == "departure":
                            logger.warning(
                                f"No tours for given departure. Returning 200 with empty content and reason."
                            )
                            return {
                                "selection": None,
                                "reason": "NO_TOURS_FROM_DEPARTURE",
                                "params_processed": params_processed,
                            }

                        param_in_russian = params_in_russian.get(param_name)
                        null_params[param_name] = param_in_russian

                null_params_string = ", ".join(list(null_params.values()))
                if (
                    "country" in null_params
                    or "date_from" in null_params
                    or "date_to" in null_params
                    or "nights_from" in null_params
                    or "nights_to" in null_params
                    or "adults" in null_params
                ):
                    logger.error(
                        f"Didn't receive necessary params: {null_params_string}."
                    )
                    raise UnprocessableEntityError(
                        "Didn't receive necessary params: " + null_params_string
                    )

                if "regions" in null_params:
                    params_not_found["regions"] = params.get("regions")
                    logger.warning(
                        f'Couldn\'t find region: "{params.get("regions")}" in dict.'
                    )

                if "subregions" in null_params:
                    params_not_found["subregions"] = params.get("subregions")
                    logger.warning(
                        f'Couldn\'t find region: "{params.get("subregions")}" in dict.'
                    )

            try:
                selection, hotel_list = await tourvisor_manager.search_tours(
                    session=session_manager.session,
                    params=params_processed["api_params"],
                )
                extended_dates = 0
                if selection is None:
                    new_date_from = tourvisor_manager.subtract_days(
                        params_processed["api_params"]["date_from"], 4
                    )
                    new_date_to = tourvisor_manager.add_days(
                        params_processed["api_params"]["date_to"], 4
                    )
                    params_processed["api_params"]["date_from"] = new_date_from
                    params_processed["api_params"]["date_to"] = new_date_to
                    params_processed["web_params"]["date_from"] = new_date_from
                    params_processed["web_params"]["date_to"] = new_date_to
                    extended_dates = 1
                    selection, hotel_list = await tourvisor_manager.search_tours(
                        session=session_manager.session,
                        params=params_processed["api_params"],
                    )

                    if selection is None:
                        logger.warning(
                            f"Couldn't find selection for {params_processed['web_params']}. Returning 200 with empty body and reason."
                        )
                        return {
                            "selection": None,
                            "reason": "NO_TOURS_FOUND",
                            "params_processed": params_processed,
                        }

                logger.info(f"Selection: {selection}")

                selection_dict = {
                    "selection": selection,
                    "params_processed": params_processed,
                    "hotel_list": hotel_list,
                    "extended_dates": extended_dates,
                    "params_not_found": params_not_found,
                }

                loop = asyncio.get_running_loop()
                finalised_selection = await loop.run_in_executor(
                    pool,
                    process_webhook_selection_link,
                    selection_dict,
                )

                return finalised_selection

            # we do catch KeyException here as we get it when we try to process an error message as an API response
            # though here we actually don't really know what happened
            except KeyError as e:
                logger.error(
                    f"Got an unexpected response from Tourvisor, finished with KeyError: {e}. Returning 500.",
                    exc_info=True,
                )
                raise InternalServerError("Tourvisor internal error")

    except InternalServerError as e:
        raise e

    except UnprocessableEntityError as e:
        raise e

    except Exception as e:
        logger.error(f"Unexpected exception occurred: {e}")
        raise InternalServerError("Selection service internal error")


def process_webhook_selection_link(selection_data: dict):
    selection = selection_data.get("selection")
    params_processed = selection_data.get("params_processed")
    hotel_list = selection_data.get("hotel_list")
    extended_dates = selection_data.get("extended_dates")
    params_not_found = selection_data.get("params_not_found")

    logger.info("Trying to create link")
    selection_start = ""
    try:
        if params_not_found.get("regions") and not params_not_found.get("subregions"):
            selection_start += f"Конкретно в регион {params_not_found.get('regions')}, к сожалению, нет рейсов, поэтому я предварительно подобрала для Вас туры в рамках всего направления.\n"
        elif params_not_found.get("subregions") and not params_not_found.get("regions"):
            selection_start += f"Конкретно в регион {params_not_found.get('subregions')}, к сожалению, нет рейсов, поэтому я предварительно подобрала для Вас туры в рамках всего направления.\n"
        elif params_not_found.get("subregions") and params_not_found.get("regions"):
            selection_start += f"Конкретно в регион {params_not_found.get('regions')}, {params_not_found.get('subregions')}, к сожалению, нет рейсов, поэтому я предварительно подобрала для Вас туры в рамках всего направления.\n"

        if extended_dates:
            selection_start += f"На конкретную дату, к сожалению, нет рейсов, поэтому я подобрала для Вас туры в промежутке 4-х дней от выбранной даты.\n"

        selection_link = tourvisor_manager.get_selection_link(
            params_processed["web_params"], hotel_list
        )
        logger.info(f"Created link successfully: {selection_link}")
        selection = (
            selection_start
            + f"Вот подборка туров по вашему запросу с описанием отелей: {selection_link}\nНиже для удобства дублирую текстом:\n"
            + selection
        )
    except (NoSuchElementException, TimeoutException, WebDriverException) as e:
        logger.error(
            f"Failed to create selection link due to this Selenium error: {e}",
            exc_info=True,
        )
        selection = (
            selection_start
            + "К сожалению, не удалось сформировать ссылку на подборку. Отправляю вам описание туров текстом:\n"
            + selection
        )
    except (ReadTimeout, Timeout, RequestException) as e:
        logger.error(
            f"Failed to create selection link due to this Requests error: {e}",
            exc_info=True,
        )
        selection = (
            selection_start
            + "К сожалению, не удалось сформировать ссылку на подборку. Отправляю вам описание туров текстом:\n"
            + selection
        )
    except Exception as e:
        logger.error(
            f"Failed to create selection link due to this unknown exception: {e}",
            exc_info=True,
        )
        selection = (
            selection_start
            + "К сожалению, не удалось сформировать ссылку на подборку. Отправляю вам описание туров текстом:\n"
            + selection
        )

    return {
        "selection": selection,
        "params_processed": params_processed,
    }
