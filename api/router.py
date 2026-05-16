import uuid
import asyncio
from json import JSONDecodeError
from typing import Any

from aiogram.types import Update
from fastapi import APIRouter, Request, BackgroundTasks
from fastapi.responses import PlainTextResponse, JSONResponse

from api.core.dependencies import logger, tg_manager, InternalServerError
from api.services.params_service import process_webhook_params
from api.services.services_service import process_webhook_services
from api.services.user_queues import enqueue_job, result_store


router = APIRouter()

_update_tasks: set[asyncio.Task[Any]] = set()


# endpoint for precessing messages sent to Telegram Bot directly
@router.post("/webhook")
async def webhook(request: Request) -> PlainTextResponse:
    """
    Handles incoming Telegram updates via webhook.
    """
    update = Update(**await request.json())
    tg_manager.update_id = update.update_id

    task = asyncio.create_task(tg_manager.dp.process_update(update))
    _update_tasks.add(task)
    task.add_done_callback(_update_tasks.discard)

    return PlainTextResponse("ok", status_code=200)


# external webhook to build selection based on received message history
@router.post("/build_selection")
async def build_selection(request: Request, background_tasks: BackgroundTasks) -> PlainTextResponse | JSONResponse:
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

    request_type = update.get("type")

    if request_type == "get_selection":
        logger.info(f"Received request to get selection: {update}.")
        job_id = uuid.uuid4().hex
        background_tasks.add_task(enqueue_job, job_id, update)
        return JSONResponse(
            status_code=200,
            content={
                "status": "accepted",
                "job_id": job_id,
            },
        )
    elif request_type == "status_update":
        logger.info(f"Received request to get status_update: {update}.")
        job_id = update.get("job_id")
        if not job_id:
            return PlainTextResponse("No job_id field is provided", status_code=422)

        job_entry = result_store.get(job_id)
        if not job_entry:
            return PlainTextResponse("No such job_id", status_code=422)
        job = job_entry.get("status")

        if job in ("accepted", "processing"):
            return PlainTextResponse("Processing", status_code=202)
        elif job == "done":
            return PlainTextResponse("Done", status_code=200)
        elif job == "failed":
            return PlainTextResponse(
                "Couldn't find tours due to an error on server side", status_code=500
            )
        else:
            return PlainTextResponse("Unknown job_id", status_code=422)

    elif request_type == "result":
        logger.info(f"Received request to get selection result: {update}.")
        job_id = update.get("job_id")
        if not job_id:
            return PlainTextResponse("No job_id field is provided", status_code=422)

        job_entry = result_store.get(job_id)
        if not job_entry:
            return PlainTextResponse("No such job_id", status_code=422)

        selection_dict = job_entry.get("result")
        if not selection_dict:
            return PlainTextResponse("Result not ready", status_code=202)

        selection = selection_dict.get("selection")
        params_processed = selection_dict.get("params_processed")
        if selection:
            return JSONResponse(status_code=200, content=selection_dict)
        else:
            reason = selection_dict.get("reason")
            if reason == "NO_TOURS_FROM_DEPARTURE":
                return JSONResponse(
                    status_code=200,
                    content={
                        "selection": None,
                        "reason": reason,
                        "params_processed": params_processed,
                    },
                )
            elif reason == "NO_TOURS_FOUND":
                return JSONResponse(
                    status_code=200,
                    content={
                        "selection": None,
                        "reason": reason,
                        "params_processed": params_processed,
                    },
                )
            else:
                return JSONResponse(
                    status_code=200,
                    content={"selection": None, "params_processed": params_processed},
                )
    else:
        return PlainTextResponse("Invalid request type field", status_code=422)


@router.post("/get_params")
async def get_params(request: Request) -> PlainTextResponse | JSONResponse:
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
        return JSONResponse(status_code=200, content=params)
    except InternalServerError as e:
        return PlainTextResponse(str(e), status_code=500)


@router.post("/get_services")
async def get_services(request: Request) -> PlainTextResponse | JSONResponse:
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
        return JSONResponse(status_code=200, content=params)
    except InternalServerError as e:
        return PlainTextResponse(str(e), status_code=500)
