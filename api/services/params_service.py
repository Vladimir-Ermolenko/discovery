import asyncio
from typing import Any

from api.core.dependencies import (
    InternalServerError,
    chatgpt_manager,
    logger,
    tourvisor_manager,
)


async def process_webhook_params(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text")
    if not isinstance(text, str):
        raise InternalServerError("Missing or invalid 'text' field")

    try:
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

        logger.info(f"Received responses from GPT:\n1.Params: {params}\n2.Services: {services}")

        params_processed = tourvisor_manager.get_request_params(
            params, services
        ).get("web_params")
        if params_processed is None:
            raise InternalServerError("Internal processing error")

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
            "adults_more_than_n",
            "child",
            "child_age_1",
            "child_age_2",
            "child_age_3",
            "services",
        }
        params_processed = {key: value for key, value in params_processed.items() if key in allowed_keys}

        logger.info(f"Params found: {params_processed}")

        null_params: set[str] = set()
        params_in_russian = tourvisor_manager.params_in_russian_dict
        for param_name, param_value in params_processed.items():
            if param_value == "NULL" or param_value is None:
                params_processed[param_name] = None
                param_in_russian = params_in_russian.get(param_name) or param_name
                null_params.add(param_in_russian)

        if null_params:
            null_params_string = ", ".join(null_params)
            logger.warning(f"Didn't receive params: {null_params_string}.")

        return params_processed

    except InternalServerError as e:
        raise e

    except Exception as e:
        logger.error(f"Exception occurred: {e}")
        raise InternalServerError("Selection service internal error")
