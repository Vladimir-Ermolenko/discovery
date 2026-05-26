import asyncio
import time

from concurrent.futures import ProcessPoolExecutor

from api.services.selection_service import process_webhook_selection
from api.core.dependencies import logger


job_queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
result_store: dict[str, dict] = {}

_RESULT_TTL = 3600


def _evict_stale_results() -> None:
    cutoff = time.monotonic() - _RESULT_TTL
    stale = [k for k, v in result_store.items() if v.get("_ts", 0) < cutoff]
    for k in stale:
        del result_store[k]


async def enqueue_job(job_id: str, payload: dict) -> None:
    _evict_stale_results()
    result_store[job_id] = {"status": "accepted", "_ts": time.monotonic()}
    await job_queue.put((job_id, payload))

async def job_dispatcher() -> None:
    with ProcessPoolExecutor(max_workers=1) as pool:
        while True:
            job_id, payload = await job_queue.get()

            result_store[job_id] = {"status": "processing", "_ts": time.monotonic()}

            try:
                selection = await process_webhook_selection(payload, pool)

                result_store[job_id] = {
                    "status": "done",
                    "result": selection,
                    "_ts": time.monotonic(),
                }
            except Exception as e:
                result_store[job_id] = {
                    "status": "failed",
                    "error": str(e),
                    "_ts": time.monotonic(),
                }
                logger.error(f"Job dispatcher error: {e}")

            finally:
                job_queue.task_done()
