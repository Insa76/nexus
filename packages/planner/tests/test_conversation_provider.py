from unittest.mock import AsyncMock, patch

import httpx
import pytest

from planner.conversation_provider import ConversationProvider


@pytest.mark.asyncio
async def test_provider_sends_plain_chat_without_tools():
    provider = ConversationProvider(model="llama3:latest")
    response = httpx.Response(200, json={"message": {"content": "Hola, seguimos."}}, request=httpx.Request("POST", "http://localhost/api/chat"))
    with patch("planner.conversation_provider.httpx.AsyncClient") as client_cls:
        client = client_cls.return_value.__aenter__.return_value
        client.post = AsyncMock(return_value=response)
        answer = await provider.respond("¿Seguimos?", {"last_request": "hola"}, [{"role": "user", "content": "hola"}])
    assert answer == "Hola, seguimos."
    payload = client.post.await_args.kwargs["json"]
    assert payload["stream"] is False
    assert all("tools" not in message for message in payload["messages"])


@pytest.mark.asyncio
async def test_provider_rejects_empty_response():
    provider = ConversationProvider()
    response = httpx.Response(200, json={"message": {"content": " "}}, request=httpx.Request("POST", "http://localhost/api/chat"))
    with patch("planner.conversation_provider.httpx.AsyncClient") as client_cls:
        client_cls.return_value.__aenter__.return_value.post = AsyncMock(return_value=response)
        with pytest.raises(RuntimeError):
            await provider.respond("Hola")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "input_text, expected",
    [
        (
            "Hola Nexus. Respondé únicamente: conexión de prueba correcta.",
            "conexión de prueba correcta.",
        ),
        (
            "Respondé únicamente: OK",
            "OK",
        ),
    ],
)
async def test_provider_returns_explicit_response_verbatim(input_text, expected):
    provider = ConversationProvider(model="llama3:latest")

    with patch("planner.conversation_provider.httpx.AsyncClient") as client_cls:
        answer = await provider.respond(input_text)

    assert answer == expected
    client_cls.assert_not_called()
