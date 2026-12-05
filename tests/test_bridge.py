from __future__ import annotations

from src.core.bridge import BoundRoute, Bridge
from src.core.interfaces import BaseTarget
from src.core.models import Endpoint, UnifiedMessage


class DummyTarget(BaseTarget):
    def __init__(self, should_fail: bool = False) -> None:
        self.received: list[tuple[int, UnifiedMessage]] = []
        self.close_count = 0
        self._should_fail = should_fail

    async def send(self, chat_id: int, message: UnifiedMessage) -> None:
        if self._should_fail:
            raise RuntimeError("boom")
        self.received.append((chat_id, message))

    async def close(self) -> None:
        self.close_count += 1


async def test_bridge_routes_to_matching_endpoint() -> None:
    tg_target = DummyTarget()
    vk_target = DummyTarget()

    vk_ep = Endpoint(type="vk", chat_id=2000000001)
    tg_ep = Endpoint(type="telegram", chat_id=-100123)

    bridge = Bridge(
        sources=[],
        routes=[
            BoundRoute(name="vk-to-tg", source=vk_ep, target=tg_ep, adapter=tg_target),
            BoundRoute(name="tg-to-vk", source=tg_ep, target=vk_ep, adapter=vk_target),
        ],
    )

    msg = UnifiedMessage(sender_name="Пётр", text="Привет!")
    await bridge.handle_message(vk_ep, msg)

    assert tg_target.received == [(-100123, msg)]
    assert vk_target.received == []


async def test_bridge_skips_empty_message() -> None:
    target = DummyTarget()
    vk_ep = Endpoint(type="vk", chat_id=2000000001)
    tg_ep = Endpoint(type="telegram", chat_id=-100123)

    bridge = Bridge(
        sources=[],
        routes=[BoundRoute(name="r1", source=vk_ep, target=tg_ep, adapter=target)],
    )

    await bridge.handle_message(vk_ep, UnifiedMessage(sender_name="Пётр", text="   "))
    assert target.received == []


async def test_bridge_isolates_route_errors_and_supports_fanout() -> None:
    failing_target = DummyTarget(should_fail=True)
    healthy_target = DummyTarget()
    vk_ep = Endpoint(type="vk", chat_id=2000000001)

    bridge = Bridge(
        sources=[],
        routes=[
            BoundRoute(
                name="fail-route",
                source=vk_ep,
                target=Endpoint(type="telegram", chat_id=-1),
                adapter=failing_target,
            ),
            BoundRoute(
                name="ok-route",
                source=vk_ep,
                target=Endpoint(type="telegram", chat_id=-2),
                adapter=healthy_target,
            ),
        ],
    )

    msg = UnifiedMessage(sender_name="Пётр", text="Тест")
    await bridge.handle_message(vk_ep, msg)

    assert healthy_target.received == [(-2, msg)]


async def test_bridge_shutdown_closes_shared_target_once() -> None:
    shared_target = DummyTarget()
    bridge = Bridge(
        sources=[],
        routes=[
            BoundRoute(
                name="r1",
                source=Endpoint(type="vk", chat_id=1),
                target=Endpoint(type="telegram", chat_id=-1),
                adapter=shared_target,
            ),
            BoundRoute(
                name="r2",
                source=Endpoint(type="vk", chat_id=2),
                target=Endpoint(type="telegram", chat_id=-2),
                adapter=shared_target,
            ),
        ],
    )

    await bridge.shutdown()
    assert shared_target.close_count == 1
