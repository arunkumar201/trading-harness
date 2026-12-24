"""Editing the last question: ``replaces`` puts the new one, and its answer, in place of the old."""

from __future__ import annotations

from api_support import Client


async def questions(client: Client, chat: str) -> list[str]:
    reply = await client.get(f"/api/v1/chat/conversations/{chat}")
    return [m["content"] for m in reply.json()["messages"] if m["role"] == "user"]


async def test_an_edited_question_takes_the_place_of_the_last(client: Client) -> None:
    chat = (await client.ask("/help"))[0][1]["id"]
    await client.ask("/market", chat)
    body = {"conversation_id": chat, "message": "/services", "replaces": "/market"}
    assert (await client.post("/api/v1/chat", json=body)).status_code == 200
    assert await questions(client, chat) == ["/help", "/services"]


async def test_another_question_than_the_last_is_left_alone(client: Client) -> None:
    chat = (await client.ask("/help"))[0][1]["id"]
    body = {"conversation_id": chat, "message": "/services", "replaces": "/market"}
    assert (await client.post("/api/v1/chat", json=body)).status_code == 200
    assert await questions(client, chat) == ["/help", "/services"]


async def test_a_question_that_drafted_an_order_stays(client: Client) -> None:
    chat = (await client.ask("/buy ZELQORA 3"))[0][1]["id"]
    body = {"conversation_id": chat, "message": "/help", "replaces": "/buy ZELQORA 3"}
    refused = await client.post("/api/v1/chat", json=body)
    assert refused.status_code == 409, refused.text
    assert await questions(client, chat) == ["/buy ZELQORA 3"]
