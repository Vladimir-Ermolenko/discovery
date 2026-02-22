import json

from selenium.common.exceptions import NoSuchElementException, TimeoutException, WebDriverException

from telegram.telegram_manager import Message
from api.core.dependencies import tg_manager, logger, config, chatgpt_manager, session_manager, tourvisor_manager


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
            selection, hotel_list = await tourvisor_manager.search_tours(session=session_manager.session,
                                                                         params=params_processed["api_params"])
            extended_dates = 0
            if selection is None:
                new_date_from = tourvisor_manager.subtract_days(params_processed["api_params"]["date_from"], 4)
                new_date_to = tourvisor_manager.add_days(params_processed["api_params"]["date_to"], 4)
                params_processed["api_params"]["date_from"] = new_date_from
                params_processed["api_params"]["date_to"] = new_date_to
                params_processed["web_params"]["date_from"] = new_date_from
                params_processed["web_params"]["date_to"] = new_date_to
                extended_dates = 1
                selection, hotel_list = await tourvisor_manager.search_tours(session=session_manager.session,
                                                                             params=params_processed["api_params"])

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