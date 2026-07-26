import asyncio
from collections.abc import AsyncIterator  # noqa: F401
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.core.dependencies import logger, session_manager, tg_manager
from api.router import router as api_router
from api.services.user_queues import job_dispatcher


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """
    Registers the webhook with Telegram on startup and cleans resources on shutdown.
    """
    webhook_info = await tg_manager.bot.get_webhook_info()
    if webhook_info.url != tg_manager.webhook_url:
        await tg_manager.bot.set_webhook(
            tg_manager.webhook_url, secret_token=tg_manager.webhook_secret
        )
        logger.info(f"Webhook set to {tg_manager.webhook_url}")
    else:
        logger.info(f"Webhook is already set to {tg_manager.webhook_url}")

    await session_manager.init_session()
    dispatcher_task = asyncio.create_task(job_dispatcher())

    yield

    dispatcher_task.cancel()
    bot_session = await tg_manager.bot.get_session()
    if bot_session:
        await bot_session.close()
    await session_manager.close_session()
    logger.info("Service is shutting down...")


app = FastAPI(title="Discovery Selection Service", lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000)
