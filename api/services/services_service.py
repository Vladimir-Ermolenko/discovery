import json

from api.core.dependencies import logger, chatgpt_manager, session_manager, InternalServerError

async def process_webhook_services(payload: dict):
    update = payload
    text = update.get("text")

    try:
        messages = chatgpt_manager.build_messages([{"role": "user", "text": text}], request_type="services")
        cgpt_response_data = await chatgpt_manager.send_request(session=session_manager.session, messages=messages)

        if cgpt_response_data in ("no response", "timeout", "error") or "error" in cgpt_response_data.keys():
            logger.error(f"Got no response / timeout / other error from GPT: {cgpt_response_data}")
            raise InternalServerError("GPT internal error")
        else:
            text = chatgpt_manager.preprocess_for_sending(cgpt_response_data)
            try:
                params = json.loads(text)
            except ValueError:
                logger.error(f"Didn't receive correct JSON from ChatGPT. Received: {text}")
                raise InternalServerError("GPT internal error")

            logger.info(f"Services found: {params}")

        return params

    except InternalServerError as e:
        raise e

    # added for finding error cause
    except Exception as e:
        logger.error(f"Exception occured: {e}")
        raise InternalServerError("Selection service internal error")