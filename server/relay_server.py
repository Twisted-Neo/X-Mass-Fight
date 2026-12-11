import asyncio
import json
import os
import random
import string
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

GLOBAL_MIN_PLAYERS = 2
GLOBAL_MAX_PLAYERS = 12
ROOM_CODE_LENGTH = 5


@dataclass
class Room:
    code: str
    room_name: str
    host_name: str
    host_ws: ServerConnection
    max_players: int
    is_public: bool = True
    in_match: bool = False
    players: dict[int, dict[str, Any]] = field(default_factory=dict)
    next_player_id: int = 1

    def public_summary(self) -> dict[str, Any]:
        return {
            "room_code": self.code,
            "room_name": self.room_name,
            "host_name": self.host_name,
            "current_players": len(self.players),
            "max_players": self.max_players,
            "in_match": self.in_match,
        }

    def full_state(self) -> dict[str, Any]:
        return {
            "room_code": self.code,
            "room_name": self.room_name,
            "host_name": self.host_name,
            "is_public": self.is_public,
            "max_players": self.max_players,
            "in_match": self.in_match,
            "players": [
                {"player_id": pid, "name": info["name"], "is_host": pid == 0}
                for pid, info in self.players.items()
            ],
        }


# Active rooms keyed by 5-letter uppercase room code
ROOMS: dict[str, Room] = {}
# Maps a connected websocket -> (room_code, player_id)
SESSIONS: dict[ServerConnection, tuple[str, int]] = {}


def generate_room_code() -> str:
    while True:
        code = "".join(random.choices(string.ascii_uppercase, k=ROOM_CODE_LENGTH))
        if code not in ROOMS:
            return code


def clamp_max_players(value: Any, minimum: int = GLOBAL_MIN_PLAYERS) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = GLOBAL_MIN_PLAYERS
    return max(minimum, min(GLOBAL_MAX_PLAYERS, parsed))


async def safe_send(ws: ServerConnection, payload: dict[str, Any]) -> None:
    try:
        await ws.send(json.dumps(payload))
    except ConnectionClosed:
        pass


async def broadcast_room(
    room: Room, payload: dict[str, Any], exclude_ws: ServerConnection | None = None
) -> None:
    targets = [
        info["ws"]
        for info in room.players.values()
        if info["ws"] is not exclude_ws
    ]
    if targets:
        await asyncio.gather(*(safe_send(ws, payload) for ws in targets))


async def leave_current_room(ws: ServerConnection) -> None:
    session = SESSIONS.pop(ws, None)
    if not session:
        return

    code, player_id = session
    room = ROOMS.get(code)
    if not room:
        return

    if player_id == 0:
        # Host left: close room and notify all remaining clients
        ROOMS.pop(code, None)
        for pid, info in list(room.players.items()):
            if pid != 0:
                SESSIONS.pop(info["ws"], None)
        await broadcast_room(
            room,
            {"type": "room_closed", "reason": "Host disconnected."},
            exclude_ws=ws,
        )
    else:
        removed = room.players.pop(player_id, None)
        if removed:
            await broadcast_room(
                room,
                {
                    "type": "player_left",
                    "player_id": player_id,
                    "room": room.full_state(),
                },
            )


