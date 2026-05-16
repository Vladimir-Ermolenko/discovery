import aiohttp
from aiohttp import ClientSession


class SessionManager:
    def __init__(self) -> None:
        self.session: ClientSession | None = None

    async def init_session(self) -> None:
        if self.session is None:
            self.session = aiohttp.ClientSession()

    async def close_session(self) -> None:
        if self.session:
            await self.session.close()
            self.session = None