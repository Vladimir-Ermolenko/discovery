import asyncio
from concurrent.futures import ProcessPoolExecutor
from typing import Any

from requests.exceptions import ReadTimeout, RequestException, Timeout
from tourvisor.quiquo import publish
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
)

from api.core.dependencies import (
    InternalServerError,
    UnprocessableEntityError,
    chatgpt_manager,
    logger,
    session_manager,
    tourvisor_manager,
)


async def process_webhook_selection(
    payload: dict[str, Any], pool: ProcessPoolExecutor
) -> dict[str, Any]:
    update = payload
    text = update.get("text")
    if not isinstance(text, str):
        raise InternalServerError("Missing or invalid 'text' field")

    try:
        params_not_found: dict[str, Any] = {}

        messages_main = chatgpt_manager.build_messages(
            [{"role": "user", "text": text}], "main"
        )
        messages_services = chatgpt_manager.build_messages(
            [{"role": "user", "text": text}], "services"
        )
        try:
            params, services = await asyncio.gather(
                chatgpt_manager.send_request(messages_main),
                chatgpt_manager.send_request(messages_services),
            )
        except Exception as e:
            logger.error(f"GPT request failed: {e}")
            raise InternalServerError("GPT internal error")

        logger.info(
            f"Received responses from GPT:\n1.Params: {params}\n2.Services: {services}"
        )

        params_processed = tourvisor_manager.get_request_params(params, services)

        logger.info(f"Params found: {params_processed}")
        if (
            "NULL" in params_processed["api_params"].values()
            or None in params_processed["api_params"].values()
        ):
            null_params: dict[str, str] = {}
            params_in_russian = tourvisor_manager.params_in_russian_dict
            for param_name, param_value in params_processed["api_params"].items():
                if param_value == "NULL" or param_value is None:
                    if param_name == "departure":
                        logger.warning(
                            "No tours for given departure. Returning 200 with empty content and reason."
                        )
                        return {
                            "selection": None,
                            "reason": "NO_TOURS_FROM_DEPARTURE",
                            "params_processed": params_processed,
                        }

                    param_in_russian = params_in_russian.get(param_name) or param_name
                    null_params[param_name] = param_in_russian

            null_params_string = ", ".join(null_params.values())
            if (
                "country" in null_params
                or "date_from" in null_params
                or "date_to" in null_params
                or "nights_from" in null_params
                or "nights_to" in null_params
                or "adults" in null_params
            ):
                logger.error(f"Didn't receive necessary params: {null_params_string}.")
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

        assert session_manager.session is not None
        try:
            selection, hotel_list, tour_ids = await tourvisor_manager.search_tours(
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
                selection, hotel_list, tour_ids = await tourvisor_manager.search_tours(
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

            delivery = await publish(
                tourvisor_manager, tour_ids, hotel_list, selection, params_processed["api_params"],
                selection_notice(params_not_found, extended_dates), session=session_manager.session,
            )
            if delivery is not None:
                return {
                    "selection": delivery.text,
                    "selection_link": delivery.url,
                    "params_processed": params_processed,
                    "hotels": delivery.hotels,
                }

            selection_link = None
            try:
                selection_link = await tourvisor_manager.get_selection_link_api(
                    session_manager.session, tour_ids or []
                )
                logger.info("Created selection link through Tourvisor cart API")
            except Exception as e:
                logger.warning(
                    f"Tourvisor cart API failed, using Selenium fallback: {e}"
                )

            selection_dict = {
                "selection": selection,
                "params_processed": params_processed,
                "hotel_list": hotel_list,
                "extended_dates": extended_dates,
                "params_not_found": params_not_found,
                "selection_link": selection_link,
            }

            if selection_link:
                finalised_selection = process_webhook_selection_link(selection_dict)
            else:
                loop = asyncio.get_running_loop()
                finalised_selection = await asyncio.wait_for(
                    loop.run_in_executor(
                        pool,
                        process_webhook_selection_link,
                        selection_dict,
                    ),
                    timeout=180,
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


def selection_notice(params_not_found: dict[str, Any], extended_dates: int) -> str:
    selection_start = ""
    if params_not_found.get("regions") or params_not_found.get("subregions"):
        selection_start += "Конкретно в запрашиваемый регион, к сожалению, нет рейсов, поэтому я предварительно подобрала для Вас туры в рамках всего направления.\n"

    if extended_dates:
        selection_start += "На конкретную дату, к сожалению, нет рейсов, поэтому я подобрала для Вас туры в промежутке 4-х дней от выбранной даты.\n"
    return selection_start


def process_webhook_selection_link(selection_data: dict[str, Any]) -> dict[str, Any]:
    selection: str = selection_data["selection"]
    params_processed = selection_data["params_processed"]
    hotel_list = selection_data["hotel_list"]
    extended_dates = selection_data["extended_dates"]
    params_not_found = selection_data["params_not_found"]
    selection_link = selection_data.get("selection_link")

    logger.info("Trying to create link")
    selection_start = selection_notice(params_not_found, extended_dates)
    try:
        if not selection_link:
            selection_link = tourvisor_manager.get_selection_link(
                params_processed["web_params"], hotel_list
            )
        logger.info(f"Created link successfully: {selection_link}")
        selection = (
            selection_start
            + f"Вот подборка туров по вашему запросу с описанием отелей: {selection_link}\nСсылка не откроется с VPN, будьте внимательны.\nНиже для удобства дублирую текстом:\n"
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
        # names of the hotels in the selection, in the same order as the text
        # and capped at the same four — the caller announces them before asking
        # the lead for a phone number
        "hotels": hotel_list or [],
    }