async def handle_message(ws: ServerConnection, msg: dict[str, Any]) -> None:
    msg_type = msg.get("type")

    # 1. Fetch all Public rooms (Private rooms are never returned)
    if msg_type == "list_rooms":
        public_rooms = [
            room.public_summary()
            for room in ROOMS.values()
            if room.is_public
        ]
        await safe_send(ws, {"type": "room_list", "rooms": public_rooms})
        return

    # 2. Host creates a new room
    if msg_type == "create_room":
        await leave_current_room(ws)
        code = generate_room_code()
        host_name = str(msg.get("host_name", "Host"))[:24]
        room_name = str(msg.get("room_name", f"{host_name}'s Room"))[:32]
        max_players = clamp_max_players(msg.get("max_players", 4))
        is_public = bool(msg.get("is_public", True))

        room = Room(
            code=code,
            room_name=room_name,
            host_name=host_name,
            host_ws=ws,
            max_players=max_players,
            is_public=is_public,
            players={0: {"ws": ws, "name": host_name}},
        )
        ROOMS[code] = room
        SESSIONS[ws] = (code, 0)

        await safe_send(
            ws,
            {
                "type": "room_created",
                "player_id": 0,
                "room": room.full_state(),
            },
        )
        return

    # 3. Client joins by 5-letter room code (used for both Public clicks & Private code entry)
    if msg_type == "join_room":
        await leave_current_room(ws)
        code = str(msg.get("room_code", "")).strip().upper()
        player_name = str(msg.get("player_name", "Player"))[:24]

        room = ROOMS.get(code)
        if not room:
            await safe_send(ws, {"type": "error", "message": "Room not found."})
            return
        if room.in_match:
            await safe_send(ws, {"type": "error", "message": "Match already in progress."})
            return
        if len(room.players) >= room.max_players:
            await safe_send(ws, {"type": "error", "message": "Room is full."})
            return

        player_id = room.next_player_id
        room.next_player_id += 1
        room.players[player_id] = {"ws": ws, "name": player_name}
        SESSIONS[ws] = (code, player_id)

        await safe_send(
            ws,
            {
                "type": "room_joined",
                "player_id": player_id,
                "room": room.full_state(),
            },
        )
        await broadcast_room(
            room,
            {
                "type": "player_joined",
                "player_id": player_id,
                "player_name": player_name,
                "room": room.full_state(),
            },
            exclude_ws=ws,
        )
        return

    # 4. Leave room cleanly without dropping server connection
    if msg_type == "leave_room":
        await leave_current_room(ws)
        await safe_send(ws, {"type": "left_room"})
        return

    # Commands below require active room membership
    session = SESSIONS.get(ws)
    if not session:
        return
    code, player_id = session
    room = ROOMS.get(code)
    if not room:
        return

    # 5. Host updates visibility (Public/Private), max_players (2-12), or in_match state
    if msg_type == "update_room" and player_id == 0:
        if "is_public" in msg:
            room.is_public = bool(msg["is_public"])
        if "max_players" in msg:
            min_allowed = max(GLOBAL_MIN_PLAYERS, len(room.players))
            room.max_players = clamp_max_players(msg["max_players"], minimum=min_allowed)
        if "in_match" in msg:
            room.in_match = bool(msg["in_match"])
        await broadcast_room(room, {"type": "room_updated", "room": room.full_state()})
        return

    # 6. Client -> Host gameplay/lobby packet (inputs, character pick, ready state)
    if msg_type == "to_host" and player_id != 0:
        await safe_send(
            room.host_ws,
            {
                "type": "from_client",
                "player_id": player_id,
                "payload": msg.get("payload", {}),
            },
        )
        return

    # 7. Host -> All Clients packet (authoritative game snapshots, match start/end)
    if msg_type == "broadcast" and player_id == 0:
        await broadcast_room(
            room,
            {
                "type": "from_host",
                "payload": msg.get("payload", {}),
            },
            exclude_ws=ws,
        )
        return

    # 8. Host -> Specific Client packet
    if msg_type == "to_player" and player_id == 0:
        target_id = msg.get("target_id")
        target = room.players.get(target_id)
        if target:
            await safe_send(
                target["ws"],
                {
                    "type": "from_host",
                    "payload": msg.get("payload", {}),
                },
            )


async def connection_handler(ws: ServerConnection) -> None:
    try:
        async for raw in ws:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            await handle_message(ws, data)
    except ConnectionClosed:
        pass
    finally:
        await leave_current_room(ws)


def health_check(connection: ServerConnection, request: Any) -> Any:
    # Answer plain HTTP health checks from cloud providers without blocking WebSocket upgrades
    upgrade = request.headers.get("Upgrade", "").lower()
    if request.path in ("/health", "/healthz") or upgrade != "websocket":
        return connection.respond(HTTPStatus.OK, "OK\n")
    return None


async def main() -> None:
    port = int(os.environ.get("PORT", "8765"))
    print(f"Relay server listening on 0.0.0.0:{port}")
    async with serve(
        connection_handler,
        "0.0.0.0",
        port,
        process_request=health_check,
        ping_interval=20,
        ping_timeout=20,
    ) as server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nRelay server stopped.")