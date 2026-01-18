import json
import uvicorn
import asyncio
from datetime import datetime
from requests.exceptions import ReadTimeout, Timeout, RequestException
from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import PlainTextResponse, JSONResponse
from aiogram.types import Update
from selenium.common.exceptions import NoSuchElementException, TimeoutException, WebDriverException

from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from telegram.telegram_manager import TelegramManager, Message
from chatgpt.chatgpt_manager import ChatGPTManager
from tourvisor.tourvisor_manager import TourvisorManager

config = ConfigReader(config_rel_path="resources/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log")

tg_manager = TelegramManager(
    token=config.get("TOKEN_TELEGRAM"),
    webhook_url=config.get("WEBHOOK_URL_TG"),
    webhook_secret=config.get("WEBHOOK_SECRET")
)
chatgpt_manager = ChatGPTManager(
    url = config.get("CHATGPT_URL"),
    org_key=config.get("ORG_KEY_CHATGPT"),
    api_key=config.get("API_KEY_CHATGPT"),
    instructions_main=config.get("INSTRUCTIONS").replace("DATE_PLACEHOLDER", f"{datetime.now().date()}"),
    instructions_services=config.get("INSTRUCTIONS_SERVICES"),
)
tourvisor_manager = TourvisorManager(
    search_url=config.get("TOURVISOR_SEARCH_URL"),
    result_url=config.get("TOURVISOR_RESULT_URL"),
    login=config.get("TOURVISOR_LOGIN"),
    password=config.get("TOURVISOR_PASSWORD"),
    web_search_url = config.get("TOURVISOR_WEB_SEARCH_URL"),
    web_login = config.get("TOURVISOR_WEB_LOGIN"),
    web_password = config.get("TOURVISOR_WEB_PASSWORD"),
    dict_rel_path=config.get("TOURVISOR_DICT_REL_PATH")
)
app = FastAPI()
session_manager = SessionManager()

@app.on_event("startup")
async def on_startup():
    """
    Registers the webhook with Telegram on startup.
    """
    webhook_info = await tg_manager.bot.get_webhook_info()
    if webhook_info.url != tg_manager.webhook_url:
        await tg_manager.bot.set_webhook(tg_manager.webhook_url, secret_token=tg_manager.webhook_secret)
        logger.info(f"Webhook set to {tg_manager.webhook_url}")
    await session_manager.init_session()

# webhook for precessing messages sent to Telegram Bot directly
@app.post("/webhook")
async def webhook(request: Request):
    """
    Handles incoming Telegram updates via webhook.
    """
    update = Update(**await request.json())
    tg_manager.update_id = update.update_id

    # Respond to Telegram immediately so it doesn't resend the update.
    response = PlainTextResponse("ok", status_code=200)

    # Process the update asynchronously in the background
    asyncio.create_task(tg_manager.dp.process_update(update))

    return response

