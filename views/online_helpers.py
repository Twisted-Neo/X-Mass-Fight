import config
from online_client import OnlineClient

# Changed to your Render URL using wss:// for secure WebSockets
DEFAULT_ONLINE_SERVER_URL = "wss://xmass-fight-server.onrender.com"
ONLINE_TIMEOUT_SECONDS = 6.0
ROOM_REFRESH_INTERVAL = 3.5


def get_online_server_url() -> str:
    return getattr(config, "ONLINE_SERVER_URL", DEFAULT_ONLINE_SERVER_URL)


def ensure_online_client(window, force_reconnect: bool = False) -> OnlineClient:
    client: OnlineClient | None = getattr(window, "online", None)
    if force_reconnect and client is not None:
        client.stop()
        client = None

    if client is None:
        client = OnlineClient(get_online_server_url())
        window.online = client
        client.start()
    elif not client.connected and not (client._thread and client._thread.is_alive()):
        client.start()
    return client


def stop_online_client(window) -> None:
    client: OnlineClient | None = getattr(window, "online", None)
    if client is not None:
        if client.room_code:
            client.leave_room()
        client.stop()
        window.online = None


def normalize_room_players(room: dict) -> list[dict]:
    """Normalize server player structures into sorted [{'player_id': int, 'name': str}]."""
    raw = room.get("players", [])
    result: list[dict] = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                pid = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, dict):
                name = str(v.get("name") or v.get("player_name") or f"Player {pid + 1}")
            else:
                name = str(v)
            result.append({"player_id": pid, "name": name})
    elif isinstance(raw, list):
        for idx, entry in enumerate(raw):
            if isinstance(entry, dict):
                pid = int(entry.get("player_id", entry.get("id", idx)))
                name = str(entry.get("name") or entry.get("player_name") or f"Player {pid + 1}")
                result.append({"player_id": pid, "name": name})
            else:
                result.append({"player_id": idx, "name": str(entry)})
    result.sort(key=lambda p: p["player_id"])
    return result


def room_player_count(room: dict) -> int:
    if "player_count" in room:
        return int(room["player_count"])
    if "num_players" in room:
        return int(room["num_players"])
    players = room.get("players", [])
    if isinstance(players, int):
        return players
    return len(players)


def format_server_error(msg: dict) -> str:
    raw = str(msg.get("message") or msg.get("error") or msg.get("code") or "Connection error").strip()
    low = raw.lower()
    if "not found" in low or "not_found" in low or "invalid_code" in low:
        return "Room not found"
    if "full" in low:
        return "Room is full"
    if "in_match" in low or "in progress" in low or "already started" in low:
        return "Match already in progress"
    if "timeout" in low or "timed out" in low:
        return "Connection timed out"
    return raw


def extract_relay_message(msg: dict) -> tuple[int | None, dict | None]:
    """Extract (sender_id, payload) from relayed to_host / broadcast / to_player events."""
    payload = msg.get("payload")
    if not isinstance(payload, dict):
        return None, None
    sender = msg.get("sender_id", msg.get("from_id", msg.get("player_id")))
    try:
        sender_id = int(sender) if sender is not None else None
    except (TypeError, ValueError):
        sender_id = None
    return sender_id, payload