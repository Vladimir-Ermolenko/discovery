import asyncio
import aiohttp
import json

class ChatGPTManager:
    def __init__(self, url, org_key, api_key, instructions_main, instructions_services):
        self.url = url
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "OpenAI-Organization": org_key,
            "Content-Type": "application/json",
        }

        self.system_message_main = {
            "role": "developer",
            "content": [
                {"type": "text", "text": instructions_main},
            ],
        }

        self.system_message_services = {
            "role": "developer",
            "content": [
                {"type": "text", "text": instructions_services},
            ],
        }

    def build_messages(self, crm_messages: list[dict], request_type) -> list[dict]:
        if request_type == "services":
            messages = [self.system_message_services]
        else:
            messages = [self.system_message_main]

        for msg in crm_messages:
            messages.append({
                "role": msg["role"],
                "content": [{"type": "text", "text": msg["text"]}],
            })

        return messages

    async def send_request(self, session, messages):
        payload = {
            "model": "gpt-4o",
            "messages": messages,
            "max_tokens": 200  # prevents excessive billing
        }

        try:
            async with session.post(self.url, json=payload, headers=self.headers) as response:
                full_response = []  # list to store chunks
                async for chunk in response.content.iter_any():  # stream response
                    if chunk:
                        full_response.append(chunk.decode())  # decode bytes to string

                if not full_response:  # if no data was received
                    return "no response"

                response = json.loads("".join(full_response))
                return response  # combine chunks into full response
        except asyncio.TimeoutError:
            return "timeout"
        except aiohttp.ClientError as e:
            return "error"

    @staticmethod
    def preprocess_for_sending(cgpt_response):
        return cgpt_response["choices"][0]["message"]["content"]