# external webhook to build selection based on received message history
@app.post("/build_selection")
async def build_selection(request: Request):
    try:
        request = await request.json()
        logger.info(f"Received API request: {request}")
        text = request.get("text")

        messages_main = chatgpt_manager.build_messages([{"role": "user", "text": text}], "main")
        cgpt_response_data_main = await chatgpt_manager.send_request(session=session_manager.session,
                                                                     messages=messages_main)
        messages_services = chatgpt_manager.build_messages([{"role": "user", "text": text}], "services")
        cgpt_response_data_services = await chatgpt_manager.send_request(session=session_manager.session,
                                                                     messages=messages_services)

        if (
                cgpt_response_data_main in ("no response", "timeout", "error")
                or "error" in cgpt_response_data_main.keys()
                or cgpt_response_data_services in ("no response", "timeout", "error")
                or "error" in cgpt_response_data_services.keys()
        ):
            logger.error(
                f"Got no response / timeout / other error from GPT: {cgpt_response_data_main, cgpt_response_data_services}")
            return PlainTextResponse("GPT internal error", status_code=500)
        else:
            text_main = chatgpt_manager.preprocess_for_sending(cgpt_response_data_main)
            text_services = chatgpt_manager.preprocess_for_sending(cgpt_response_data_services)
            try:
                params = json.loads(text_main)
                services = json.loads(text_services)
            except ValueError:
                logger.error(f"Didn't receive correct JSON from ChatGPT. Received: {text_main} and {text_services}. Trying to fix.")
                try:
                    params = json.loads(text_main.replace("NULL", "\"NULL\""))
                    services = json.loads(text_services[text_services.find("{"):text_services.find("}")+1])
                except ValueError:
                    logger.error("Couldn't parse params or services JSON from ChatGPT, sending 500.")
                    return PlainTextResponse("GPT internal error", status_code=500)


            params_processed = tourvisor_manager.get_request_params(params, services)
            if params_processed["api_params"]["adults"] == "2+" or params_processed["web_params"]["adults"] == "2+":
                params_processed["api_params"]["adults"] = 2
                params_processed["web_params"]["adults"] = 2

            logger.info(f"Params found: {params_processed}")
            if (
                    "NULL" in params_processed["api_params"].values()
                    or None in params_processed["api_params"].values()
            ):
                null_params = set()
                params_in_russian = tourvisor_manager.params_in_russian_dict
                for param_name, param_value in params_processed["api_params"].items():
                    if param_value == "NULL" or param_value is None:
                        # might need to add check for None only as only it is the case when no departure in dict
                        if param_name == "departure":
                            logger.warning(f"No tours for given departure. Returning 200 with empty content and reason.")
                            return JSONResponse(
                                status_code=200,
                                content={
                                    "selection": None,
                                    "reason": "NO_TOURS_FROM_DEPARTURE"
                                }
                            )
                        param_in_russian = params_in_russian.get(param_name)
                        null_params.add(param_in_russian)
                null_params_string = ", ".join(null_params)

                logger.error(f"Didn't receive params: {null_params_string}.")
                return PlainTextResponse("Unprocessable Entity", status_code=422)

            try:
                selection, hotel_list = tourvisor_manager.search_tours(params_processed["api_params"])
                extended_dates = 0
                if selection is None:
                    new_date_from = tourvisor_manager.subtract_days(params_processed["api_params"]["date_from"], 4)
                    new_date_to = tourvisor_manager.add_days(params_processed["api_params"]["date_to"], 4)
                    params_processed["api_params"]["date_from"] = new_date_from
                    params_processed["api_params"]["date_to"] = new_date_to
                    params_processed["web_params"]["date_from"] = new_date_from
                    params_processed["web_params"]["date_to"] = new_date_to
                    extended_dates = 1
                    selection, hotel_list = tourvisor_manager.search_tours(params_processed["api_params"])

                    if selection is None:
                        logger.warning(f"Couldn't find selection for {params_processed['web_params']}. Returning 200 with empty body and reason.")
                        return JSONResponse(
                            status_code=200,
                            content={
                                "selection": None,
                                "reason": "NO_TOURS_FOUND"
                            }
                        )
                logger.info(f"Selection: {selection}")

                logger.info("Trying to create link")
                try:
                    selection_link = tourvisor_manager.get_selection_link(params_processed["web_params"], hotel_list)
                    if extended_dates:
                        selection_start = f"На конкретную дату, к сожалению, нет рейсов, поэтому я подобрала для Вас туры в промежутке 4-х дней от выбранной даты: {selection_link}\n"
                    else:
                        selection_start = f"Вот подборка туров по вашему запросу: {selection_link}\n"

                    selection = selection_start + selection
                    logger.info(f"Created link successfully: {selection_link}")
                except (NoSuchElementException, TimeoutException, WebDriverException) as e:
                    logger.error(f"Failed to create selection link due to this Selenium error: {e}", exc_info=True)
                    selection = "К сожалению, не удалось сформировать ссылку на подборку. Отправляю вам текстовое описание туров:\n" + selection
                except (ReadTimeout, Timeout, RequestException) as e:
                    logger.error(f"Failed to create selection link due to this Requests error: {e}", exc_info=True)
                    selection = "К сожалению, не удалось сформировать ссылку на подборку. Отправляю вам текстовое описание туров:\n" + selection
                except Exception as e:
                    logger.error(f"Failed to create selection link due to this unknown exception: {e}", exc_info=True)
                    selection = "К сожалению, не удалось сформировать ссылку на подборку. Отправляю вам текстовое описание туров:\n" + selection

                return JSONResponse(
                    status_code=200,
                    content={
                        "selection": selection
                    }
                )
            # we do catch KeyException here as we get it when we try to process an error message as an API response
            # though here we actually don't really know what happened
            except KeyError as e:
                logger.error(f"Got an unexpected response from Tourvisor, finished with KeyError: {e}. Returning 500.", exc_info=True)
                return PlainTextResponse("Tourvisor internal error", status_code=500)
    except Exception as e:
        logger.error(f"Unexpected exception occured: {e}")
        return PlainTextResponse("Tourvisor internal error", status_code=500)

