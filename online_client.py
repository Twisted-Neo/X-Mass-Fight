import asyncio
import json
import queue
import threading
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed


class OnlineClient:
    """Thread-safe WebSocket client for host-authoritative online multiplayer."""

    def __init__(self, server_url: str) -> None:
        self.server_url = server_url
        self.inbox: queue.Queue[dict[str, Any]] = queue.Queue()
        self.connected: bool = False
        self.player_id: int | None = None
        self.is_host: bool = False
        self.room_code: str | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._connection_task())
        finally:
            self._loop.close()

    async def _connection_task(self) -> None:
        try:
            async with connect(self.server_url, ping_interval=20, ping_timeout=20) as ws:
                self._ws = ws
                self.connected = True
                self.inbox.put({"type": "connected"})

                async for raw in ws:
                    if self._stop_event.is_set():
                        break
                    msg = json.loads(raw)
                    self._track_local_state(msg)
                    self.inbox.put(msg)
        except (OSError, ConnectionClosed, Exception) as exc:
            self.inbox.put({"type": "disconnected", "reason": str(exc)})
        finally:
            self.connected = False
            self._ws = None

    def _track_local_state(self, msg: dict[str, Any]) -> None:
        msg_type = msg.get("type")
        if msg_type == "room_created":
            self.player_id = 0
            self.is_host = True
            self.room_code = msg["room"]["room_code"]
        elif msg_type == "room_joined":
            self.player_id = msg["player_id"]
            self.is_host = False
            self.room_code = msg["room"]["room_code"]
        elif msg_type in ("left_room", "room_closed"):
            self.player_id = None
            self.is_host = False
            self.room_code = None

    def _send(self, data: dict[str, Any]) -> None:
        if not self.connected or not self._loop or not self._ws:
            return
        raw = json.dumps(data)

        async def _do_send() -> None:
            if self._ws:
                try:
                    await self._ws.send(raw)
                except ConnectionClosed:
                    pass

        self._loop.call_soon_threadsafe(asyncio.create_task, _do_send())

    # --- Room Discovery & Lifecycle ---

    def request_room_list(self) -> None:
        self._send({"type": "list_rooms"})

    def create_room(
        self,
        room_name: str,
        host_name: str,
        max_players: int = 4,
        is_public: bool = True,
    ) -> None:
        self._send(
            {
                "type": "create_room",
                "room_name": room_name,
                "host_name": host_name,
                "max_players": max(2, min(12, max_players)),
                "is_public": is_public,
            }
        )

    def update_room(
        self,
        is_public: bool | None = None,
        max_players: int | None = None,
        in_match: bool | None = None,
    ) -> None:
        payload: dict[str, Any] = {"type": "update_room"}
        if is_public is not None:
            payload["is_public"] = is_public
        if max_players is not None:
            payload["max_players"] = max(2, min(12, max_players))
        if in_match is not None:
            payload["in_match"] = in_match
        self._send(payload)

    def join_room(self, room_code: str, player_name: str) -> None:
        self._send(
            {
                "type": "join_room",
                "room_code": room_code.strip().upper(),
                "player_name": player_name,
            }
        )

    def leave_room(self) -> None:
        self._send({"type": "leave_room"})

    # --- Gameplay Messaging ---

    def send_input_to_host(self, payload: dict[str, Any]) -> None:
        self._send({"type": "to_host", "payload": payload})

    def broadcast_state(self, payload: dict[str, Any]) -> None:
        self._send({"type": "broadcast", "payload": payload})

    def send_to_player(self, target_id: int, payload: dict[str, Any]) -> None:
        self._send({"type": "to_player", "target_id": target_id, "payload": payload})

    def poll_events(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        while True:
            try:
                events.append(self.inbox.get_nowait())
            except queue.Empty:
                break
        return events

    def stop(self) -> None:
        self._stop_event.set()
        if self._loop and self._ws:
            self._loop.call_soon_threadsafe(asyncio.create_task, self._ws.close())
        self.connected = False