import aiohttp


class SessionManager:
    def __init__(self):
        self.session = None

    async def init_session(self):
        """
        Initializes a single ClientSession instance for reuse.
        """
        if self.session is None:
            self.session = aiohttp.ClientSession()

    async def close_session(self):
        """
        Closes the ClientSession when shutting down.
        """
        if self.session:
            await self.session.close()
            self.session = None