@app.post("/get_params")
async def get_params(request: Request):
    request = await request.json()
    logger.info(f"Received API request: {request}")
    text = request.get("text")

    try:
        messages_main = chatgpt_manager.build_messages([{"role": "user", "text": text}], "main")
        cgpt_response_data_main = await chatgpt_manager.send_request(session=session_manager.session,
                                                                     messages=messages_main)
        messages_services = chatgpt_manager.build_messages([{"role": "user", "text": text}], "services")
        cgpt_response_data_services = await chatgpt_manager.send_request(session=session_manager.session,
                                                                         messages=messages_services)

        if (
                cgpt_response_data_main in ("no response", "timeout", "error")
                or "error" in cgpt_response_data_main.keys()
                or cgpt_response_data_services in ("no response", "timeout", "error")
                or "error" in cgpt_response_data_services.keys()
        ):
            logger.error(f"Got no response / timeout / other error from GPT: {cgpt_response_data_main, cgpt_response_data_services}")
            return PlainTextResponse("GPT internal error", status_code=500)
        else:
            text_main = chatgpt_manager.preprocess_for_sending(cgpt_response_data_main)
            text_services = chatgpt_manager.preprocess_for_sending(cgpt_response_data_services)
            try:
                params = json.loads(text_main)
                services = json.loads(text_services)
            except ValueError:
                logger.error(
                    f"Didn't receive correct JSON from ChatGPT. Received: {text_main} and {text_services}. Trying to fix.")
                try:
                    params = json.loads(text_main.replace("NULL", "\"NULL\""))
                    services = json.loads(text_services[text_services.find("{"):text_services.find("}") + 1])
                except ValueError:
                    logger.error("Couldn't parse params or services JSON from ChatGPT, sending 500.")
                    return PlainTextResponse("GPT internal error", status_code=500)

            params_processed = tourvisor_manager.get_request_params(params, services).get("web_params")

            logger.info(f"Params found: {params_processed}")

            null_params = set()
            params_in_russian = tourvisor_manager.params_in_russian_dict
            for param_name, param_value in params_processed.items():
                if param_value == "NULL" or param_value is None:
                    params_processed[param_name] = None

                    param_in_russian = params_in_russian.get(param_name)
                    null_params.add(param_in_russian)

            if null_params:
                null_params_string = ", ".join(null_params)

                logger.warning(f"Didn't receive params: {null_params_string}.")

        allowed_keys = {
            "departure",
            "country",
            "regions",
            "subregions",
            "date_from",
            "date_to",
            "nights_from",
            "nights_to",
            "adults",
            "child",
            "child_age_1",
            "child_age_2",
            "child_age_3",
            "services"
        }

        filtered_parms = {key: value for key, value in params_processed.items() if key in allowed_keys}

        return JSONResponse(
            status_code=200,
            content=filtered_parms
        )
    # added for finding error cause
    except Exception as e:
        logger.error(f"Exception occurred: {e}")
        return PlainTextResponse("Selection service internal error", status_code=500)

@app.post("/get_services")
async def get_services(request: Request):
    request = await request.json()
    logger.info(f"Received API request: {request}")
    text = request.get("text")

    try:
        messages = chatgpt_manager.build_messages([{"role": "user", "text": text}], request_type="services")
        cgpt_response_data = await chatgpt_manager.send_request(session=session_manager.session, messages=messages)

        if cgpt_response_data in ("no response", "timeout", "error") or "error" in cgpt_response_data.keys():
            logger.error(f"Got no response / timeout / other error from GPT: {cgpt_response_data}")
            return PlainTextResponse("GPT internal error", status_code=500)
        else:
            text = chatgpt_manager.preprocess_for_sending(cgpt_response_data)
            try:
                params = json.loads(text)
            except ValueError:
                logger.error(f"Didn't receive correct JSON from ChatGPT. Received: {text}")
                return PlainTextResponse("GPT internal error", status_code=500)

            logger.info(f"Services found: {params}")

        return JSONResponse(
            status_code=200,
            content=params
        )
    # added for finding error cause
    except Exception as e:
        logger.error(f"Exception occured: {e}")
        return PlainTextResponse("Selection service internal error", status_code=500)

@tg_manager.dp.message_handler(commands=["start", "help"])
async def send_instruction(message_data: Message):
    logger.info(f"Received start or help command with this message data: {message_data}")
    update_id, chat_id, text = tg_manager.process_message_data(message_data)
    await tg_manager.bot.send_message(chat_id=chat_id,
                                text=config.get("REPLY_START_MESSAGE"))

