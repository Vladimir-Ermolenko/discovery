import asyncio
from json import JSONDecodeError

from aiogram.types import Update
from fastapi import APIRouter, Request, BackgroundTasks
from fastapi.responses import PlainTextResponse, JSONResponse

from api.core.dependencies import logger, tg_manager, InternalServerError, UnprocessableEntityError
from api.services.selection_service import process_webhook_selection
from api.services.params_service import process_webhook_params
from api.services.services_service import process_webhook_services


router = APIRouter()


# endpoint for precessing messages sent to Telegram Bot directly
@router.post("/webhook")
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
@router.post("/build_selection")
async def build_selection(request: Request):
    try:
        update = await request.json()
    except JSONDecodeError:
        try:
            # Try to get raw body as text (for form-data or plain)
            body = await request.body()
            if body:
                update = {"raw_body": body.decode("utf-8")}
            else:
                update = {}
        except Exception:
            update = {}

        logger.info(f"Non-JSON get selection request from client: {update}")
        return PlainTextResponse("Unprocessable Entity", status_code=422)

    logger.info(f"Received request to get selection: {update}.")
    # enqueue build selection job
    # assign job_id
    # send job_id as a response to client

    try:
        selection_dict = await process_webhook_selection(update)
        selection = selection_dict.get("selection")
        if selection:
            return JSONResponse(
                status_code=200,
                content={
                    "selection": selection
                }
            )
        else:
            reason = selection_dict.get("reason")
            if reason == "NO_TOURS_FROM_DEPARTURE":
                return JSONResponse(
                    status_code=200,
                    content={
                        "selection": None,
                        "reason": reason
                    }
                )
            elif reason == "NO_TOURS_FOUND":
                return JSONResponse(
                    status_code=200,
                    content={
                        "selection": None,
                        "reason": reason
                    }
                )

    except InternalServerError as e:
        return PlainTextResponse(str(e), status_code=500)
    except UnprocessableEntityError as e:
        return PlainTextResponse(str(e), status_code=422)

@router.post("/get_params")
async def get_params(request: Request):
    try:
        update = await request.json()
    except JSONDecodeError:
        try:
            # Try to get raw body as text (for form-data or plain)
            body = await request.body()
            if body:
                update = {"raw_body": body.decode("utf-8")}
            else:
                update = {}
        except Exception:
            update = {}

        logger.info(f"Non-JSON get params request from client: {update}")
        return PlainTextResponse("Unprocessable Entity", status_code=422)

    logger.info(f"Received request to get params: {update}.")

    try:
        params = await process_webhook_params(update)
        return JSONResponse(
            status_code=200,
            content=params
        )
    except InternalServerError as e:
        return PlainTextResponse(str(e), status_code=500)

@router.post("/get_services")
async def get_services(request: Request):
    try:
        update = await request.json()
    except JSONDecodeError:
        try:
            # Try to get raw body as text (for form-data or plain)
            body = await request.body()
            if body:
                update = {"raw_body": body.decode("utf-8")}
            else:
                update = {}
        except Exception:
            update = {}

        logger.info(f"Non-JSON get services request from client: {update}")
        return PlainTextResponse("Unprocessable Entity", status_code=422)

    logger.info(f"Received request to get services: {update}")

    try:
        params = await process_webhook_services(update)
        return JSONResponse(
            status_code=200,
            content=params
        )
    except InternalServerError as e:
        return PlainTextResponse(str(e), status_code=500)
