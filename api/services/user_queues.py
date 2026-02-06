import asyncio

from concurrent.futures import ProcessPoolExecutor

from api.services.selection_service import process_webhook_selection
from api.core.dependencies import logger


job_queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
result_store: dict[str, dict] = {}


async def enqueue_job(job_id: str, payload: dict):
    await job_queue.put((job_id, payload))

async def job_dispatcher():
    loop = asyncio.get_running_loop()

    with ProcessPoolExecutor(max_workers=1) as pool:
        while True:
            job_id, payload = await job_queue.get()

            result_store[job_id] = {"status": "processing"}

            try:
                result = await loop.run_in_executor(
                    pool,
                    process_webhook_selection,  # sync
                    payload,
                )
                result_store[job_id] = {
                    "status": "done",
                    "result": result,
                }
            except Exception as e:
                result_store[job_id] = {
                    "status": "failed",
                    "error": str(e),
                }
                logger.error(f"Job dispatcher error: {e}")

            finally:
                job_queue.task_done()