@tg_manager.dp.message_handler(content_types=tg_manager.text_message)
async def send_selection(message_data: Message):
    logger.info("Received text message data: {message_data}".format(message_data=message_data))

    update_id, chat_id, text = tg_manager.process_message_data(message_data)
    tg_manager.update_id = None     # why do we need it?

    messages = chatgpt_manager.build_messages([{"role": "user", "text": text}], request_type="main")
    cgpt_response_data = await chatgpt_manager.send_request(session=session_manager.session, messages=messages)

    if cgpt_response_data in ("no response", "timeout", "error") or "error" in cgpt_response_data.keys():
        await tg_manager.bot.send_message(chat_id=chat_id,
                                          text=config.get("REPLY_UNKNOWN_ERROR"))
    else:
        text = chatgpt_manager.preprocess_for_sending(cgpt_response_data)
        try:
            params = json.loads(text)
        except ValueError:
            logger.error(f"Didn't receive correct JSON from ChatGPT. Received: {text}")
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=config.get("REPLY_UNKNOWN_ERROR"))
            return

        params_processed = tourvisor_manager.get_request_params(params)
        if params_processed["api_params"]["adults"] or params_processed["web_params"]["adults"] == "2+":
            params_processed["api_params"]["adults"] = 2
            params_processed["web_params"]["adults"] = 2

        logger.info(f"Params found: {params}")
        if (
                "NULL" in params_processed["api_params"].values()
                or None in params_processed["api_params"].values()
        ):
            null_params = set()
            params_in_russian = tourvisor_manager.params_in_russian_dict
            for param_name, param_value in params_processed["api_params"].items():
                if param_value == "NULL" or param_value is None:
                    param_in_russian = params_in_russian.get(param_name)
                    null_params.add(param_in_russian)
            null_params_string = ", ".join(null_params)

            logger.error(f"Didn't receive params: {null_params_string}.")
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=config.get("REPLY_NOT_ENOUGH_PARAMS").format(params=null_params_string))
            return

        try:
            selection, hotel_list = tourvisor_manager.search_tours(params_processed["api_params"])
            extended_dates = 0
            if selection is None:
                new_date_from = tourvisor_manager.subtract_days(params_processed["api_params"]["date_from"], 4)
                new_date_to = tourvisor_manager.add_days(params_processed["api_params"]["date_to"], 4)
                params_processed["api_params"]["date_from"] = new_date_from
                params_processed["api_params"]["date_to"] = new_date_to
                params_processed["web_params"]["date_from"] = new_date_from
                params_processed["web_params"]["date_to"] = new_date_to
                extended_dates = 1
                selection, hotel_list = tourvisor_manager.search_tours(params_processed["api_params"])

                if selection is None:
                    await tg_manager.bot.send_message(chat_id=chat_id,
                                                      text=config.get("REPLY_NO_HOTELS_FOUND"))
                    return
            logger.info(f"Selection: {selection}")

            logger.info("Trying to create link")
            try:
                selection_link = tourvisor_manager.get_selection_link(params_processed["web_params"], hotel_list)
                if extended_dates:
                    selection_start = f"На конкретную дату, к сожалению, нет рейсов, поэтому я подобрала для Вас туры в промежутке 4-х дней от выбранной даты: {selection_link}\n"
                else:
                    selection_start = f"Вот подборка туров по вашему запросу: {selection_link}\n"
                selection = selection_start + selection
                logger.info(f"Created link successfully: {selection_link}")
            except (NoSuchElementException, TimeoutException, WebDriverException) as e:
                logger.error(f"Failed to create selection link due to this error: {e}", exc_info=True)
                selection += "К сожалению, не удалось сформировать ссылку на подборку. Попробуйте отправить запрос снова." + "\n" + selection

            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=selection)
        # we do catch KeyException here as we get it when we try to process an error message as an API response
        # though here we actually don't really know what happened
        except KeyError:
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=config.get("REPLY_SEARCH_ERROR"))

@tg_manager.dp.message_handler(content_types=tg_manager.any_but_text)
async def any_but_text_message_handler(message_data: Message):
    logger.info("Received an unsupported message type: %s", message_data)
    await tg_manager.bot.send_message(chat_id=message_data.chat.id, text=config.get("REPLY_WRONG_TYPE"))

@app.on_event("shutdown")
async def on_shutdown():
    """
    Cleans up resources before stopping the bot.
    """
    await tg_manager.bot.delete_webhook()
    await (await tg_manager.bot.get_session()).close()
    await session_manager.close_session()
    logger.info("Bot is shutting down...")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
