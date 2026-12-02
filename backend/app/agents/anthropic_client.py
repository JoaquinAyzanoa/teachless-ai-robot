from collections.abc import Callable

from anthropic import APIError, AsyncAnthropic

from backend.app.infra.settings import ClaudeSettings


class ProviderUnavailable(RuntimeError):
    pass


class AnthropicProvider:
    def __init__(self, settings: ClaudeSettings):
        self._client = AsyncAnthropic(
            api_key=settings.api_key.get_secret_value(), timeout=90, max_retries=0,
        )
        self._settings = settings

    async def close(self) -> None:
        await self._client.close()

    async def complete(self, system, messages, tools):
        return await self.complete_observing_result(system, messages, tools)

    async def complete_observing_result(
        self, system, messages, tools, on_result_start: Callable[[], None] | None = None,
    ):
        try:
            async with self._client.messages.stream(
                model=self._settings.model, max_tokens=self._settings.max_tokens,
                system=system, messages=messages, **({"tools": tools} if tools else {}),
            ) as stream:
                if on_result_start is not None:
                    async for event in stream:
                        if event.type != "content_block_start":
                            continue
                        block = event.content_block
                        if block.type == "tool_use" and block.name == "submit_result":
                            on_result_start()
                            break
                message = await stream.get_final_message()
        except APIError as error:
            status = getattr(error, "status_code", None)
            label = f"HTTP {status}" if status else type(error).__name__
            raise ProviderUnavailable(f"Claude request failed ({label})") from None
        return message.stop_reason, [
            block.model_dump(exclude_none=True) for block in message.content
        ]
