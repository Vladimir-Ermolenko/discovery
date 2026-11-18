from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
)

from api.core.dependencies import (
    chatgpt_manager,
    config,
    logger,
    session_manager,
    tg_manager,
    tourvisor_manager,
)
from telegram.telegram_manager import Message
from tourvisor.quiquo import publish


@tg_manager.dp.message_handler(commands=["start", "help"])
async def send_instruction(message_data: Message) -> None:
    logger.info(f"Received start or help command with this message data: {message_data}")
    update_id, chat_id, text = tg_manager.process_message_data(message_data)
    await tg_manager.bot.send_message(chat_id=chat_id, text=config["REPLY_START_MESSAGE"])


@tg_manager.dp.message_handler(content_types=tg_manager.text_message)
async def send_selection(message_data: Message) -> None:
    logger.info("Received text message data: {message_data}".format(message_data=message_data))

    update_id, chat_id, text = tg_manager.process_message_data(message_data)
    if not isinstance(text, str):
        return

    messages = chatgpt_manager.build_messages([{"role": "user", "text": text}], request_type="main")
    try:
        params = await chatgpt_manager.send_request(messages)
    except Exception as e:
        logger.error(f"GPT request failed: {e}")
        await tg_manager.bot.send_message(chat_id=chat_id, text=config["REPLY_UNKNOWN_ERROR"])
        return

    params_processed = tourvisor_manager.get_request_params(params)

    logger.info(f"Params found: {params}")
    if (
        "NULL" in params_processed["api_params"].values()
        or None in params_processed["api_params"].values()
    ):
        null_params: set[str] = set()
        params_in_russian = tourvisor_manager.params_in_russian_dict
        for param_name, param_value in params_processed["api_params"].items():
            if param_value == "NULL" or param_value is None:
                param_in_russian = params_in_russian.get(param_name) or param_name
                null_params.add(param_in_russian)
        null_params_string = ", ".join(null_params)

        logger.error(f"Didn't receive params: {null_params_string}.")
        await tg_manager.bot.send_message(
            chat_id=chat_id,
            text=config["REPLY_NOT_ENOUGH_PARAMS"].format(params=null_params_string),
        )
        return

    assert session_manager.session is not None
    try:
        selection, hotel_list, tour_ids = await tourvisor_manager.search_tours(
            session=session_manager.session, params=params_processed["api_params"]
        )
        extended_dates = 0
        if selection is None:
            new_date_from = tourvisor_manager.subtract_days(params_processed["api_params"]["date_from"], 4)
            new_date_to = tourvisor_manager.add_days(params_processed["api_params"]["date_to"], 4)
            params_processed["api_params"]["date_from"] = new_date_from
            params_processed["api_params"]["date_to"] = new_date_to
            params_processed["web_params"]["date_from"] = new_date_from
            params_processed["web_params"]["date_to"] = new_date_to
            extended_dates = 1
            selection, hotel_list, tour_ids = await tourvisor_manager.search_tours(
                session=session_manager.session, params=params_processed["api_params"]
            )

            if selection is None:
                await tg_manager.bot.send_message(chat_id=chat_id, text=config["REPLY_NO_HOTELS_FOUND"])
                return

        assert hotel_list is not None
        logger.info(f"Selection: {selection}")
        notice = (
            "На выбранные даты туров нет, поэтому я подобрала варианты с вылетом в пределах четырёх дней.\n"
            if extended_dates else ""
        )
        delivery = await publish(
            tourvisor_manager, tour_ids, hotel_list, selection, params_processed["api_params"],
            notice, session=session_manager.session,
        )
        if delivery is not None:
            await tg_manager.bot.send_message(chat_id=chat_id, text=delivery.text)
            return

        logger.info("Trying to create link")

        try:
            try:
                selection_link = await tourvisor_manager.get_selection_link_api(
                    session_manager.session, tour_ids or []
                )
            except Exception as e:
                logger.warning(f"Tourvisor cart API failed, using Selenium fallback: {e}")
                selection_link = tourvisor_manager.get_selection_link(params_processed["web_params"], hotel_list)
            if extended_dates:
                selection_start = f"На конкретную дату, к сожалению, нет рейсов, поэтому я подобрала для Вас туры в промежутке 4-х дней от выбранной даты: {selection_link}\n"
            else:
                selection_start = f"Вот подборка туров по вашему запросу: {selection_link}\n"
            selection = selection_start + selection
            logger.info(f"Created link successfully: {selection_link}")
        except (NoSuchElementException, TimeoutException, WebDriverException) as e:
            logger.error(f"Failed to create selection link due to this error: {e}", exc_info=True)
            selection = "К сожалению, не удалось сформировать ссылку на подборку. Попробуйте отправить запрос снова.\n" + selection

        await tg_manager.bot.send_message(chat_id=chat_id, text=selection)

    # KeyError means we got an unexpected response shape from Tourvisor
    except KeyError:
        await tg_manager.bot.send_message(chat_id=chat_id, text=config["REPLY_SEARCH_ERROR"])


@tg_manager.dp.message_handler(content_types=tg_manager.any_but_text)
async def any_but_text_message_handler(message_data: Message) -> None:
    logger.info("Received an unsupported message type: %s", message_data)
    await tg_manager.bot.send_message(chat_id=message_data.chat.id, text=config["REPLY_WRONG_TYPE"])
