import json

from api.core.dependencies import (
    logger,
    chatgpt_manager,
    tourvisor_manager,
    session_manager,
    InternalServerError,
)


async def process_webhook_params(payload: dict):
    update = payload
    text = update.get("text")

    try:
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
                f"Got no response / timeout / other error from GPT: {cgpt_response_data_main, cgpt_response_data_services}"
            )
            raise InternalServerError("GPT internal error")
        else:
            logger.info(
                f"Received responses from GPT:\n1.Params: {cgpt_response_data_main}\n2.Services: {cgpt_response_data_services}"
            )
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

            params_processed = tourvisor_manager.get_request_params(
                params, services
            ).get("web_params")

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
            "services",
        }

        filtered_parms = {
            key: value for key, value in params_processed.items() if key in allowed_keys
        }

        return filtered_parms

    except InternalServerError as e:
        raise e

    # added for finding error cause
    except Exception as e:
        logger.error(f"Exception occurred: {e}")
        raise InternalServerError("Selection service internal error")
