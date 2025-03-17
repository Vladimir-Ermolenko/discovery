import json
import uvicorn
from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import PlainTextResponse
from aiogram.types import Update

from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator

from telegram.telegram_manager import TelegramManager, Message
from chatgpt.chatgpt_manager import ChatGPTManager
from tourvisor.tourvisor_manager import TourvisorManager

config = ConfigReader(config_rel_path="resources/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log")

tg_manager = TelegramManager(token=config.get("TOKEN_TELEGRAM"))
chatgpt_manager = ChatGPTManager(
    org_key=config.get("ORG_KEY_CHATGPT"),
    api_key=config.get("API_KEY_CHATGPT"),
    personality=config.get("PERSONALITY"),
    instructions=config.get("INSTRUCTIONS")
)
tourvisor_manager = TourvisorManager(
    search_url=config.get("TOURVISOR_SEARCH_URL"),
    result_url=config.get("TOURVISOR_RESULT_URL"),
    login=config.get("TOURVISOR_LOGIN"),
    password=config.get("TOURVISOR_PASSWORD"),
    dict_rel_path=config.get("TOURVISOR_DICT_REL_PATH")
)
app = FastAPI()

@app.post("/webhook")
async def webhook(request: Request):
    update = Update(**await request.json())
    tg_manager.update_id = update.update_id
    await tg_manager.dp.process_update(update)

    # add verification
    response = PlainTextResponse("ok", status_code=200)

    return response


@tg_manager.dp.message_handler(commands=["start", "help"])
async def send_instruction(message_data: Message):
    logger.info("Received start or help command with this message data: {message_data}".format(message_data=message_data))
    update_id, chat_id, text = tg_manager.process_message_data(message_data)
    await tg_manager.bot.send_message(chat_id=chat_id,
                                text=config.get("REPLY_START_MESSAGE"))

@tg_manager.dp.message_handler(content_types=tg_manager.text_message)
async def send_selection(message_data: Message):
    logger.info("Received text message data: {message_data}".format(message_data=message_data))

    # add handling for multiple same messages if there is an error with webhook
    update_id, chat_id, text  = tg_manager.process_message_data(message_data)
    tg_manager.update_id = None     # why do we need it?

    chatgpt_manager.update_message_history("incoming", text=text, chat_id=chat_id)
    cgpt_response_data = chatgpt_manager.send_request(chat_id=chat_id)

    if cgpt_response_data:
        text = chatgpt_manager.preprocess_for_sending(cgpt_response_data)
        chatgpt_manager.update_message_history("outgoing", text=text, chat_id=chat_id)

        try:
            params = json.loads(text)
        except ValueError:
            logger.error(f"Didn't receive correct JSON from ChatGPT. Received: {text}")
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=config.get("REPLY_UNKNOWN_ERROR"))
            return

        departure, country, region, date_from, date_to, nights_from, nights_to, adults, child, child_age_1, child_age_2, child_age_3, stars, min_budget, max_budget, params_dict = tourvisor_manager.get_request_params(params)
        logger.info(f"Params found: {params}")
        if "NULL" in params_dict.values() or None in params_dict.values():
            null_params = set()
            params_in_russian = tourvisor_manager.params_in_russian_dict
            for param_name, param_value in params_dict.items():
                if param_value == "NULL" or param_value is None:
                    param_in_russian = params_in_russian.get(param_name)
                    null_params.add(param_in_russian)
            null_params_string = ", ".join(null_params)

            logger.info(f"Didn't receive params: {null_params_string}.")
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=config.get("REPLY_NOT_ENOUGH_PARAMS").format(params=null_params_string))
            return

        try:
            selection = tourvisor_manager.search_tours(departure, country, region, date_from, date_to, nights_from, nights_to, adults, child, child_age_1, child_age_2, child_age_3, stars, min_budget, max_budget)
            if selection is None:
                date_from = tourvisor_manager.subtract_days(date_from, 4)
                date_to = tourvisor_manager.add_days(date_to, 4)
                selection = tourvisor_manager.search_tours(departure, country, region, date_from, date_to, nights_from, nights_to, adults, child, child_age_1, child_age_2, child_age_3, stars, min_budget, max_budget, extended_dates=1)

                if selection is None:
                    await tg_manager.bot.send_message(chat_id=chat_id,
                                                      text=config.get("REPLY_NO_HOTELS_FOUND"))
                    return
            logger.info(f"Selection: {selection}")
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=selection)
        # we do catch KeyException here as we get it when we try to process an error message as an API response
        # though here we actually don't really know what happened
        except KeyError:
            await tg_manager.bot.send_message(chat_id=chat_id,
                                              text=config.get("REPLY_SEARCH_ERROR"))

    # how does tg understand to stop sending messages through webhook???

@tg_manager.dp.message_handler(content_types=tg_manager.any_but_text)
async def any_but_text_message_handler(message_data: Message):
    logger.info("Received an unsupported message type: %s", message_data)
    await tg_manager.bot.send_message(chat_id=message_data.chat.id, text=config.get("REPLY_WRONG_TYPE"))


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
