import json
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam


class ChatGPTManager:
    def __init__(
        self,
        org_key: str,
        api_key: str,
        instructions_main: str,
        instructions_services: str,
    ) -> None:
        self.client = AsyncOpenAI(api_key=api_key, organization=org_key)

        self.system_message_main: ChatCompletionMessageParam = {
            "role": "developer",
            "content": [{"type": "text", "text": instructions_main}],
        }
        self.system_message_services: ChatCompletionMessageParam = {
            "role": "developer",
            "content": [{"type": "text", "text": instructions_services}],
        }

    def build_messages(
        self, crm_messages: list[dict[str, str]], request_type: str
    ) -> list[ChatCompletionMessageParam]:
        system = (
            self.system_message_services
            if request_type == "services"
            else self.system_message_main
        )
        messages: list[ChatCompletionMessageParam] = [system]
        for msg in crm_messages:
            # cast tells Pyright to trust the dict is a valid ChatCompletionMessageParam
            messages.append(
                cast(
                    ChatCompletionMessageParam,
                    {"role": msg["role"], "content": msg["text"]},
                )
            )
        return messages

    async def send_request(
        self, messages: list[ChatCompletionMessageParam]
    ) -> dict[str, Any]:
        response = await self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            response_format={"type": "json_object"},
            max_tokens=300,
        )
        content = response.choices[0].message.content or ""
        return json.loads(content)
