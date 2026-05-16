from typing import Any

from api.core.dependencies import logger, chatgpt_manager, InternalServerError


async def process_webhook_services(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text")
    if not isinstance(text, str):
        raise InternalServerError("Missing or invalid 'text' field")

    try:
        messages = chatgpt_manager.build_messages(
            [{"role": "user", "text": text}], request_type="services"
        )
        try:
            params = await chatgpt_manager.send_request(messages)
        except Exception as e:
            logger.error(f"GPT request failed: {e}")
            raise InternalServerError("GPT internal error")

        logger.info(f"Services found: {params}")
        return params

    except InternalServerError as e:
        raise e

    except Exception as e:
        logger.error(f"Exception occurred: {e}")
        raise InternalServerError("Selection service internal error")
