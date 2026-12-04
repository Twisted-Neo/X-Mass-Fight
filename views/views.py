"""Arcade 3.x Views: TitleView, SettingsView, CharacterSelectView, ControlsView, and FightView."""

import math
import random
import arcade
import time

import config
from assets import get_fighter_animations
from bloom import get_bloom_renderer
from characters import CHARACTER_ROSTER
from online_client import OnlineClient
from config import (
    ATTACK_REACH, BASE_KNOCKBACK_X, BASE_KNOCKBACK_Y, BOTTOM_BLAST_ZONE,
    CAMERA_LERP_SPEED, CAMERA_MAX_ZOOM, CAMERA_MIN_ZOOM,
    CAMERA_PADDING_X, CAMERA_PADDING_Y, CAMERA_Y_BIAS,
    COLOR_GOLD, COLOR_HITBOX_DEBUG, COLOR_HIT_FLASH, COLOR_HUD_BG,
    COLOR_HUD_P1, COLOR_HUD_P2, COLOR_HURTBOX_DEBUG, COLOR_SHIELD, COLOR_SHIELD_RIM,
    COLOR_TEXT, COLOR_TEXT_DIM, EXTREME_LAUNCH_KO_SPEED,
    FIGHTER_HURTBOX_H, FIGHTER_HURTBOX_W,
    GAME_SET_DELAY_FRAMES, HITSTOP_FRAMES, HITSTUN_BASE, HIT_FLASH_FRAMES,
    IMPACT_FREEZE_FRAMES, INVINCIBLE_HIT_FRAMES,
    KNOCKBACK_DAMAGE_SCALE, KO_RESPAWN_DELAY_FRAMES, LAUNCH_SPEED_THRESHOLD,
    MAX_CHARGE_FRAMES, MAX_FRAME_TIME, MAX_STEPS_PER_FRAME, PHYSICS_STEP,
    SIDE_BLAST_ZONE, SIDE_COMBO_KB_MULT, TOP_BLAST_ZONE,
    WINDOW_HEIGHT, WINDOW_WIDTH, PLAYER_COLORS
)
from effects import EffectSystem
from fighter import Fighter
from hud import MatchHUD
from settings import (
    ACTION_SPECS, DISPLAY_MODES, MAX_PRESET_NAME_LEN, SETTINGS,
    get_available_resolutions, key_name,
)
from stage import HolidayStage

PLAY_AREA_MIN_X = 0.0
PLAY_AREA_MAX_X = float(WINDOW_WIDTH)
PLAY_AREA_MIN_Y = 0.0
PLAY_AREA_MAX_Y = float(WINDOW_HEIGHT)

DEFAULT_ONLINE_SERVER_URL = "ws://localhost:8765"
ONLINE_TIMEOUT_SECONDS = 6.0
ROOM_REFRESH_INTERVAL = 3.5


def _get_online_server_url() -> str:
    return getattr(config, "ONLINE_SERVER_URL", DEFAULT_ONLINE_SERVER_URL)

def _ensure_online_client(window, force_reconnect: bool = False) -> OnlineClient:
    client: OnlineClient | None = getattr(window, "online", None)
    if force_reconnect and client is not None:
        client.stop()
        client = None

    if client is None:
        client = OnlineClient(_get_online_server_url())
        window.online = client
        client.start()
    elif not client.connected and not (client._thread and client._thread.is_alive()):
        client.start()
    return client

def _stop_online_client(window) -> None:
    client: OnlineClient | None = getattr(window, "online", None)
    if client is not None:
        if client.room_code:
            client.leave_room()
        client.stop()
        window.online = None

def _normalize_room_players(room: dict) -> list[dict]:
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

def _room_player_count(room: dict) -> int:
    if "player_count" in room:
        return int(room["player_count"])
    if "num_players" in room:
        return int(room["num_players"])
    players = room.get("players", [])
    if isinstance(players, int):
        return players
    return len(players)

def _format_server_error(msg: dict) -> str:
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

def _extract_relay_message(msg: dict) -> tuple[int | None, dict | None]:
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

def _get_roster_preview_texture(char_id: str):
    """Best-effort idle preview texture for lobby character cards."""
    try:
        anims = get_fighter_animations(char_id)
        if isinstance(anims, dict):
            branch = anims.get("RIGHT", anims)
            if isinstance(branch, dict):
                for key in ("IDLE", "idle", "STAND", "RUN"):
                    frames = branch.get(key)
                    if frames:
                        return frames[0]
                for frames in branch.values():
                    if frames:
                        return frames[0]
    except Exception:
        pass
    return None

def _activate_default_camera(window: arcade.Window):
    if hasattr(window, "sync_default_camera"):
        window.sync_default_camera()
    window.default_camera.use()

def _begin_frame(window: arcade.Window):
    if hasattr(window, "begin_scene_capture"):
        window.begin_scene_capture()


def _end_frame(window: arcade.Window):
    if hasattr(window, "end_scene_capture"):
        window.end_scene_capture()


def _draw_stage_with_optional_bloom(window: arcade.Window, stage: HolidayStage):
    """Renders the winter stage backdrop/foreground with Bloom when enabled, preserving letterbox viewport."""
    bloom = get_bloom_renderer(window) if getattr(SETTINGS, "bloom_enabled", True) else None
    if bloom and bloom.available:
        window.default_camera.viewport = arcade.LBWH(0, 0, WINDOW_WIDTH, WINDOW_HEIGHT)
        window.default_camera.projection = arcade.LRBT(
            -WINDOW_WIDTH * 0.5, WINDOW_WIDTH * 0.5,
            -WINDOW_HEIGHT * 0.5, WINDOW_HEIGHT * 0.5,
        )
        window.default_camera.position = (WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.5)
        window.default_camera.use()
        with bloom.capture():
            stage.draw_backdrop()
            stage.draw_foreground()
        _activate_default_camera(window)
        bloom.render()
    else:
        _activate_default_camera(window)
        stage.draw_backdrop()
        stage.draw_foreground()


def _to_virtual(window: arcade.Window, x: float, y: float) -> tuple[float, float]:
    if hasattr(window, "screen_to_virtual"):
        return window.screen_to_virtual(x, y)
    return (
        x * (WINDOW_WIDTH / max(1, window.width)),
        y * (WINDOW_HEIGHT / max(1, window.height)),
    )


def _in_box(vx: float, vy: float, box: tuple[float, float, float, float]) -> bool:
    cx, cy, w, h = box
    return (cx - w * 0.5) <= vx <= (cx + w * 0.5) and (cy - h * 0.5) <= vy <= (cy + h * 0.5)


class TitleView(arcade.View):
    def __init__(self):
        super().__init__()
        self.stage = HolidayStage(include_platforms=False, snow_count=130)
        self.options = ["START BATTLE", "ONLINE MULTIPLAYER", "SETTINGS", "QUIT"]
        self.selected = 0

        self.title_lbl = arcade.Text(
            "X-MASS-FIGHT", WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.72, COLOR_GOLD,
            font_size=84, anchor_x="center", bold=True,
        )
        self.sub_lbl = arcade.Text(
            "HOLIDAY BRAWL - ULTIMATE EDITION", WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.62, COLOR_TEXT,
            font_size=28, anchor_x="center",
        )
        self.hint_lbl = arcade.Text(
            "Mouse or W/S / Up/Down: Navigate   |   Click or Enter / Space: Select",
            WINDOW_WIDTH * 0.5, 52, COLOR_TEXT_DIM, font_size=18, anchor_x="center",
        )
        self.option_boxes: list[tuple[float, float, float, float]] = []
        self.option_lbls: list[arcade.Text] = []
        for i, opt in enumerate(self.options):
            oy = WINDOW_HEIGHT * 0.46 - i * 60.0
            self.option_boxes.append((WINDOW_WIDTH * 0.5, oy + 10.0, 520.0, 50.0))
            self.option_lbls.append(
                arcade.Text(opt, WINDOW_WIDTH * 0.5, oy, COLOR_TEXT_DIM, 30, anchor_x="center")
            )
        self._refresh_menu_labels()

    def on_show_view(self):
        client = getattr(self.window, "online", None)
        if client is not None and client.room_code:
            client.leave_room()

    def _refresh_menu_labels(self):
        for i, lbl in enumerate(self.option_lbls):
            active = i == self.selected
            lbl.text = f"> {self.options[i]} <" if active else self.options[i]
            lbl.color = COLOR_GOLD if active else COLOR_TEXT_DIM
            lbl.bold = active

    def _activate_choice(self):
        choice = self.options[self.selected]
        if choice == "START BATTLE":
            self.window.show_view(CharacterSelectView())
        elif choice == "ONLINE MULTIPLAYER":
            self.window.show_view(OnlineMenuView())
        elif choice == "SETTINGS":
            self.window.show_view(SettingsView())
        else:
            _stop_online_client(self.window)
            arcade.exit()

    def on_update(self, delta_time: float):
        self.stage.update(min(delta_time, MAX_FRAME_TIME))

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)
        self.title_lbl.draw()
        self.sub_lbl.draw()

        bx, by, bw, bh = self.option_boxes[self.selected]
        arcade.draw_rect_filled(arcade.XYWH(bx, by, bw, bh), (255, 215, 75, 26))
        arcade.draw_rect_outline(arcade.XYWH(bx, by, bw, bh), (255, 215, 75, 140), border_width=2)

        for lbl in self.option_lbls:
            lbl.draw()
        self.hint_lbl.draw()
        _end_frame(self.window)

    def on_key_press(self, key: int, modifiers: int):
        if key in (arcade.key.UP, arcade.key.W):
            self.selected = (self.selected - 1) % len(self.options)
            self._refresh_menu_labels()
        elif key in (arcade.key.DOWN, arcade.key.S):
            self.selected = (self.selected + 1) % len(self.options)
            self._refresh_menu_labels()
        elif key in (arcade.key.ENTER, arcade.key.SPACE):
            self._activate_choice()

    def on_mouse_motion(self, x: float, y: float, dx: float, dy: float):
        vx, vy = _to_virtual(self.window, x, y)
        for i, box in enumerate(self.option_boxes):
            if _in_box(vx, vy, box):
                if self.selected != i:
                    self.selected = i
                    self._refresh_menu_labels()
                return

    def on_mouse_press(self, x: float, y: float, button: int, modifiers: int):
        if button != arcade.MOUSE_BUTTON_LEFT:
            return
        vx, vy = _to_virtual(self.window, x, y)
        for i, box in enumerate(self.option_boxes):
            if _in_box(vx, vy, box):
                self.selected = i
                self._refresh_menu_labels()
                self._activate_choice()
                return

class OnlineMenuView(arcade.View):
    """Online multiplayer hub: public room browser, host room, and 5-letter code join."""

    VISIBLE_ROOM_ROWS = 7

    def __init__(self, initial_error: str = "", player_name: str = ""):
        super().__init__()
        self.stage = HolidayStage(include_platforms=False, snow_count=95)
        self.client: OnlineClient | None = None

        self.player_name = player_name.strip() or f"Brawler{random.randint(10, 99)}"
        self.room_name = "Holiday Brawl"
        self.room_code_input = ""
        self.host_max_players = 4
        self.host_is_public = True

        self.active_field: str | None = None  # "player_name" | "room_name" | "room_code"
        self.hovered_key: str | None = None
        self.cursor_blink = 0.0

        self.rooms: list[dict] = []
        self.selected_room_idx: int = -1
        self.scroll_offset: int = 0
        self.refresh_timer: float = 0.0

        self.pending_action: str | None = None  # "connecting" | "creating" | "joining"
        self.pending_timer: float = 0.0
        self.error_msg: str = initial_error
        self.error_timer: float = 6.0 if initial_error else 0.0

        self._build_layout()
        self._build_texts()

    def _build_layout(self):
        w, h = float(WINDOW_WIDTH), float(WINDOW_HEIGHT)
        margin = w * 0.045
        gap = w * 0.025

        # Top bar
        self.top_bar_y = h - 54.0
        self.name_box = (w * 0.56, self.top_bar_y, 240.0, 38.0)
        self.reconnect_box = (w - margin - 72.0, self.top_bar_y, 144.0, 36.0)

        # Two main columns
        content_top = h - 108.0
        content_bottom = 96.0
        content_h = content_top - content_bottom
        content_cy = (content_top + content_bottom) * 0.5

        left_w = (w - margin * 2 - gap) * 0.57
        right_w = (w - margin * 2 - gap) * 0.43
        left_cx = margin + left_w * 0.5
        right_cx = margin + left_w + gap + right_w * 0.5

        self.browser_panel = (left_cx, content_cy, left_w, content_h)
        self.refresh_box = (left_cx + left_w * 0.5 - 78.0, content_top - 30.0, 128.0, 34.0)

        # Room rows inside browser panel
        rows_top = content_top - 78.0
        row_h = 52.0
        row_gap = 8.0
        row_w = left_w - 36.0
        self.room_row_boxes: list[tuple[float, float, float, float]] = []
        self.room_join_boxes: list[tuple[float, float, float, float]] = []
        for i in range(self.VISIBLE_ROOM_ROWS):
            ry = rows_top - i * (row_h + row_gap) - row_h * 0.5
            self.room_row_boxes.append((left_cx, ry, row_w, row_h))
            self.room_join_boxes.append((left_cx + row_w * 0.5 - 52.0, ry, 86.0, 34.0))

        # Right column split: Host Room (top) + Join by Code (bottom)
        host_h = content_h * 0.60
        join_h = content_h - host_h - 18.0
        host_cy = content_top - host_h * 0.5
        join_cy = content_bottom + join_h * 0.5

        self.host_panel = (right_cx, host_cy, right_w, host_h)
        self.join_panel = (right_cx, join_cy, right_w, join_h)

        field_w = right_w - 44.0
        self.room_name_box = (right_cx, content_top - 96.0, field_w, 40.0)

        ctrl_y = content_top - 166.0
        self.max_minus_box = (right_cx - field_w * 0.5 + 24.0, ctrl_y, 40.0, 36.0)
        self.max_plus_box = (right_cx - field_w * 0.5 + 126.0, ctrl_y, 40.0, 36.0)
        self.visibility_box = (right_cx + field_w * 0.5 - 92.0, ctrl_y, 184.0, 38.0)

        self.host_btn_box = (right_cx, host_cy - host_h * 0.5 + 42.0, field_w, 46.0)

        self.code_input_box = (right_cx - 78.0, join_cy - 14.0, field_w - 168.0, 44.0)
        self.code_join_box = (right_cx + field_w * 0.5 - 74.0, join_cy - 14.0, 148.0, 44.0)

        # Footer
        self.back_box = (margin + 78.0, 46.0, 156.0, 42.0)

    def _build_texts(self):
        w = float(WINDOW_WIDTH)
        margin = w * 0.045
        bx, by, bw, bh = self.browser_panel
        hx, hy, hw, hh = self.host_panel
        jx, jy, jw, jh = self.join_panel

        self.title_lbl = arcade.Text(
            "ONLINE MULTIPLAYER", margin, self.top_bar_y, COLOR_GOLD,
            font_size=34, anchor_y="center", bold=True,
        )
        self.name_tag_lbl = arcade.Text(
            "NAME:", self.name_box[0] - self.name_box[2] * 0.5 - 12.0, self.top_bar_y,
            COLOR_TEXT_DIM, font_size=15, anchor_x="right", anchor_y="center", bold=True,
        )
        self.name_val_lbl = arcade.Text(
            "", self.name_box[0] - self.name_box[2] * 0.5 + 12.0, self.top_bar_y,
            COLOR_TEXT, font_size=17, anchor_y="center",
        )
        self.status_lbl = arcade.Text(
            "CONNECTING...", self.reconnect_box[0] - self.reconnect_box[2] * 0.5 - 16.0,
            self.top_bar_y, COLOR_GOLD, font_size=15, anchor_x="right", anchor_y="center", bold=True,
        )
        self.reconnect_lbl = arcade.Text(
            "RECONNECT", self.reconnect_box[0], self.reconnect_box[1],
            COLOR_TEXT, font_size=14, anchor_x="center", anchor_y="center", bold=True,
        )

        # Browser panel texts
        self.browser_title_lbl = arcade.Text(
            "PUBLIC ROOMS", bx - bw * 0.5 + 20.0, by + bh * 0.5 - 30.0,
            COLOR_GOLD, font_size=22, anchor_y="center", bold=True,
        )
        self.refresh_lbl = arcade.Text(
            "REFRESH", self.refresh_box[0], self.refresh_box[1],
            COLOR_TEXT, font_size=15, anchor_x="center", anchor_y="center", bold=True,
        )
        self.empty_rooms_lbl = arcade.Text(
            "No public rooms open yet. Create one on the right!",
            bx, by, COLOR_TEXT_DIM, font_size=17, anchor_x="center", anchor_y="center",
        )
        self.row_name_lbls: list[arcade.Text] = []
        self.row_meta_lbls: list[arcade.Text] = []
        self.row_btn_lbls: list[arcade.Text] = []
        for i in range(self.VISIBLE_ROOM_ROWS):
            rx, ry, rw, _ = self.room_row_boxes[i]
            jbx, jby, _, _ = self.room_join_boxes[i]
            self.row_name_lbls.append(
                arcade.Text("", rx - rw * 0.5 + 14.0, ry + 8.0, COLOR_TEXT, 17, anchor_y="center", bold=True)
            )
            self.row_meta_lbls.append(
                arcade.Text("", rx - rw * 0.5 + 14.0, ry - 12.0, COLOR_TEXT_DIM, 13, anchor_y="center")
            )
            self.row_btn_lbls.append(
                arcade.Text("JOIN", jbx, jby, COLOR_TEXT, 14, anchor_x="center", anchor_y="center", bold=True)
            )

        # Host panel texts
        self.host_title_lbl = arcade.Text(
            "HOST ROOM", hx - hw * 0.5 + 22.0, hy + hh * 0.5 - 30.0,
            COLOR_GOLD, font_size=22, anchor_y="center", bold=True,
        )
        self.room_name_tag_lbl = arcade.Text(
            "ROOM NAME", hx - hw * 0.5 + 22.0, self.room_name_box[1] + 32.0,
            COLOR_TEXT_DIM, font_size=13, anchor_y="center", bold=True,
        )
        self.room_name_val_lbl = arcade.Text(
            "", self.room_name_box[0] - self.room_name_box[2] * 0.5 + 12.0, self.room_name_box[1],
            COLOR_TEXT, font_size=17, anchor_y="center",
        )
        self.max_tag_lbl = arcade.Text(
            "MAX PLAYERS", hx - hw * 0.5 + 22.0, self.max_minus_box[1] + 30.0,
            COLOR_TEXT_DIM, font_size=13, anchor_y="center", bold=True,
        )
        self.max_minus_lbl = arcade.Text(
            "-", self.max_minus_box[0], self.max_minus_box[1],
            COLOR_TEXT, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )
        self.max_val_lbl = arcade.Text(
            "4", (self.max_minus_box[0] + self.max_plus_box[0]) * 0.5, self.max_minus_box[1],
            COLOR_GOLD, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )
        self.max_plus_lbl = arcade.Text(
            "+", self.max_plus_box[0], self.max_plus_box[1],
            COLOR_TEXT, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )
        self.vis_tag_lbl = arcade.Text(
            "VISIBILITY", self.visibility_box[0] - self.visibility_box[2] * 0.5, self.visibility_box[1] + 30.0,
            COLOR_TEXT_DIM, font_size=13, anchor_y="center", bold=True,
        )
        self.vis_val_lbl = arcade.Text(
            "PUBLIC", self.visibility_box[0], self.visibility_box[1],
            COLOR_TEXT, font_size=16, anchor_x="center", anchor_y="center", bold=True,
        )
        self.host_btn_lbl = arcade.Text(
            "CREATE ROOM", self.host_btn_box[0], self.host_btn_box[1],
            (20, 24, 34, 255), font_size=19, anchor_x="center", anchor_y="center", bold=True,
        )

        # Join-by-code panel texts
        self.join_title_lbl = arcade.Text(
            "JOIN BY 5-LETTER CODE", jx - jw * 0.5 + 22.0, jy + jh * 0.5 - 30.0,
            COLOR_GOLD, font_size=20, anchor_y="center", bold=True,
        )
        self.code_val_lbl = arcade.Text(
            "", self.code_input_box[0], self.code_input_box[1],
            COLOR_TEXT, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )
        self.code_join_lbl = arcade.Text(
            "JOIN CODE", self.code_join_box[0], self.code_join_box[1],
            COLOR_TEXT, font_size=16, anchor_x="center", anchor_y="center", bold=True,
        )

        # Footer & toast banner
        self.back_lbl = arcade.Text(
            "BACK (ESC)", self.back_box[0], self.back_box[1],
            COLOR_TEXT, font_size=16, anchor_x="center", anchor_y="center", bold=True,
        )
        self.toast_lbl = arcade.Text(
            "", w * 0.5 + 70.0, 46.0, (255, 110, 110, 255),
            font_size=17, anchor_x="center", anchor_y="center", bold=True,
        )

    def _set_error(self, message: str):
        self.error_msg = message
        self.error_timer = 6.0

    def _start_pending(self, action: str):
        self.pending_action = action
        self.pending_timer = ONLINE_TIMEOUT_SECONDS
        self.error_msg = ""
        self.error_timer = 0.0

    def on_show_view(self):
        self.client = _ensure_online_client(self.window, force_reconnect=False)
        if self.client.connected:
            self.client.request_room_list()
            self.refresh_timer = ROOM_REFRESH_INTERVAL
        else:
            self._start_pending("connecting")

    def _submit_create_room(self):
        if not self.client or not self.client.connected:
            self._set_error("Connection timed out")
            return
        rname = self.room_name.strip() or "Holiday Brawl"
        pname = self.player_name.strip() or "Player"
        self._start_pending("creating")
        self.client.create_room(
            room_name=rname,
            host_name=pname,
            max_players=self.host_max_players,
            is_public=self.host_is_public,
        )

    def _submit_join_code(self, code: str):
        if not self.client or not self.client.connected:
            self._set_error("Connection timed out")
            return
        clean = code.strip().upper()
        if len(clean) != 5:
            self._set_error("Enter a valid 5-letter room code")
            return
        pname = self.player_name.strip() or "Player"
        self._start_pending("joining")
        self.client.join_room(clean, pname)

    def _process_network_events(self):
        if not self.client:
            return
        for msg in self.client.poll_events():
            mtype = msg.get("type")
            if mtype == "connected":
                if self.pending_action == "connecting":
                    self.pending_action = None
                self.error_msg = ""
                self.client.request_room_list()
                self.refresh_timer = ROOM_REFRESH_INTERVAL

            elif mtype == "disconnected":
                self.pending_action = None
                self.rooms = []
                reason = str(msg.get("reason", "")).lower()
                if "timed out" in reason or "timeout" in reason or "refused" in reason:
                    self._set_error("Connection timed out")
                else:
                    self._set_error("Disconnected from server")

            elif mtype == "room_list":
                raw_rooms = msg.get("rooms", [])
                self.rooms = [r for r in raw_rooms if isinstance(r, dict)]
                max_scroll = max(0, len(self.rooms) - self.VISIBLE_ROOM_ROWS)
                self.scroll_offset = min(self.scroll_offset, max_scroll)
                if self.selected_room_idx >= len(self.rooms):
                    self.selected_room_idx = -1

            elif mtype in ("room_created", "room_joined"):
                self.pending_action = None
                room = msg.get("room", {})
                self.window.show_view(OnlineLobbyView(room_data=room, player_name=self.player_name))
                return

            elif mtype == "error":
                self.pending_action = None
                self._set_error(_format_server_error(msg))

    def on_update(self, delta_time: float):
        dt = min(delta_time, MAX_FRAME_TIME)
        self.stage.update(dt)
        self.cursor_blink += dt

        if self.error_timer > 0.0:
            self.error_timer = max(0.0, self.error_timer - dt)
            if self.error_timer == 0.0:
                self.error_msg = ""

        if self.pending_action is not None:
            self.pending_timer -= dt
            if self.pending_timer <= 0.0:
                self.pending_action = None
                self._set_error("Connection timed out")

        if self.client and self.client.connected:
            self.refresh_timer -= dt
            if self.refresh_timer <= 0.0:
                self.client.request_room_list()
                self.refresh_timer = ROOM_REFRESH_INTERVAL

        self._process_network_events()

    def _draw_button(self, box, hovered: bool, primary: bool = False, disabled: bool = False):
        cx, cy, bw, bh = box
        if disabled:
            fill = (34, 40, 56, 175)
            rim = (80, 90, 112, 140)
        elif primary:
            fill = (255, 224, 96, 255) if hovered else (240, 200, 72, 240)
            rim = (255, 248, 190, 255)
        else:
            fill = (54, 72, 108, 235) if hovered else (30, 42, 66, 220)
            rim = COLOR_GOLD if hovered else (115, 142, 188, 175)
        arcade.draw_rect_filled(arcade.XYWH(cx, cy, bw, bh), fill)
        arcade.draw_rect_outline(arcade.XYWH(cx, cy, bw, bh), rim, border_width=2)

    def _draw_input_box(self, box, active: bool):
        cx, cy, bw, bh = box
        fill = (22, 32, 52, 245) if active else (16, 23, 38, 225)
        rim = COLOR_GOLD if active else (95, 120, 162, 175)
        arcade.draw_rect_filled(arcade.XYWH(cx, cy, bw, bh), fill)
        arcade.draw_rect_outline(arcade.XYWH(cx, cy, bw, bh), rim, border_width=2)

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)

        caret = "|" if int(self.cursor_blink * 2.2) % 2 == 0 else ""

        # Top header strip
        arcade.draw_rect_filled(
            arcade.XYWH(WINDOW_WIDTH * 0.5, self.top_bar_y, WINDOW_WIDTH, 66.0),
            (12, 18, 32, 215),
        )
        self.title_lbl.draw()
        self.name_tag_lbl.draw()
        self._draw_input_box(self.name_box, self.active_field == "player_name")
        self.name_val_lbl.text = self.player_name + (caret if self.active_field == "player_name" else "")
        self.name_val_lbl.draw()

        connected = bool(self.client and self.client.connected)
        if connected:
            self.status_lbl.text = "SERVER ONLINE"
            self.status_lbl.color = (110, 235, 145, 255)
        elif self.pending_action == "connecting":
            self.status_lbl.text = "CONNECTING..."
            self.status_lbl.color = COLOR_GOLD
        else:
            self.status_lbl.text = "OFFLINE"
            self.status_lbl.color = (255, 105, 105, 255)
        self.status_lbl.draw()

        self._draw_button(self.reconnect_box, self.hovered_key == "reconnect")
        self.reconnect_lbl.draw()

        # Left panel: Public Room Browser
        for panel in (self.browser_panel, self.host_panel, self.join_panel):
            px, py, pw, ph = panel
            arcade.draw_rect_filled(arcade.XYWH(px, py, pw, ph), (14, 20, 36, 220))
            arcade.draw_rect_outline(arcade.XYWH(px, py, pw, ph), (92, 120, 168, 170), border_width=2)

        self.browser_title_lbl.draw()
        self._draw_button(self.refresh_box, self.hovered_key == "refresh", disabled=not connected)
        self.refresh_lbl.draw()

        if not self.rooms:
            self.empty_rooms_lbl.text = (
                "Connecting to lobby server..." if not connected
                else "No public rooms open yet. Host one on the right!"
            )
            self.empty_rooms_lbl.draw()
        else:
            visible = self.rooms[self.scroll_offset:self.scroll_offset + self.VISIBLE_ROOM_ROWS]
            for i, room in enumerate(visible):
                real_idx = self.scroll_offset + i
                rx, ry, rw, rh = self.room_row_boxes[i]
                count = _room_player_count(room)
                max_p = int(room.get("max_players", 4))
                in_match = bool(room.get("in_match", False))
                full = count >= max_p
                code = str(room.get("room_code") or room.get("code") or "-----")
                rname = str(room.get("room_name") or room.get("name") or "Room")
                host = str(room.get("host_name") or room.get("host") or "Host")

                is_sel = real_idx == self.selected_room_idx or self.hovered_key == f"row_{i}"
                row_fill = (38, 52, 82, 225) if is_sel else (22, 32, 52, 205)
                row_rim = COLOR_GOLD if is_sel else (74, 96, 136, 150)
                arcade.draw_rect_filled(arcade.XYWH(rx, ry, rw, rh), row_fill)
                arcade.draw_rect_outline(arcade.XYWH(rx, ry, rw, rh), row_rim, border_width=1.5)

                self.row_name_lbls[i].text = f"{rname}  [{code}]"
                status_tag = "IN MATCH" if in_match else ("FULL" if full else "OPEN")
                self.row_meta_lbls[i].text = f"Host: {host}   |   Players: {count}/{max_p}   |   {status_tag}"
                self.row_name_lbls[i].draw()
                self.row_meta_lbls[i].draw()

                can_join = connected and not full and not in_match and self.pending_action is None
                self._draw_button(
                    self.room_join_boxes[i],
                    hovered=(self.hovered_key == f"join_{i}" and can_join),
                    primary=can_join,
                    disabled=not can_join,
                )
                self.row_btn_lbls[i].text = "FULL" if full else ("BUSY" if in_match else "JOIN")
                self.row_btn_lbls[i].color = (20, 24, 34, 255) if can_join else COLOR_TEXT_DIM
                self.row_btn_lbls[i].draw()

        # Right Top: Host Room
        self.host_title_lbl.draw()
        self.room_name_tag_lbl.draw()
        self._draw_input_box(self.room_name_box, self.active_field == "room_name")
        self.room_name_val_lbl.text = self.room_name + (caret if self.active_field == "room_name" else "")
        self.room_name_val_lbl.draw()

        self.max_tag_lbl.draw()
        self._draw_button(self.max_minus_box, self.hovered_key == "max_minus", disabled=self.host_max_players <= 2)
        self._draw_button(self.max_plus_box, self.hovered_key == "max_plus", disabled=self.host_max_players >= 4)
        self.max_minus_lbl.draw()
        self.max_val_lbl.text = str(self.host_max_players)
        self.max_val_lbl.draw()
        self.max_plus_lbl.draw()

        self.vis_tag_lbl.draw()
        self._draw_button(self.visibility_box, self.hovered_key == "visibility")
        self.vis_val_lbl.text = "PUBLIC (LISTED)" if self.host_is_public else "PRIVATE (CODE)"
        self.vis_val_lbl.color = (115, 235, 155, 255) if self.host_is_public else COLOR_GOLD
        self.vis_val_lbl.draw()

        can_host = connected and self.pending_action is None
        self._draw_button(self.host_btn_box, self.hovered_key == "host_btn" and can_host, primary=True, disabled=not can_host)
        self.host_btn_lbl.text = "CREATING..." if self.pending_action == "creating" else "HOST ROOM"
        self.host_btn_lbl.color = (20, 24, 34, 255) if can_host else COLOR_TEXT_DIM
        self.host_btn_lbl.draw()

        # Right Bottom: Join by Code
        self.join_title_lbl.draw()
        self._draw_input_box(self.code_input_box, self.active_field == "room_code")
        if self.room_code_input or self.active_field == "room_code":
            self.code_val_lbl.text = self.room_code_input + (caret if self.active_field == "room_code" else "")
            self.code_val_lbl.color = COLOR_GOLD
        else:
            self.code_val_lbl.text = "ABCDE"
            self.code_val_lbl.color = (110, 124, 150, 180)
        self.code_val_lbl.draw()

        can_code_join = connected and len(self.room_code_input) == 5 and self.pending_action is None
        self._draw_button(
            self.code_join_box,
            self.hovered_key == "code_join" and can_code_join,
            primary=can_code_join,
            disabled=not can_code_join,
        )
        self.code_join_lbl.text = "JOINING..." if self.pending_action == "joining" else "JOIN ROOM"
        self.code_join_lbl.color = (20, 24, 34, 255) if can_code_join else COLOR_TEXT_DIM
        self.code_join_lbl.draw()

        # Footer & Error / Status Toast
        self._draw_button(self.back_box, self.hovered_key == "back")
        self.back_lbl.draw()

        if self.error_msg:
            arcade.draw_rect_filled(
                arcade.XYWH(self.toast_lbl.x, self.toast_lbl.y, 560.0, 40.0),
                (95, 22, 32, 235),
            )
            arcade.draw_rect_outline(
                arcade.XYWH(self.toast_lbl.x, self.toast_lbl.y, 560.0, 40.0),
                (255, 110, 110, 230), border_width=2,
            )
            self.toast_lbl.text = self.error_msg
            self.toast_lbl.draw()

        _end_frame(self.window)

    def _hit_test(self, vx: float, vy: float) -> str | None:
        checks = [
            ("reconnect", self.reconnect_box),
            ("refresh", self.refresh_box),
            ("max_minus", self.max_minus_box),
            ("max_plus", self.max_plus_box),
            ("visibility", self.visibility_box),
            ("host_btn", self.host_btn_box),
            ("code_join", self.code_join_box),
            ("back", self.back_box),
        ]
        for key, box in checks:
            if _in_box(vx, vy, box):
                return key
        visible_count = min(self.VISIBLE_ROOM_ROWS, max(0, len(self.rooms) - self.scroll_offset))
        for i in range(visible_count):
            if _in_box(vx, vy, self.room_join_boxes[i]):
                return f"join_{i}"
            if _in_box(vx, vy, self.room_row_boxes[i]):
                return f"row_{i}"
        return None

    def on_mouse_motion(self, x: float, y: float, dx: float, dy: float):
        vx, vy = _to_virtual(self.window, x, y)
        self.hovered_key = self._hit_test(vx, vy)

    def on_mouse_scroll(self, x: int, y: int, scroll_x: int, scroll_y: int):
        max_scroll = max(0, len(self.rooms) - self.VISIBLE_ROOM_ROWS)
        if max_scroll <= 0:
            return
        step = -1 if scroll_y > 0 else 1
        self.scroll_offset = max(0, min(max_scroll, self.scroll_offset + step))

    def on_mouse_press(self, x: float, y: float, button: int, modifiers: int):
        if button != arcade.MOUSE_BUTTON_LEFT:
            return
        vx, vy = _to_virtual(self.window, x, y)

        # Text field focus
        if _in_box(vx, vy, self.name_box):
            self.active_field = "player_name"
            return
        if _in_box(vx, vy, self.room_name_box):
            self.active_field = "room_name"
            return
        if _in_box(vx, vy, self.code_input_box):
            self.active_field = "room_code"
            return
        self.active_field = None

        hit = self._hit_test(vx, vy)
        if hit == "back":
            self.window.show_view(TitleView())
        elif hit == "reconnect":
            self.client = _ensure_online_client(self.window, force_reconnect=True)
            self._start_pending("connecting")
        elif hit == "refresh":
            if self.client and self.client.connected:
                self.client.request_room_list()
                self.refresh_timer = ROOM_REFRESH_INTERVAL
        elif hit == "max_minus":
            self.host_max_players = max(2, self.host_max_players - 1)
        elif hit == "max_plus":
            self.host_max_players = min(4, self.host_max_players + 1)
        elif hit == "visibility":
            self.host_is_public = not self.host_is_public
        elif hit == "host_btn":
            self._submit_create_room()
        elif hit == "code_join":
            self._submit_join_code(self.room_code_input)
        elif hit and hit.startswith("join_"):
            idx = self.scroll_offset + int(hit.split("_")[1])
            if 0 <= idx < len(self.rooms):
                room = self.rooms[idx]
                code = str(room.get("room_code") or room.get("code") or "")
                self._submit_join_code(code)
        elif hit and hit.startswith("row_"):
            idx = self.scroll_offset + int(hit.split("_")[1])
            if 0 <= idx < len(self.rooms):
                self.selected_room_idx = idx
                code = str(self.rooms[idx].get("room_code") or self.rooms[idx].get("code") or "")
                self.room_code_input = code[:5].upper()

    def on_text(self, text: str):
        if not self.active_field or not text:
            return
        ch = text[0]
        if ord(ch) < 32:
            return
        if self.active_field == "player_name":
            if len(self.player_name) < 16:
                self.player_name += ch
        elif self.active_field == "room_name":
            if len(self.room_name) < 22:
                self.room_name += ch
        elif self.active_field == "room_code":
            if ch.isalnum() and len(self.room_code_input) < 5:
                self.room_code_input += ch.upper()

    def on_key_press(self, key: int, modifiers: int):
        if key == arcade.key.ESCAPE:
            if self.active_field is not None:
                self.active_field = None
            else:
                self.window.show_view(TitleView())
            return

        if key == arcade.key.BACKSPACE and self.active_field:
            if self.active_field == "player_name":
                self.player_name = self.player_name[:-1]
            elif self.active_field == "room_name":
                self.room_name = self.room_name[:-1]
            elif self.active_field == "room_code":
                self.room_code_input = self.room_code_input[:-1]
            return

        if key == arcade.key.ENTER:
            if self.active_field == "room_code":
                self._submit_join_code(self.room_code_input)
            elif self.active_field == "room_name":
                self._submit_create_room()
            else:
                self.active_field = None

class SettingsView(arcade.View):
    """Display Mode, Resolution, Bloom, P1/P2 Keybinds, and Named Control Presets View."""

    def __init__(self, return_view: arcade.View | None = None):
        super().__init__()
        self.return_view = return_view
        self.stage = HolidayStage(include_platforms=False, snow_count=95)

        self.num_actions = len(ACTION_SPECS)
        self.row_mode = 0
        self.row_res = 1
        self.row_bloom = 2
        self.row_preset_select = 3
        self.row_preset_actions = 4
        self.row_actions_start = 5
        self.row_reset = self.row_actions_start + self.num_actions
        self.row_back = self.row_reset + 1

        self.selected_row = 0
        self.selected_col = 0        # 0 = P1 column, 1 = P2 column
        self.preset_action_idx = 0   # 0 = Save New, 1 = Delete
        self.listening = False

        # Preset naming modal state
        self.naming_player: int | None = None
        self.naming_text: str = ""
        self.naming_is_default: bool = False
        self.cursor_timer: float = 0.0
        self.modal_hover_btn: int | None = None  # 0 = Save, 1 = Cancel

        self.header = arcade.Text(
            "SETTINGS", WINDOW_WIDTH * 0.5, WINDOW_HEIGHT - 68, COLOR_GOLD,
            font_size=48, anchor_x="center", bold=True,
        )
        self.status_lbl = arcade.Text(
            "Configure graphics, display, and control presets — changes save automatically to settings.json",
            WINDOW_WIDTH * 0.5, WINDOW_HEIGHT - 108, COLOR_TEXT_DIM,
            font_size=16, anchor_x="center",
        )

        # Display & Graphics panel geometry (3 rows: Display Mode, Resolution, Bloom)
        self.disp_box = (WINDOW_WIDTH * 0.5, 862.0, 1560.0, 168.0)
        self.mode_row_box = (WINDOW_WIDTH * 0.5, 890.0, 1520.0, 36.0)
        self.res_row_box = (WINDOW_WIDTH * 0.5, 848.0, 1520.0, 36.0)
        self.bloom_row_box = (WINDOW_WIDTH * 0.5, 806.0, 1520.0, 36.0)

        self.lbl_disp_title = arcade.Text("DISPLAY & GRAPHICS", 210.0, 920.0, COLOR_GOLD, 18, bold=True)
        self.lbl_mode_name = arcade.Text("Display Mode", 240.0, 882.0, COLOR_TEXT, 19)
        self.lbl_mode_val = arcade.Text("", 1680.0, 882.0, COLOR_GOLD, 19, anchor_x="right", bold=True)
        self.lbl_res_name = arcade.Text("Resolution", 240.0, 840.0, COLOR_TEXT, 19)
        self.lbl_res_val = arcade.Text("", 1680.0, 840.0, COLOR_GOLD, 19, anchor_x="right", bold=True)
        self.lbl_bloom_name = arcade.Text("Bloom Glow", 240.0, 798.0, COLOR_TEXT, 19)
        self.lbl_bloom_val = arcade.Text("", 1680.0, 798.0, COLOR_GOLD, 19, anchor_x="right", bold=True)

        # Controls + Presets panels geometry
        self.p1_box = (WINDOW_WIDTH * 0.295, 456.0, 755.0, 608.0)
        self.p2_box = (WINDOW_WIDTH * 0.705, 456.0, 755.0, 608.0)
        self.lbl_p1_head = arcade.Text("PLAYER 1 CONTROLS", self.p1_box[0], 726.0, COLOR_HUD_P1, 22, anchor_x="center", bold=True)
        self.lbl_p2_head = arcade.Text("PLAYER 2 CONTROLS", self.p2_box[0], 726.0, COLOR_HUD_P2, 22, anchor_x="center", bold=True)

        # Preset selector row
        self.preset_select_y = 680.0
        self.p1_preset_row_box = (self.p1_box[0], self.preset_select_y + 6.0, self.p1_box[2] - 44.0, 36.0)
        self.p2_preset_row_box = (self.p2_box[0], self.preset_select_y + 6.0, self.p2_box[2] - 44.0, 36.0)
        self.lbl_p1_preset_tag = arcade.Text("Preset", self.p1_box[0] - 335.0, self.preset_select_y, COLOR_TEXT_DIM, 18, bold=True)
        self.lbl_p1_preset_val = arcade.Text("", self.p1_box[0] + 335.0, self.preset_select_y, COLOR_GOLD, 18, anchor_x="right", bold=True)
        self.lbl_p2_preset_tag = arcade.Text("Preset", self.p2_box[0] - 335.0, self.preset_select_y, COLOR_TEXT_DIM, 18, bold=True)
        self.lbl_p2_preset_val = arcade.Text("", self.p2_box[0] + 335.0, self.preset_select_y, COLOR_GOLD, 18, anchor_x="right", bold=True)

        # Preset save/delete button row
        self.preset_btn_y = 636.0
        self.p1_save_box = (self.p1_box[0] - 115.0, self.preset_btn_y, 220.0, 32.0)
        self.p1_del_box = (self.p1_box[0] + 150.0, self.preset_btn_y, 180.0, 32.0)
        self.p2_save_box = (self.p2_box[0] - 115.0, self.preset_btn_y, 220.0, 32.0)
        self.p2_del_box = (self.p2_box[0] + 150.0, self.preset_btn_y, 180.0, 32.0)

        self.lbl_p1_save = arcade.Text("+ SAVE NEW", self.p1_save_box[0], self.preset_btn_y, COLOR_TEXT, 14, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_p1_del = arcade.Text("DELETE", self.p1_del_box[0], self.preset_btn_y, COLOR_TEXT_DIM, 14, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_p2_save = arcade.Text("+ SAVE NEW", self.p2_save_box[0], self.preset_btn_y, COLOR_TEXT, 14, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_p2_del = arcade.Text("DELETE", self.p2_del_box[0], self.preset_btn_y, COLOR_TEXT_DIM, 14, anchor_x="center", anchor_y="center", bold=True)

        # Action keybind rows
        self.p1_action_lbls: list[arcade.Text] = []
        self.p1_key_lbls: list[arcade.Text] = []
        self.p2_action_lbls: list[arcade.Text] = []
        self.p2_key_lbls: list[arcade.Text] = []

        self.action_start_y = 574.0
        self.action_step_y = 47.0
        for i, (_, act_label) in enumerate(ACTION_SPECS):
            ay = self.action_start_y - i * self.action_step_y
            self.p1_action_lbls.append(arcade.Text(act_label, self.p1_box[0] - 335.0, ay, COLOR_TEXT, 18))
            self.p1_key_lbls.append(arcade.Text("", self.p1_box[0] + 335.0, ay, COLOR_GOLD, 18, anchor_x="right", bold=True))
            self.p2_action_lbls.append(arcade.Text(act_label, self.p2_box[0] - 335.0, ay, COLOR_TEXT, 18))
            self.p2_key_lbls.append(arcade.Text("", self.p2_box[0] + 335.0, ay, COLOR_GOLD, 18, anchor_x="right", bold=True))

        # Bottom action buttons
        self.reset_btn_box = (WINDOW_WIDTH * 0.36, 100.0, 420.0, 48.0)
        self.back_btn_box = (WINDOW_WIDTH * 0.64, 100.0, 420.0, 48.0)
        self.lbl_reset = arcade.Text("RESET TO DEFAULTS", self.reset_btn_box[0], 100.0, COLOR_TEXT, 19, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_back = arcade.Text("SAVE & BACK", self.back_btn_box[0], 100.0, COLOR_TEXT, 19, anchor_x="center", anchor_y="center", bold=True)

        # Modal text-entry geometry & labels
        mx, my = WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.5
        self.modal_box = (mx, my, 760.0, 310.0)
        self.modal_save_box = (mx - 125.0, my - 92.0, 210.0, 44.0)
        self.modal_cancel_box = (mx + 125.0, my - 92.0, 210.0, 44.0)
        self.modal_title = arcade.Text("", mx, my + 102, COLOR_GOLD, 28, anchor_x="center", bold=True)
        self.modal_sub = arcade.Text(
            f"Type a preset name (up to {MAX_PRESET_NAME_LEN} chars) to save current controls:",
            mx, my + 58, COLOR_TEXT_DIM, 17, anchor_x="center",
        )
        self.modal_input_lbl = arcade.Text("", mx, my + 2, (255, 255, 255, 255), 30, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_modal_save = arcade.Text("SAVE PRESET", self.modal_save_box[0], self.modal_save_box[1], COLOR_TEXT, 16, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_modal_cancel = arcade.Text("CANCEL", self.modal_cancel_box[0], self.modal_cancel_box[1], COLOR_TEXT, 16, anchor_x="center", anchor_y="center", bold=True)

        self.footer = arcade.Text(
            "Mouse or Arrows: Navigate  |  Click or Enter: Select / Rebind  |  ESC: Back",
            WINDOW_WIDTH * 0.5, 38.0, COLOR_TEXT_DIM, font_size=16, anchor_x="center",
        )
        self._refresh_labels()

    def _open_save_modal(self, player_num: int):
        self.naming_player = player_num
        self.modal_hover_btn = None
        cur_preset = SETTINGS.p1_preset if player_num == 1 else SETTINGS.p2_preset
        if SETTINGS.is_custom_preset(cur_preset):
            self.naming_text = cur_preset
        else:
            idx = len(SETTINGS.custom_presets) + 1
            self.naming_text = f"P{player_num} Preset {idx}"
        self.naming_is_default = True
        self.cursor_timer = 0.0

    def _confirm_save_modal(self):
        if self.naming_player is None:
            return
        p_num = self.naming_player
        ok, msg = SETTINGS.save_preset(p_num, self.naming_text)
        self.status_lbl.text = msg
        if ok:
            self.naming_player = None
            self.modal_hover_btn = None
            self._refresh_labels()

    def _delete_active_preset(self, player_num: int):
        preset_name = SETTINGS.p1_preset if player_num == 1 else SETTINGS.p2_preset
        _, msg = SETTINGS.delete_preset(preset_name)
        self.status_lbl.text = msg
        self._refresh_labels()

    def _toggle_bloom(self):
        current = bool(getattr(SETTINGS, "bloom_enabled", True))
        SETTINGS.bloom_enabled = not current
        SETTINGS.save()
        self.status_lbl.text = f"Bloom post-processing turned {'ON' if SETTINGS.bloom_enabled else 'OFF'}"
        self._refresh_labels()

    def _refresh_labels(self):
        self.lbl_mode_val.text = f"<  {SETTINGS.display_mode_label()}  >"
        self.lbl_mode_val.color = COLOR_GOLD if self.selected_row == self.row_mode else COLOR_TEXT

        if SETTINGS.display_mode == "borderless":
            scr = getattr(self.window, "screen", None)
            nw = int(scr.width) if scr else WINDOW_WIDTH
            nh = int(scr.height) if scr else WINDOW_HEIGHT
            self.lbl_res_val.text = f"Native ({nw} x {nh})"
            self.lbl_res_val.color = COLOR_TEXT_DIM
        else:
            rw, rh = SETTINGS.resolution
            self.lbl_res_val.text = f"<  {rw} x {rh}  >"
            self.lbl_res_val.color = COLOR_GOLD if self.selected_row == self.row_res else COLOR_TEXT

        bloom_on = bool(getattr(SETTINGS, "bloom_enabled", True))
        self.lbl_bloom_val.text = f"<  {'ON' if bloom_on else 'OFF'}  >"
        self.lbl_bloom_val.color = (
            COLOR_GOLD if self.selected_row == self.row_bloom
            else ((140, 235, 165, 255) if bloom_on else COLOR_TEXT_DIM)
        )

        p1_sel_preset = (self.selected_row == self.row_preset_select and self.selected_col == 0)
        p2_sel_preset = (self.selected_row == self.row_preset_select and self.selected_col == 1)
        self.lbl_p1_preset_val.text = f"<  {SETTINGS.p1_preset}  >"
        self.lbl_p1_preset_val.color = COLOR_GOLD if p1_sel_preset else (130, 225, 255, 255)
        self.lbl_p2_preset_val.text = f"<  {SETTINGS.p2_preset}  >"
        self.lbl_p2_preset_val.color = COLOR_GOLD if p2_sel_preset else (130, 225, 255, 255)

        p1_act_row = (self.selected_row == self.row_preset_actions and self.selected_col == 0)
        p2_act_row = (self.selected_row == self.row_preset_actions and self.selected_col == 1)
        p1_can_del = SETTINGS.is_custom_preset(SETTINGS.p1_preset)
        p2_can_del = SETTINGS.is_custom_preset(SETTINGS.p2_preset)

        self.lbl_p1_save.color = COLOR_GOLD if (p1_act_row and self.preset_action_idx == 0) else COLOR_TEXT
        self.lbl_p1_del.color = (
            (255, 110, 110, 255) if (p1_act_row and self.preset_action_idx == 1 and p1_can_del)
            else ((220, 120, 120, 255) if p1_can_del else (95, 105, 125, 200))
        )

        self.lbl_p2_save.color = COLOR_GOLD if (p2_act_row and self.preset_action_idx == 0) else COLOR_TEXT
        self.lbl_p2_del.color = (
            (255, 110, 110, 255) if (p2_act_row and self.preset_action_idx == 1 and p2_can_del)
            else ((220, 120, 120, 255) if p2_can_del else (95, 105, 125, 200))
        )

        for i, (act_id, _) in enumerate(ACTION_SPECS):
            row_idx = self.row_actions_start + i
            p1_sel = (self.selected_row == row_idx and self.selected_col == 0)
            p2_sel = (self.selected_row == row_idx and self.selected_col == 1)

            if p1_sel and self.listening:
                self.p1_key_lbls[i].text = "[ PRESS ANY KEY... ]"
                self.p1_key_lbls[i].color = (110, 235, 255, 255)
            else:
                self.p1_key_lbls[i].text = f"[ {key_name(SETTINGS.p1_controls[act_id])} ]"
                self.p1_key_lbls[i].color = COLOR_GOLD if p1_sel else COLOR_TEXT

            if p2_sel and self.listening:
                self.p2_key_lbls[i].text = "[ PRESS ANY KEY... ]"
                self.p2_key_lbls[i].color = (110, 235, 255, 255)
            else:
                self.p2_key_lbls[i].text = f"[ {key_name(SETTINGS.p2_controls[act_id])} ]"
                self.p2_key_lbls[i].color = COLOR_GOLD if p2_sel else COLOR_TEXT

        self.lbl_reset.color = COLOR_GOLD if self.selected_row == self.row_reset else COLOR_TEXT
        self.lbl_back.color = COLOR_GOLD if self.selected_row == self.row_back else COLOR_TEXT

    def _cycle_display_mode(self, step: int):
        modes = [m[0] for m in DISPLAY_MODES]
        idx = (modes.index(SETTINGS.display_mode) + step) % len(modes)
        SETTINGS.display_mode = modes[idx]
        SETTINGS.save()
        SETTINGS.apply_display(self.window)
        self.status_lbl.text = f"Display mode set to {SETTINGS.display_mode_label()}"
        self._refresh_labels()

    def _cycle_resolution(self, step: int):
        if SETTINGS.display_mode == "borderless":
            self.status_lbl.text = "Borderless Fullscreen automatically uses your monitor's native resolution."
            return
        res_list = get_available_resolutions(self.window)
        if SETTINGS.resolution not in res_list:
            res_list.append(SETTINGS.resolution)
            res_list.sort(key=lambda r: (r[0], r[1]))
        idx = (res_list.index(SETTINGS.resolution) + step) % len(res_list)
        SETTINGS.resolution = res_list[idx]
        SETTINGS.save()
        SETTINGS.apply_display(self.window)
        rw, rh = SETTINGS.resolution
        self.status_lbl.text = f"Resolution set to {rw} x {rh}"
        self._refresh_labels()

    def _cycle_player_preset(self, player_num: int, step: int):
        chosen = SETTINGS.cycle_preset(player_num, step)
        self.status_lbl.text = f"Player {player_num} loaded preset '{chosen}'"
        self._refresh_labels()

    def _go_back(self):
        SETTINGS.save()
        if self.return_view is not None:
            if hasattr(self.return_view, "hud"):
                self.return_view.hud.refresh_control_labels()
            if hasattr(self.return_view, "_sync_camera_viewports"):
                self.return_view._sync_camera_viewports()
            self.window.show_view(self.return_view)
        else:
            self.window.show_view(TitleView())

    def on_update(self, delta_time: float):
        dt = min(delta_time, MAX_FRAME_TIME)
        self.stage.update(dt)
        if self.naming_player is not None:
            self.cursor_timer += dt

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)

        self.header.draw()
        self.status_lbl.draw()

        dcx, dcy, dcw, dch = self.disp_box
        arcade.draw_rect_filled(arcade.XYWH(dcx, dcy, dcw, dch), COLOR_HUD_BG)
        arcade.draw_rect_outline(
            arcade.XYWH(dcx, dcy, dcw, dch),
            COLOR_GOLD if self.selected_row in (self.row_mode, self.row_res, self.row_bloom) else (75, 90, 120, 255),
            border_width=3,
        )

        for r_idx, r_box in (
            (self.row_mode, self.mode_row_box),
            (self.row_res, self.res_row_box),
            (self.row_bloom, self.bloom_row_box),
        ):
            if self.selected_row == r_idx:
                arcade.draw_rect_filled(arcade.XYWH(r_box[0], r_box[1], r_box[2], r_box[3]), (255, 215, 75, 32))
                arcade.draw_rect_outline(arcade.XYWH(r_box[0], r_box[1], r_box[2], r_box[3]), COLOR_GOLD, border_width=2)

        self.lbl_disp_title.draw()
        self.lbl_mode_name.draw()
        self.lbl_mode_val.draw()
        self.lbl_res_name.draw()
        self.lbl_res_val.draw()
        self.lbl_bloom_name.draw()
        self.lbl_bloom_val.draw()

        for col_idx, (box, accent) in enumerate(((self.p1_box, COLOR_HUD_P1), (self.p2_box, COLOR_HUD_P2))):
            bx, by, bw, bh = box
            active_panel = (self.row_preset_select <= self.selected_row < self.row_reset) and (self.selected_col == col_idx)
            arcade.draw_rect_filled(arcade.XYWH(bx, by, bw, bh), COLOR_HUD_BG)
            arcade.draw_rect_outline(arcade.XYWH(bx, by, bw, bh), COLOR_GOLD if active_panel else accent, border_width=3)

        self.lbl_p1_head.draw()
        self.lbl_p2_head.draw()

        if self.selected_row == self.row_preset_select:
            bx = self.p1_box[0] if self.selected_col == 0 else self.p2_box[0]
            bw = self.p1_box[2] - 44.0
            arcade.draw_rect_filled(arcade.XYWH(bx, self.preset_select_y + 6.0, bw, 36.0), (255, 215, 75, 34))
            arcade.draw_rect_outline(arcade.XYWH(bx, self.preset_select_y + 6.0, bw, 36.0), COLOR_GOLD, border_width=2)

        self.lbl_p1_preset_tag.draw()
        self.lbl_p1_preset_val.draw()
        self.lbl_p2_preset_tag.draw()
        self.lbl_p2_preset_val.draw()

        for col_idx, (save_box, del_box, preset_name) in enumerate((
            (self.p1_save_box, self.p1_del_box, SETTINGS.p1_preset),
            (self.p2_save_box, self.p2_del_box, SETTINGS.p2_preset),
        )):
            is_act_row = (self.selected_row == self.row_preset_actions and self.selected_col == col_idx)
            can_del = SETTINGS.is_custom_preset(preset_name)

            sx, sy, sw, sh = save_box
            s_sel = is_act_row and self.preset_action_idx == 0
            arcade.draw_rect_filled(arcade.XYWH(sx, sy, sw, sh), (42, 56, 48, 235) if s_sel else (24, 30, 48, 220))
            arcade.draw_rect_outline(arcade.XYWH(sx, sy, sw, sh), COLOR_GOLD if s_sel else (85, 135, 105, 220), border_width=2)

            dx, dy, dw, dh = del_box
            d_sel = is_act_row and self.preset_action_idx == 1
            arcade.draw_rect_filled(arcade.XYWH(dx, dy, dw, dh), (62, 30, 34, 235) if d_sel else (24, 30, 48, 220))
            del_rim = (255, 110, 110, 255) if d_sel else ((165, 85, 90, 220) if can_del else (65, 72, 92, 160))
            arcade.draw_rect_outline(arcade.XYWH(dx, dy, dw, dh), del_rim, border_width=2)

        self.lbl_p1_save.draw()
        self.lbl_p1_del.draw()
        self.lbl_p2_save.draw()
        self.lbl_p2_del.draw()

        for box in (self.p1_box, self.p2_box):
            arcade.draw_line(box[0] - box[2] * 0.45, 608.0, box[0] + box[2] * 0.45, 608.0, (80, 95, 130, 180), line_width=1.5)

        for i in range(self.num_actions):
            row_idx = self.row_actions_start + i
            ay = self.action_start_y - i * self.action_step_y + 6.0
            if self.selected_row == row_idx:
                bx = self.p1_box[0] if self.selected_col == 0 else self.p2_box[0]
                bw = self.p1_box[2] - 44.0
                fill_col = (110, 235, 255, 45) if self.listening else (255, 215, 75, 34)
                rim_col = (110, 235, 255, 255) if self.listening else COLOR_GOLD
                arcade.draw_rect_filled(arcade.XYWH(bx, ay, bw, 36.0), fill_col)
                arcade.draw_rect_outline(arcade.XYWH(bx, ay, bw, 36.0), rim_col, border_width=2)

            self.p1_action_lbls[i].draw()
            self.p1_key_lbls[i].draw()
            self.p2_action_lbls[i].draw()
            self.p2_key_lbls[i].draw()

        for row_idx, box, lbl in (
            (self.row_reset, self.reset_btn_box, self.lbl_reset),
            (self.row_back, self.back_btn_box, self.lbl_back),
        ):
            bx, by, bw, bh = box
            selected = self.selected_row == row_idx
            arcade.draw_rect_filled(arcade.XYWH(bx, by, bw, bh), (45, 35, 35, 235) if selected else COLOR_HUD_BG)
            arcade.draw_rect_outline(arcade.XYWH(bx, by, bw, bh), COLOR_GOLD if selected else (90, 105, 135, 255), border_width=3 if selected else 2)
            lbl.draw()

        self.footer.draw()

        if self.naming_player is not None:
            arcade.draw_rect_filled(
                arcade.XYWH(WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.5, WINDOW_WIDTH, WINDOW_HEIGHT),
                (0, 0, 0, 195),
            )
            mx, my, mw, mh = self.modal_box
            accent = COLOR_HUD_P1 if self.naming_player == 1 else COLOR_HUD_P2
            arcade.draw_rect_filled(arcade.XYWH(mx, my, mw, mh), (16, 20, 36, 250))
            arcade.draw_rect_outline(arcade.XYWH(mx, my, mw, mh), accent, border_width=4)

            arcade.draw_rect_filled(arcade.XYWH(mx, my + 2, 560.0, 58.0), (10, 13, 24, 255))
            arcade.draw_rect_outline(arcade.XYWH(mx, my + 2, 560.0, 58.0), COLOR_GOLD, border_width=2.5)

            for btn_idx, box, lbl in (
                (0, self.modal_save_box, self.lbl_modal_save),
                (1, self.modal_cancel_box, self.lbl_modal_cancel),
            ):
                bx, by, bw, bh = box
                hov = self.modal_hover_btn == btn_idx
                fill = (42, 62, 50, 245) if btn_idx == 0 else (58, 32, 36, 245)
                arcade.draw_rect_filled(arcade.XYWH(bx, by, bw, bh), fill if hov else (24, 30, 48, 235))
                arcade.draw_rect_outline(arcade.XYWH(bx, by, bw, bh), COLOR_GOLD if hov else (95, 115, 150, 220), border_width=2.5 if hov else 2)
                lbl.color = COLOR_GOLD if hov else COLOR_TEXT
                lbl.draw()

            self.modal_title.text = f"SAVE PLAYER {self.naming_player} CONTROL PRESET"
            cursor = "|" if int(self.cursor_timer * 2.4) % 2 == 0 else " "
            self.modal_input_lbl.text = f"{self.naming_text}{cursor}"
            self.modal_input_lbl.color = (165, 180, 210, 255) if self.naming_is_default else (255, 255, 255, 255)

            self.modal_title.draw()
            self.modal_sub.draw()
            self.modal_input_lbl.draw()
            _end_frame(self.window)

    def on_text(self, text: str):
        if self.naming_player is None:
            return
        for ch in text:
            if ch.isprintable() and ch not in ("\r", "\n", "\t"):
                if self.naming_is_default:
                    self.naming_text = ""
                    self.naming_is_default = False
                if len(self.naming_text) < MAX_PRESET_NAME_LEN:
                    self.naming_text += ch

    def on_key_press(self, key: int, modifiers: int):
        if self.naming_player is not None:
            if key == arcade.key.ESCAPE:
                self.naming_player = None
                self.modal_hover_btn = None
                self.status_lbl.text = "Save preset cancelled."
            elif key in (arcade.key.ENTER, arcade.key.RETURN):
                self._confirm_save_modal()
            elif key == arcade.key.BACKSPACE:
                self.naming_is_default = False
                self.naming_text = self.naming_text[:-1]
            return

        if self.listening:
            self.listening = False
            if key == arcade.key.ESCAPE:
                self.status_lbl.text = "Rebind cancelled."
            else:
                act_idx = self.selected_row - self.row_actions_start
                act_id, act_label = ACTION_SPECS[act_idx]
                p_num = 1 if self.selected_col == 0 else 2
                msg = SETTINGS.bind_key(p_num, act_id, key)
                self.status_lbl.text = f"P{p_num} {act_label}: {msg}"
            self._refresh_labels()
            return

        if key == arcade.key.ESCAPE:
            self._go_back()
            return

        total_rows = self.row_back + 1
        if key == arcade.key.UP:
            self.selected_row = (self.selected_row - 1) % total_rows
            self._refresh_labels()
        elif key == arcade.key.DOWN:
            self.selected_row = (self.selected_row + 1) % total_rows
            self._refresh_labels()
        elif key == arcade.key.LEFT:
            if self.selected_row == self.row_mode:
                self._cycle_display_mode(-1)
            elif self.selected_row == self.row_res:
                self._cycle_resolution(-1)
            elif self.selected_row == self.row_bloom:
                self._toggle_bloom()
            elif self.selected_row == self.row_preset_select:
                self._cycle_player_preset(1 if self.selected_col == 0 else 2, -1)
            elif self.selected_row == self.row_preset_actions:
                if self.preset_action_idx == 1:
                    self.preset_action_idx = 0
                elif self.selected_col == 1:
                    self.selected_col = 0
                    self.preset_action_idx = 1
                self._refresh_labels()
            elif self.selected_row >= self.row_reset:
                self.selected_row = self.row_reset
                self._refresh_labels()
            else:
                self.selected_col = 0
                self._refresh_labels()
        elif key == arcade.key.RIGHT:
            if self.selected_row == self.row_mode:
                self._cycle_display_mode(1)
            elif self.selected_row == self.row_res:
                self._cycle_resolution(1)
            elif self.selected_row == self.row_bloom:
                self._toggle_bloom()
            elif self.selected_row == self.row_preset_select:
                self._cycle_player_preset(1 if self.selected_col == 0 else 2, 1)
            elif self.selected_row == self.row_preset_actions:
                if self.preset_action_idx == 0:
                    self.preset_action_idx = 1
                elif self.selected_col == 0:
                    self.selected_col = 1
                    self.preset_action_idx = 0
                self._refresh_labels()
            elif self.selected_row >= self.row_reset:
                self.selected_row = self.row_back
                self._refresh_labels()
            else:
                self.selected_col = 1
                self._refresh_labels()
        elif key in (arcade.key.ENTER, arcade.key.SPACE):
            p_num = 1 if self.selected_col == 0 else 2
            if self.selected_row == self.row_mode:
                self._cycle_display_mode(1)
            elif self.selected_row == self.row_res:
                self._cycle_resolution(1)
            elif self.selected_row == self.row_bloom:
                self._toggle_bloom()
            elif self.selected_row == self.row_preset_select:
                self._cycle_player_preset(p_num, 1)
            elif self.selected_row == self.row_preset_actions:
                if self.preset_action_idx == 0:
                    self._open_save_modal(p_num)
                else:
                    self._delete_active_preset(p_num)
            elif self.row_actions_start <= self.selected_row < self.row_reset:
                self.listening = True
                act_label = ACTION_SPECS[self.selected_row - self.row_actions_start][1]
                self.status_lbl.text = f"Press any key for Player {p_num} [{act_label}] (ESC to cancel)..."
                self._refresh_labels()
            elif self.selected_row == self.row_reset:
                SETTINGS.reset_defaults()
                SETTINGS.bloom_enabled = True
                SETTINGS.save()
                SETTINGS.apply_display(self.window)
                self.status_lbl.text = "Display, bloom, and active controls reset to defaults (saved presets kept)."
                self._refresh_labels()
            elif self.selected_row == self.row_back:
                self._go_back()

    def on_mouse_motion(self, x: float, y: float, dx: float, dy: float):
        vx, vy = _to_virtual(self.window, x, y)

        if self.naming_player is not None:
            if _in_box(vx, vy, self.modal_save_box):
                self.modal_hover_btn = 0
            elif _in_box(vx, vy, self.modal_cancel_box):
                self.modal_hover_btn = 1
            else:
                self.modal_hover_btn = None
            return

        if self.listening:
            return

        prev_state = (self.selected_row, self.selected_col, self.preset_action_idx)

        if _in_box(vx, vy, self.mode_row_box):
            self.selected_row = self.row_mode
        elif _in_box(vx, vy, self.res_row_box):
            self.selected_row = self.row_res
        elif _in_box(vx, vy, self.bloom_row_box):
            self.selected_row = self.row_bloom
        elif _in_box(vx, vy, self.p1_preset_row_box):
            self.selected_row = self.row_preset_select
            self.selected_col = 0
        elif _in_box(vx, vy, self.p2_preset_row_box):
            self.selected_row = self.row_preset_select
            self.selected_col = 1
        elif _in_box(vx, vy, self.p1_save_box):
            self.selected_row = self.row_preset_actions
            self.selected_col = 0
            self.preset_action_idx = 0
        elif _in_box(vx, vy, self.p1_del_box):
            self.selected_row = self.row_preset_actions
            self.selected_col = 0
            self.preset_action_idx = 1
        elif _in_box(vx, vy, self.p2_save_box):
            self.selected_row = self.row_preset_actions
            self.selected_col = 1
            self.preset_action_idx = 0
        elif _in_box(vx, vy, self.p2_del_box):
            self.selected_row = self.row_preset_actions
            self.selected_col = 1
            self.preset_action_idx = 1
        elif _in_box(vx, vy, self.reset_btn_box):
            self.selected_row = self.row_reset
        elif _in_box(vx, vy, self.back_btn_box):
            self.selected_row = self.row_back
        else:
            for i in range(self.num_actions):
                ay = self.action_start_y - i * self.action_step_y + 6.0
                if (ay - 18.0) <= vy <= (ay + 18.0):
                    for col_idx, box in enumerate((self.p1_box, self.p2_box)):
                        if (box[0] - box[2] * 0.5) <= vx <= (box[0] + box[2] * 0.5):
                            self.selected_row = self.row_actions_start + i
                            self.selected_col = col_idx
                            break
                    break

        if (self.selected_row, self.selected_col, self.preset_action_idx) != prev_state:
            self._refresh_labels()

    def on_mouse_press(self, x: float, y: float, button: int, modifiers: int):
        vx, vy = _to_virtual(self.window, x, y)

        if self.naming_player is not None:
            if button != arcade.MOUSE_BUTTON_LEFT:
                return
            if _in_box(vx, vy, self.modal_save_box):
                self._confirm_save_modal()
            elif _in_box(vx, vy, self.modal_cancel_box) or not _in_box(vx, vy, self.modal_box):
                self.naming_player = None
                self.modal_hover_btn = None
                self.status_lbl.text = "Save preset cancelled."
            return

        if self.listening:
            self.listening = False
            self.status_lbl.text = "Rebind cancelled."
            self._refresh_labels()
            return

        if button != arcade.MOUSE_BUTTON_LEFT:
            return

        if _in_box(vx, vy, self.mode_row_box):
            self.selected_row = self.row_mode
            step = -1 if (1360.0 <= vx <= 1525.0) else 1
            self._cycle_display_mode(step)
            return

        if _in_box(vx, vy, self.res_row_box):
            self.selected_row = self.row_res
            step = -1 if (1450.0 <= vx <= 1570.0) else 1
            self._cycle_resolution(step)
            return

        if _in_box(vx, vy, self.bloom_row_box):
            self.selected_row = self.row_bloom
            self._toggle_bloom()
            return

        for col_idx, p_box in enumerate((self.p1_preset_row_box, self.p2_preset_row_box)):
            if _in_box(vx, vy, p_box):
                self.selected_row = self.row_preset_select
                self.selected_col = col_idx
                step = -1 if vx < (p_box[0] + 150.0) else 1
                self._cycle_player_preset(col_idx + 1, step)
                return

        for col_idx, (save_box, del_box) in enumerate((
            (self.p1_save_box, self.p1_del_box),
            (self.p2_save_box, self.p2_del_box),
        )):
            if _in_box(vx, vy, save_box):
                self.selected_row = self.row_preset_actions
                self.selected_col = col_idx
                self.preset_action_idx = 0
                self._refresh_labels()
                self._open_save_modal(col_idx + 1)
                return

            if _in_box(vx, vy, del_box):
                self.selected_row = self.row_preset_actions
                self.selected_col = col_idx
                self.preset_action_idx = 1
                self._delete_active_preset(col_idx + 1)
                return

        for i in range(self.num_actions):
            ay = self.action_start_y - i * self.action_step_y + 6.0
            if (ay - 18.0) <= vy <= (ay + 18.0):
                for col_idx, box in enumerate((self.p1_box, self.p2_box)):
                    if (box[0] - box[2] * 0.5) <= vx <= (box[0] + box[2] * 0.5):
                        self.selected_row = self.row_actions_start + i
                        self.selected_col = col_idx
                        self.listening = True
                        self.status_lbl.text = f"Press any key for Player {col_idx + 1} [{ACTION_SPECS[i][1]}] (ESC to cancel)..."
                        self._refresh_labels()
                        return

        if _in_box(vx, vy, self.reset_btn_box):
            self.selected_row = self.row_reset
            SETTINGS.reset_defaults()
            SETTINGS.bloom_enabled = True
            SETTINGS.save()
            SETTINGS.apply_display(self.window)
            self.status_lbl.text = "Display, bloom, and active controls reset to defaults (saved presets kept)."
            self._refresh_labels()
            return

        if _in_box(vx, vy, self.back_btn_box):
            self.selected_row = self.row_back
            self._go_back()


class CharacterSelectView(arcade.View):
    """2-Player Smash-style character selection screen with full mouse and keyboard support."""

    def __init__(self, p1_index: int = 0, p2_index: int = 1):
        super().__init__()
        self.stage = HolidayStage(include_platforms=False, snow_count=110)
        self.roster = CHARACTER_ROSTER
        self.count = len(self.roster)

        self.p1_idx = p1_index % self.count
        self.p2_idx = p2_index % self.count
        self.p1_ready = False
        self.p2_ready = False
        self.launch_countdown = -1.0

        self.hovered_card: int | None = None
        self.hovered_element: str | None = None

        self.back_btn_box = (135.0, WINDOW_HEIGHT - 62.0, 200.0, 44.0)
        self.lbl_back_btn = arcade.Text(
            "< MAIN MENU", self.back_btn_box[0], self.back_btn_box[1], COLOR_TEXT,
            font_size=16, anchor_x="center", anchor_y="center", bold=True,
        )

        self.header = arcade.Text(
            "CHOOSE YOUR FIGHTER", WINDOW_WIDTH * 0.5, WINDOW_HEIGHT - 95, COLOR_GOLD,
            font_size=54, anchor_x="center", bold=True,
        )
        self.sub_header = arcade.Text(
            "All fighters share the exact same character hurtbox — each wields unique weapon hitboxes!",
            WINDOW_WIDTH * 0.5, WINDOW_HEIGHT - 142, COLOR_TEXT_DIM,
            font_size=18, anchor_x="center",
        )

        card_w = min(310.0, (WINDOW_WIDTH - 240.0) / max(1, self.count) - 28.0)
        card_h = 250.0
        total_w = self.count * card_w + (self.count - 1) * 28.0
        start_x = (WINDOW_WIDTH - total_w) * 0.5 + card_w * 0.5
        card_y = WINDOW_HEIGHT * 0.65

        self.card_boxes = []
        self.card_name_lbls = []
        self.card_weapon_lbls = []
        self.roster_sprites = arcade.SpriteList()
        self.roster_anims = []
        self.anim_timer = 0.0
        self.anim_frame = 0

        for i, spec in enumerate(self.roster):
            cx = start_x + i * (card_w + 28.0)
            self.card_boxes.append((cx, card_y, card_w, card_h))

            anims = get_fighter_animations(spec.char_id)["RIGHT"]["IDLE"]
            self.roster_anims.append(anims)
            sp = arcade.Sprite(anims[0])
            sp.scale = (spec.visual_height * 1.45) / max(1, anims[0].height)
            sp.center_x = cx
            sp.bottom = card_y - 36.0
            self.roster_sprites.append(sp)

            self.card_name_lbls.append(
                arcade.Text(spec.display_name, cx, card_y - 78.0, COLOR_TEXT, 22, anchor_x="center", bold=True)
            )
            self.card_weapon_lbls.append(
                arcade.Text(spec.weapon_name, cx, card_y - 104.0, COLOR_GOLD, 14, anchor_x="center")
            )

        panel_w, panel_h = 760.0, 290.0
        panel_y = 235.0
        self.p1_panel = (WINDOW_WIDTH * 0.28, panel_y, panel_w, panel_h)
        self.p2_panel = (WINDOW_WIDTH * 0.72, panel_y, panel_w, panel_h)

        self.p1_ready_box = (self.p1_panel[0] + panel_w * 0.5 - 125.0, panel_y + panel_h * 0.5 - 28.0, 196.0, 34.0)
        self.p2_ready_box = (self.p2_panel[0] + panel_w * 0.5 - 125.0, panel_y + panel_h * 0.5 - 28.0, 196.0, 34.0)
        self.p1_preset_box = (self.p1_panel[0], panel_y - panel_h * 0.5 + 53.0, panel_w - 48.0, 28.0)
        self.p2_preset_box = (self.p2_panel[0], panel_y - panel_h * 0.5 + 53.0, panel_w - 48.0, 28.0)
        self.p1_ped_box = (self.p1_panel[0] - panel_w * 0.5 + 95.0, panel_y + 6.0, 132.0, 156.0)
        self.p2_ped_box = (self.p2_panel[0] - panel_w * 0.5 + 95.0, panel_y + 6.0, 132.0, 156.0)

        self.p1_preview = arcade.SpriteList()
        self.p2_preview = arcade.SpriteList()
        self.p1_sp = arcade.Sprite(self.roster_anims[self.p1_idx][0])
        self.p2_sp = arcade.Sprite(get_fighter_animations(self.roster[self.p2_idx].char_id)["LEFT"]["IDLE"][0])
        self.p1_preview.append(self.p1_sp)
        self.p2_preview.append(self.p2_sp)

        self.p1_texts = self._create_panel_texts(self.p1_panel, self.p1_ready_box, "PLAYER 1", COLOR_HUD_P1)
        self.p2_texts = self._create_panel_texts(self.p2_panel, self.p2_ready_box, "PLAYER 2", COLOR_HUD_P2)
        self._refresh_panel_control_hints()

        self.p1_badge_lbl = arcade.Text("P1", 0, 0, (255, 255, 255, 255), 13, anchor_x="center", anchor_y="center", bold=True)
        self.p2_badge_lbl = arcade.Text("P2", 0, 0, (15, 20, 30, 255), 13, anchor_x="center", anchor_y="center", bold=True)

        self.ready_btn_box = (WINDOW_WIDTH * 0.5, 455.0, 560.0, 48.0)
        self.ready_banner = arcade.Text(
            "CLICK HERE OR PRESS ENTER TO START BATTLE!",
            WINDOW_WIDTH * 0.5, 455.0, COLOR_GOLD, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )
        self.footer = arcade.Text(
            "Left-Click Card: P1  |  Right-Click Card: P2  |  Click LOCK IN to ready up  |  Click Preset bar to switch controls",
            WINDOW_WIDTH * 0.5, 42, COLOR_TEXT_DIM, font_size=16, anchor_x="center",
        )

    def _create_panel_texts(self, box: tuple, ready_box: tuple, player_label: str, accent: tuple) -> dict:
        cx, cy, w, h = box
        left = cx - w * 0.5 + 28.0
        top = cy + h * 0.5 - 32.0
        return {
            "header": arcade.Text(player_label, left, top, accent, 20, bold=True),
            "status": arcade.Text("LOCK IN", ready_box[0], ready_box[1], COLOR_TEXT, 14, anchor_x="center", anchor_y="center", bold=True),
            "char": arcade.Text("", left + 155.0, top - 40.0, COLOR_TEXT, 28, bold=True),
            "title": arcade.Text("", left + 155.0, top - 66.0, COLOR_GOLD, 15),
            "desc": arcade.Text("", left + 155.0, top - 104.0, COLOR_TEXT_DIM, 13, multiline=True, width=int(w - 210)),
            "stats": arcade.Text("", left + 155.0, top - 154.0, COLOR_TEXT, 14, bold=True),
            "preset": arcade.Text("", cx, cy - h * 0.5 + 48.0, (130, 225, 255, 255), 14, anchor_x="center", bold=True),
            "hint": arcade.Text("", cx, cy - h * 0.5 + 18.0, COLOR_TEXT_DIM, 13, anchor_x="center"),
        }

    def _refresh_panel_control_hints(self):
        c1 = SETTINGS.p1_controls
        c2 = SETTINGS.p2_controls
        self.p1_texts["preset"].text = f"Control Preset: < {SETTINGS.p1_preset} >  [{key_name(c1['heavy'])}: Switch]"
        self.p2_texts["preset"].text = f"Control Preset: < {SETTINGS.p2_preset} >  [{key_name(c2['heavy'])}: Switch]"
        self.p1_texts["hint"].text = (
            f"{key_name(c1['left'])}/{key_name(c1['right'])}: Select  |  "
            f"{key_name(c1['attack'])} / {key_name(c1['jump'])}: Lock In  |  {key_name(c1['shield'])}: Back"
        )
        self.p2_texts["hint"].text = (
            f"{key_name(c2['left'])}/{key_name(c2['right'])}: Select  |  "
            f"{key_name(c2['attack'])} / {key_name(c2['jump'])}: Lock In  |  {key_name(c2['shield'])}: Back"
        )

    def on_update(self, delta_time: float):
        dt = min(delta_time, MAX_FRAME_TIME)
        self.stage.update(dt)

        self.anim_timer += dt
        if self.anim_timer >= 0.10:
            self.anim_timer -= 0.10
            self.anim_frame += 1

        for i, sp in enumerate(self.roster_sprites):
            frames = self.roster_anims[i]
            sp.texture = frames[self.anim_frame % len(frames)]

        if self.p1_ready and self.p2_ready:
            if self.launch_countdown < 0:
                self.launch_countdown = 0.85
            else:
                self.launch_countdown -= dt
                if self.launch_countdown <= 0:
                    self._start_match()
        else:
            self.launch_countdown = -1.0

    def _start_match(self):
        p1_id = self.roster[self.p1_idx].char_id
        p2_id = self.roster[self.p2_idx].char_id
        self.window.show_view(FightView(p1_char_id=p1_id, p2_char_id=p2_id))

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)

        # Top-left Back button
        bx, by, bw, bh = self.back_btn_box
        back_hov = self.hovered_element == "back"
        arcade.draw_rect_filled(arcade.XYWH(bx, by, bw, bh), (42, 48, 76, 235) if back_hov else COLOR_HUD_BG)
        arcade.draw_rect_outline(arcade.XYWH(bx, by, bw, bh), COLOR_GOLD if back_hov else (95, 115, 155, 220), border_width=2.5 if back_hov else 2)
        self.lbl_back_btn.color = COLOR_GOLD if back_hov else COLOR_TEXT
        self.lbl_back_btn.draw()

        self.header.draw()
        self.sub_header.draw()

        for i, (cx, cy, cw, ch) in enumerate(self.card_boxes):
            is_hov = self.hovered_card == i
            arcade.draw_rect_filled(arcade.XYWH(cx, cy, cw, ch), (28, 34, 58, 235) if is_hov else COLOR_HUD_BG)
            arcade.draw_rect_outline(
                arcade.XYWH(cx, cy, cw, ch),
                (200, 215, 245, 255) if is_hov else (75, 90, 120, 255),
                border_width=3 if is_hov else 2,
            )

            p1_on = i == self.p1_idx
            p2_on = i == self.p2_idx
            if p1_on and p2_on:
                arcade.draw_rect_outline(arcade.XYWH(cx, cy, cw + 8, ch + 8), COLOR_HUD_P1, border_width=4)
                arcade.draw_rect_outline(arcade.XYWH(cx, cy, cw + 16, ch + 16), COLOR_HUD_P2, border_width=3)
            elif p1_on:
                arcade.draw_rect_outline(arcade.XYWH(cx, cy, cw + 8, ch + 8), COLOR_HUD_P1, border_width=4)
            elif p2_on:
                arcade.draw_rect_outline(arcade.XYWH(cx, cy, cw + 8, ch + 8), COLOR_HUD_P2, border_width=4)

            if p1_on:
                tag_x = cx - (34 if p2_on else 0)
                arcade.draw_rect_filled(arcade.XYWH(tag_x, cy + ch * 0.5 + 16, 56, 24), COLOR_HUD_P1)
                self.p1_badge_lbl.x = tag_x
                self.p1_badge_lbl.y = cy + ch * 0.5 + 16
                self.p1_badge_lbl.draw()
            if p2_on:
                tag_x = cx + (34 if p1_on else 0)
                arcade.draw_rect_filled(arcade.XYWH(tag_x, cy + ch * 0.5 + 16, 56, 24), COLOR_HUD_P2)
                self.p2_badge_lbl.x = tag_x
                self.p2_badge_lbl.y = cy + ch * 0.5 + 16
                self.p2_badge_lbl.draw()

            self.card_name_lbls[i].draw()
            self.card_weapon_lbls[i].draw()

        try:
            self.roster_sprites.draw(pixelated=True)
        except TypeError:
            self.roster_sprites.draw()

        is_mirror = self.p1_idx == self.p2_idx
        self._draw_player_panel(
            self.p1_panel, self.p1_ready_box, self.p1_preset_box, self.p1_ped_box,
            self.roster[self.p1_idx], self.p1_ready,
            COLOR_HUD_P1, self.p1_texts, self.p1_sp, self.p1_preview,
            facing="RIGHT", tint_preview=is_mirror, player_num=1,
        )
        self._draw_player_panel(
            self.p2_panel, self.p2_ready_box, self.p2_preset_box, self.p2_ped_box,
            self.roster[self.p2_idx], self.p2_ready,
            COLOR_HUD_P2, self.p2_texts, self.p2_sp, self.p2_preview,
            facing="LEFT", tint_preview=is_mirror, player_num=2,
        )

        if self.p1_ready and self.p2_ready:
            rx, ry, rw, rh = self.ready_btn_box
            start_hov = self.hovered_element == "start"
            arcade.draw_rect_filled(arcade.XYWH(rx, ry, rw, rh), (55, 68, 45, 245) if start_hov else (32, 42, 34, 235))
            arcade.draw_rect_outline(arcade.XYWH(rx, ry, rw, rh), COLOR_GOLD, border_width=3.5 if start_hov else 2.5)
            self.ready_banner.draw()

        self.footer.draw()
        _end_frame(self.window)

    def _draw_player_panel(
        self, box, ready_box, preset_box, ped_box,
        spec, is_ready, accent, texts, sp, sp_list,
        facing: str, tint_preview: bool = False, player_num: int = 1,
    ):
        cx, cy, w, h = box
        arcade.draw_rect_filled(arcade.XYWH(cx, cy, w, h), COLOR_HUD_BG)
        arcade.draw_rect_outline(arcade.XYWH(cx, cy, w, h), COLOR_GOLD if is_ready else accent, border_width=4)

        ped_x, ped_y, ped_w, ped_h = ped_box
        ped_hov = self.hovered_element == f"p{player_num}_ped"
        arcade.draw_rect_filled(arcade.XYWH(ped_x, ped_y, ped_w, ped_h), (30, 38, 64, 235) if ped_hov else (22, 27, 46, 220))
        arcade.draw_rect_outline(arcade.XYWH(ped_x, ped_y, ped_w, ped_h), COLOR_GOLD if ped_hov else accent, border_width=2)

        rbx, rby, rbw, rbh = ready_box
        ready_hov = self.hovered_element == f"p{player_num}_ready"
        r_fill = (55, 68, 44, 240) if is_ready else ((42, 50, 78, 240) if ready_hov else (24, 30, 48, 230))
        r_rim = COLOR_GOLD if (is_ready or ready_hov) else accent
        arcade.draw_rect_filled(arcade.XYWH(rbx, rby, rbw, rbh), r_fill)
        arcade.draw_rect_outline(arcade.XYWH(rbx, rby, rbw, rbh), r_rim, border_width=2.5 if ready_hov else 2)

        px, py, pw, ph = preset_box
        preset_hov = self.hovered_element == f"p{player_num}_preset"
        arcade.draw_rect_filled(arcade.XYWH(px, py, pw, ph), (32, 42, 68, 235) if preset_hov else (20, 26, 44, 220))
        arcade.draw_rect_outline(arcade.XYWH(px, py, pw, ph), COLOR_GOLD if preset_hov else (95, 145, 195, 180), border_width=2 if preset_hov else 1.5)

        frames = get_fighter_animations(spec.char_id)[facing]["IDLE"]
        tex = frames[self.anim_frame % len(frames)]
        sp.texture = tex
        sp.color = accent if tint_preview else (255, 255, 255, 255)
        sp.scale = (spec.visual_height * 1.48) / max(1, tex.height)
        sp.center_x = ped_x
        sp.bottom = ped_y - 62.0
        try:
            sp_list.draw(pixelated=True)
        except TypeError:
            sp_list.draw()

        texts["status"].text = "READY! (UNDO)" if is_ready else "LOCK IN"
        texts["status"].color = COLOR_GOLD if (is_ready or ready_hov) else COLOR_TEXT
        texts["char"].text = spec.display_name
        texts["title"].text = f"{spec.title}  •  {spec.weapon_name}"
        texts["desc"].text = spec.summary

        def _bars(val: int) -> str:
            return "\u25a0" * val + "\u25a1" * (5 - val)

        texts["stats"].text = (
            f"REACH {_bars(spec.reach_rating)}    "
            f"POWER {_bars(spec.power_rating)}    "
            f"SPEED {_bars(spec.speed_rating)}"
        )

        for lbl in texts.values():
            lbl.draw()

    def on_key_press(self, key: int, modifiers: int):
        if key == arcade.key.ESCAPE:
            self.window.show_view(TitleView())
            return

        c1 = SETTINGS.p1_controls
        c2 = SETTINGS.p2_controls

        if not self.p1_ready:
            if key in (c1["left"], c1["up"]):
                self.p1_idx = (self.p1_idx - 1) % self.count
            elif key in (c1["right"], c1["down"]):
                self.p1_idx = (self.p1_idx + 1) % self.count
            elif key == c1["heavy"]:
                SETTINGS.cycle_preset(1, 1)
                self._refresh_panel_control_hints()
            elif key in (c1["attack"], c1["jump"]):
                self.p1_ready = True
        else:
            if key == c1["shield"]:
                self.p1_ready = False

        if not self.p2_ready:
            if key in (c2["left"], c2["up"]):
                self.p2_idx = (self.p2_idx - 1) % self.count
            elif key in (c2["right"], c2["down"]):
                self.p2_idx = (self.p2_idx + 1) % self.count
            elif key == c2["heavy"]:
                SETTINGS.cycle_preset(2, 1)
                self._refresh_panel_control_hints()
            elif key in (c2["attack"], c2["jump"]):
                self.p2_ready = True
        else:
            if key == c2["shield"]:
                self.p2_ready = False

        if key == arcade.key.ENTER:
            if self.p1_ready and self.p2_ready:
                self._start_match()
            elif not self.p1_ready:
                self.p1_ready = True
            elif not self.p2_ready:
                self.p2_ready = True

    def on_mouse_motion(self, x: float, y: float, dx: float, dy: float):
        vx, vy = _to_virtual(self.window, x, y)

        self.hovered_card = None
        for i, box in enumerate(self.card_boxes):
            if _in_box(vx, vy, box):
                self.hovered_card = i
                break

        self.hovered_element = None
        if _in_box(vx, vy, self.back_btn_box):
            self.hovered_element = "back"
        elif self.p1_ready and self.p2_ready and _in_box(vx, vy, self.ready_btn_box):
            self.hovered_element = "start"
        elif _in_box(vx, vy, self.p1_ready_box):
            self.hovered_element = "p1_ready"
        elif _in_box(vx, vy, self.p2_ready_box):
            self.hovered_element = "p2_ready"
        elif _in_box(vx, vy, self.p1_preset_box):
            self.hovered_element = "p1_preset"
        elif _in_box(vx, vy, self.p2_preset_box):
            self.hovered_element = "p2_preset"
        elif _in_box(vx, vy, self.p1_ped_box):
            self.hovered_element = "p1_ped"
        elif _in_box(vx, vy, self.p2_ped_box):
            self.hovered_element = "p2_ped"

    def on_mouse_press(self, x: float, y: float, button: int, modifiers: int):
        vx, vy = _to_virtual(self.window, x, y)

        if button == arcade.MOUSE_BUTTON_RIGHT:
            for i, box in enumerate(self.card_boxes):
                if _in_box(vx, vy, box) and not self.p2_ready:
                    self.p2_idx = i
                    return
            return

        if button != arcade.MOUSE_BUTTON_LEFT:
            return

        if _in_box(vx, vy, self.back_btn_box):
            self.window.show_view(TitleView())
            return

        if self.p1_ready and self.p2_ready and _in_box(vx, vy, self.ready_btn_box):
            self._start_match()
            return

        for i, box in enumerate(self.card_boxes):
            if _in_box(vx, vy, box):
                if not self.p1_ready:
                    self.p1_idx = i
                elif not self.p2_ready:
                    self.p2_idx = i
                return

        if _in_box(vx, vy, self.p1_ready_box):
            self.p1_ready = not self.p1_ready
            return

        if _in_box(vx, vy, self.p2_ready_box):
            self.p2_ready = not self.p2_ready
            return

        if _in_box(vx, vy, self.p1_ped_box) and not self.p1_ready:
            self.p1_idx = (self.p1_idx + 1) % self.count
            return

        if _in_box(vx, vy, self.p2_ped_box) and not self.p2_ready:
            self.p2_idx = (self.p2_idx + 1) % self.count
            return

        for p_num, p_box, is_ready in (
            (1, self.p1_preset_box, self.p1_ready),
            (2, self.p2_preset_box, self.p2_ready),
        ):
            if not is_ready and _in_box(vx, vy, p_box):
                step = -1 if vx < p_box[0] else 1
                SETTINGS.cycle_preset(p_num, step)
                self._refresh_panel_control_hints()
                return

class OnlineLobbyView(arcade.View):
    """Pre-match online room lobby with live Public/Private toggle, fighter picks, and ready state."""

    def __init__(self, room_data: dict, player_name: str = ""):
        super().__init__()
        self.stage = HolidayStage(include_platforms=False, snow_count=95)
        self.client: OnlineClient | None = None
        self.player_name = player_name

        self.room_code: str = ""
        self.room_name: str = "Holiday Brawl"
        self.is_public: bool = True
        self.max_players: int = 4
        self.players: list[dict] = []

        # player_id -> {"char_idx": int, "ready": bool}
        self.slot_state: dict[int, dict] = {}
        self.hovered_key: str | None = None
        self.notice_msg: str = ""
        self.notice_timer: float = 0.0

        self._apply_room_snapshot(room_data)
        self._build_layout()
        self._build_texts()

    @property
    def is_host(self) -> bool:
        return bool(self.client and self.client.is_host)

    @property
    def local_pid(self) -> int:
        if self.client and self.client.player_id is not None:
            return self.client.player_id
        return 0

    def _apply_room_snapshot(self, room: dict):
        if not isinstance(room, dict):
            return
        self.room_code = str(room.get("room_code") or room.get("code") or self.room_code or "-----")
        self.room_name = str(room.get("room_name") or room.get("name") or self.room_name)
        if "is_public" in room:
            self.is_public = bool(room["is_public"])
        if "max_players" in room:
            self.max_players = max(2, min(4, int(room["max_players"])))
        if "players" in room:
            self.players = _normalize_room_players(room)

        active_ids = {p["player_id"] for p in self.players}
        for idx, p in enumerate(self.players):
            pid = p["player_id"]
            if pid not in self.slot_state:
                self.slot_state[pid] = {
                    "char_idx": idx % len(CHARACTER_ROSTER),
                    "ready": False,
                }
        for stale_id in list(self.slot_state.keys()):
            if stale_id not in active_ids:
                del self.slot_state[stale_id]

    def _build_layout(self):
        w, h = float(WINDOW_WIDTH), float(WINDOW_HEIGHT)
        margin = w * 0.045

        self.header_y = h - 58.0
        self.vis_toggle_box = (w - margin - 260.0, self.header_y, 200.0, 38.0)
        self.max_minus_box = (w - margin - 118.0, self.header_y, 36.0, 36.0)
        self.max_plus_box = (w - margin - 22.0, self.header_y, 36.0, 36.0)

        # 4 fighter slot cards across the middle
        card_gap = 20.0
        total_w = w - margin * 2
        card_w = (total_w - card_gap * 3) / 4.0
        card_h = h * 0.56
        card_cy = h * 0.49

        self.card_boxes: list[tuple[float, float, float, float]] = []
        self.prev_char_boxes: list[tuple[float, float, float, float]] = []
        self.next_char_boxes: list[tuple[float, float, float, float]] = []
        for i in range(4):
            cx = margin + card_w * 0.5 + i * (card_w + card_gap)
            self.card_boxes.append((cx, card_cy, card_w, card_h))
            btn_y = card_cy - card_h * 0.5 + 82.0
            self.prev_char_boxes.append((cx - card_w * 0.34, btn_y, 38.0, 36.0))
            self.next_char_boxes.append((cx + card_w * 0.34, btn_y, 38.0, 36.0))

        # Bottom action bar
        bar_y = 62.0
        self.leave_box = (margin + 92.0, bar_y, 184.0, 46.0)
        self.ready_box = (w * 0.5, bar_y, 220.0, 48.0)
        self.start_box = (w - margin - 125.0, bar_y, 250.0, 50.0)

    def _build_texts(self):
        w = float(WINDOW_WIDTH)
        margin = w * 0.045

        self.room_title_lbl = arcade.Text(
            "", margin, self.header_y + 12.0, COLOR_GOLD, font_size=26, anchor_y="center", bold=True,
        )
        self.code_lbl = arcade.Text(
            "", margin, self.header_y - 16.0, COLOR_TEXT, font_size=17, anchor_y="center", bold=True,
        )
        self.vis_lbl = arcade.Text(
            "", self.vis_toggle_box[0], self.vis_toggle_box[1],
            COLOR_TEXT, font_size=15, anchor_x="center", anchor_y="center", bold=True,
        )
        self.max_minus_lbl = arcade.Text(
            "-", self.max_minus_box[0], self.max_minus_box[1],
            COLOR_TEXT, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )
        self.max_val_lbl = arcade.Text(
            "", (self.max_minus_box[0] + self.max_plus_box[0]) * 0.5, self.header_y,
            COLOR_GOLD, font_size=18, anchor_x="center", anchor_y="center", bold=True,
        )
        self.max_plus_lbl = arcade.Text(
            "+", self.max_plus_box[0], self.max_plus_box[1],
            COLOR_TEXT, font_size=22, anchor_x="center", anchor_y="center", bold=True,
        )

        self.card_slot_lbls: list[arcade.Text] = []
        self.card_name_lbls: list[arcade.Text] = []
        self.card_char_lbls: list[arcade.Text] = []
        self.card_ready_lbls: list[arcade.Text] = []
        self.card_empty_lbls: list[arcade.Text] = []
        self.arrow_l_lbls: list[arcade.Text] = []
        self.arrow_r_lbls: list[arcade.Text] = []

        for i in range(4):
            cx, cy, cw, ch = self.card_boxes[i]
            self.card_slot_lbls.append(
                arcade.Text("", cx, cy + ch * 0.5 - 26.0, PLAYER_COLORS[i], 18, anchor_x="center", anchor_y="center", bold=True)
            )
            self.card_name_lbls.append(
                arcade.Text("", cx, cy + ch * 0.5 - 54.0, COLOR_TEXT, 17, anchor_x="center", anchor_y="center", bold=True)
            )
            self.card_char_lbls.append(
                arcade.Text("", cx, cy - ch * 0.5 + 82.0, COLOR_GOLD, 18, anchor_x="center", anchor_y="center", bold=True)
            )
            self.card_ready_lbls.append(
                arcade.Text("", cx, cy - ch * 0.5 + 34.0, COLOR_TEXT_DIM, 16, anchor_x="center", anchor_y="center", bold=True)
            )
            self.card_empty_lbls.append(
                arcade.Text("OPEN SLOT", cx, cy, COLOR_TEXT_DIM, 18, anchor_x="center", anchor_y="center")
            )
            lx, ly, _, _ = self.prev_char_boxes[i]
            rx, ry, _, _ = self.next_char_boxes[i]
            self.arrow_l_lbls.append(
                arcade.Text("<", lx, ly, COLOR_TEXT, 20, anchor_x="center", anchor_y="center", bold=True)
            )
            self.arrow_r_lbls.append(
                arcade.Text(">", rx, ry, COLOR_TEXT, 20, anchor_x="center", anchor_y="center", bold=True)
            )

        self.leave_lbl = arcade.Text(
            "LEAVE ROOM", self.leave_box[0], self.leave_box[1],
            COLOR_TEXT, font_size=16, anchor_x="center", anchor_y="center", bold=True,
        )
        self.ready_lbl = arcade.Text(
            "READY UP", self.ready_box[0], self.ready_box[1],
            COLOR_TEXT, font_size=18, anchor_x="center", anchor_y="center", bold=True,
        )
        self.start_lbl = arcade.Text(
            "START MATCH", self.start_box[0], self.start_box[1],
            (20, 24, 34, 255), font_size=19, anchor_x="center", anchor_y="center", bold=True,
        )
        self.notice_lbl = arcade.Text(
            "", w * 0.5, 114.0, COLOR_GOLD, font_size=16, anchor_x="center", anchor_y="center", bold=True,
        )

    def on_show_view(self):
        self.client = _ensure_online_client(self.window, force_reconnect=False)
        if not self.players and self.client.player_id is not None:
            self.players = [{"player_id": self.client.player_id, "name": self.player_name or "Player"}]
            self.slot_state.setdefault(self.client.player_id, {"char_idx": 0, "ready": False})
        if self.is_host:
            self._broadcast_lobby_state()

    def _set_notice(self, text: str):
        self.notice_msg = text
        self.notice_timer = 4.0

    def _broadcast_lobby_state(self):
        if not self.client or not self.is_host:
            return
        serialized = {str(pid): state for pid, state in self.slot_state.items()}
        self.client.broadcast_state({"lobby_action": "lobby_sync", "slots": serialized})

    def _send_local_pick(self):
        if not self.client:
            return
        pid = self.local_pid
        st = self.slot_state.setdefault(pid, {"char_idx": 0, "ready": False})
        if self.is_host:
            self._broadcast_lobby_state()
        else:
            self.client.send_input_to_host(
                {
                    "lobby_action": "update_pick",
                    "char_idx": st["char_idx"],
                    "ready": st["ready"],
                }
            )

    def _cycle_local_char(self, delta: int):
        st = self.slot_state.setdefault(self.local_pid, {"char_idx": 0, "ready": False})
        st["char_idx"] = (st["char_idx"] + delta) % len(CHARACTER_ROSTER)
        st["ready"] = False
        self._send_local_pick()

    def _toggle_local_ready(self):
        st = self.slot_state.setdefault(self.local_pid, {"char_idx": 0, "ready": False})
        st["ready"] = not st["ready"]
        self._send_local_pick()

    def _start_online_match_as_host(self):
        if not self.client or not self.is_host:
            return
        if len(self.players) < 2:
            self._set_notice("Need at least 2 players to start.")
            return

        ordered = self.players[:4]
        player_order = [p["player_id"] for p in ordered]
        char_ids = [
            CHARACTER_ROSTER[self.slot_state.get(pid, {}).get("char_idx", 0) % len(CHARACTER_ROSTER)].char_id
            for pid in player_order
        ]
        self.client.update_room(in_match=True)
        self.client.broadcast_state(
            {
                "lobby_action": "start_match",
                "player_order": player_order,
                "char_ids": char_ids,
            }
        )
        self._launch_fight_view(player_order, char_ids)

    def _launch_fight_view(self, player_order: list[int], char_ids: list[str]):
        num_players = max(2, min(4, len(char_ids)))
        p1_cid = char_ids[0] if len(char_ids) > 0 else CHARACTER_ROSTER[0].char_id
        p2_cid = char_ids[1] if len(char_ids) > 1 else CHARACTER_ROSTER[1 % len(CHARACTER_ROSTER)].char_id

        # Store slot mapping for Phase 3 online FightView sync
        self.window.online_match_info = {
            "room_code": self.room_code,
            "player_order": player_order[:num_players],
            "char_ids": char_ids[:num_players],
        }
        fight = FightView(p1_char_id=p1_cid, p2_char_id=p2_cid, num_players=num_players)
        if len(char_ids) > 2:
            fight.char_ids = char_ids[:num_players]
            fight.setup()
        self.window.show_view(fight)

    def _leave_room(self):
        if self.client and self.client.connected:
            self.client.leave_room()
        self.window.show_view(OnlineMenuView(player_name=self.player_name))

    def _process_network_events(self):
        if not self.client:
            return
        for msg in self.client.poll_events():
            mtype = msg.get("type")

            if mtype in ("room_updated", "player_joined", "player_left"):
                if "room" in msg:
                    self._apply_room_snapshot(msg["room"])
                elif mtype == "player_joined" and "player_id" in msg:
                    pid = int(msg["player_id"])
                    if not any(p["player_id"] == pid for p in self.players):
                        self.players.append({"player_id": pid, "name": str(msg.get("player_name", f"Player {pid + 1}"))})
                        self.players.sort(key=lambda p: p["player_id"])
                        self.slot_state.setdefault(pid, {"char_idx": (len(self.players) - 1) % len(CHARACTER_ROSTER), "ready": False})
                elif mtype == "player_left" and "player_id" in msg:
                    pid = int(msg["player_id"])
                    self.players = [p for p in self.players if p["player_id"] != pid]
                    self.slot_state.pop(pid, None)

                if self.is_host:
                    self._broadcast_lobby_state()

            elif mtype == "room_closed":
                self.window.show_view(OnlineMenuView(initial_error="Host closed the room", player_name=self.player_name))
                return

            elif mtype == "disconnected":
                self.window.show_view(OnlineMenuView(initial_error="Connection timed out", player_name=self.player_name))
                return

            elif mtype == "error":
                self._set_notice(_format_server_error(msg))

            else:
                sender_id, payload = _extract_relay_message(msg)
                if not payload:
                    continue
                action = payload.get("lobby_action")

                if action == "update_pick" and self.is_host and sender_id is not None:
                    self.slot_state[sender_id] = {
                        "char_idx": int(payload.get("char_idx", 0)) % len(CHARACTER_ROSTER),
                        "ready": bool(payload.get("ready", False)),
                    }
                    self._broadcast_lobby_state()

                elif action == "lobby_sync" and not self.is_host:
                    slots = payload.get("slots", {})
                    if isinstance(slots, dict):
                        for pid_str, st in slots.items():
                            try:
                                pid = int(pid_str)
                            except ValueError:
                                continue
                            if isinstance(st, dict):
                                self.slot_state[pid] = {
                                    "char_idx": int(st.get("char_idx", 0)) % len(CHARACTER_ROSTER),
                                    "ready": bool(st.get("ready", False)),
                                }

                elif action == "start_match" and not self.is_host:
                    self._launch_fight_view(
                        payload.get("player_order", []),
                        payload.get("char_ids", []),
                    )
                    return

    def on_update(self, delta_time: float):
        dt = min(delta_time, MAX_FRAME_TIME)
        self.stage.update(dt)
        if self.notice_timer > 0.0:
            self.notice_timer = max(0.0, self.notice_timer - dt)
            if self.notice_timer == 0.0:
                self.notice_msg = ""
        self._process_network_events()

    def _draw_button(self, box, hovered: bool, primary: bool = False, disabled: bool = False):
        cx, cy, bw, bh = box
        if disabled:
            fill = (32, 38, 52, 175)
            rim = (76, 86, 108, 140)
        elif primary:
            fill = (255, 224, 96, 255) if hovered else (240, 200, 72, 240)
            rim = (255, 248, 190, 255)
        else:
            fill = (54, 72, 108, 235) if hovered else (30, 42, 66, 220)
            rim = COLOR_GOLD if hovered else (115, 142, 188, 175)
        arcade.draw_rect_filled(arcade.XYWH(cx, cy, bw, bh), fill)
        arcade.draw_rect_outline(arcade.XYWH(cx, cy, bw, bh), rim, border_width=2)

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)

        # Header strip
        arcade.draw_rect_filled(
            arcade.XYWH(WINDOW_WIDTH * 0.5, self.header_y, WINDOW_WIDTH, 76.0),
            (12, 18, 32, 220),
        )
        self.room_title_lbl.text = self.room_name
        self.room_title_lbl.draw()

        vis_text = "PUBLIC" if self.is_public else "PRIVATE"
        self.code_lbl.text = f"ROOM CODE: {self.room_code}   |   {vis_text}   |   {len(self.players)}/{self.max_players} PLAYERS"
        self.code_lbl.draw()

        if self.is_host:
            self._draw_button(self.vis_toggle_box, self.hovered_key == "vis_toggle")
            self.vis_lbl.text = "VISIBILITY: PUBLIC" if self.is_public else "VISIBILITY: PRIVATE"
            self.vis_lbl.color = (115, 235, 155, 255) if self.is_public else COLOR_GOLD
            self.vis_lbl.draw()

            can_dec = self.max_players > max(2, len(self.players))
            can_inc = self.max_players < 4
            self._draw_button(self.max_minus_box, self.hovered_key == "max_minus" and can_dec, disabled=not can_dec)
            self._draw_button(self.max_plus_box, self.hovered_key == "max_plus" and can_inc, disabled=not can_inc)
            self.max_minus_lbl.draw()
            self.max_val_lbl.text = f"MAX {self.max_players}"
            self.max_val_lbl.draw()
            self.max_plus_lbl.draw()

        # Fighter Slot Cards
        for i in range(4):
            cx, cy, cw, ch = self.card_boxes[i]
            locked_slot = i >= self.max_players
            player = self.players[i] if i < len(self.players) else None
            is_local = player is not None and player["player_id"] == self.local_pid

            fill = (20, 30, 50, 230) if player else (14, 19, 32, 165)
            rim = COLOR_GOLD if is_local else (PLAYER_COLORS[i] if player else (62, 76, 102, 130))
            arcade.draw_rect_filled(arcade.XYWH(cx, cy, cw, ch), fill)
            arcade.draw_rect_outline(arcade.XYWH(cx, cy, cw, ch), rim, border_width=3 if is_local else 2)

            if locked_slot:
                self.card_empty_lbls[i].text = "SLOT CLOSED"
                self.card_empty_lbls[i].draw()
                continue

            if player is None:
                self.card_empty_lbls[i].text = "OPEN SLOT"
                self.card_empty_lbls[i].draw()
                continue

            pid = player["player_id"]
            st = self.slot_state.get(pid, {"char_idx": i % len(CHARACTER_ROSTER), "ready": False})
            spec = CHARACTER_ROSTER[st["char_idx"] % len(CHARACTER_ROSTER)]

            role = " [HOST]" if pid == 0 else (" [YOU]" if is_local else "")
            self.card_slot_lbls[i].text = f"P{i + 1}{role}"
            self.card_slot_lbls[i].draw()

            self.card_name_lbls[i].text = player["name"]
            self.card_name_lbls[i].draw()

            tex = _get_roster_preview_texture(spec.char_id)
            if tex is not None:
                arcade.draw_texture_rect(tex, arcade.XYWH(cx, cy + 12.0, 148.0, 148.0))
            else:
                arcade.draw_circle_filled(cx, cy + 12.0, 48.0, PLAYER_COLORS[i])

            self.card_char_lbls[i].text = getattr(spec, "display_name", spec.char_id)
            self.card_char_lbls[i].draw()

            if is_local:
                self._draw_button(self.prev_char_boxes[i], self.hovered_key == f"prev_{i}")
                self._draw_button(self.next_char_boxes[i], self.hovered_key == f"next_{i}")
                self.arrow_l_lbls[i].draw()
                self.arrow_r_lbls[i].draw()

            is_ready = bool(st.get("ready", False))
            self.card_ready_lbls[i].text = "READY" if is_ready else "SELECTING..."
            self.card_ready_lbls[i].color = (110, 238, 148, 255) if is_ready else COLOR_TEXT_DIM
            self.card_ready_lbls[i].draw()

        # Footer controls
        self._draw_button(self.leave_box, self.hovered_key == "leave")
        self.leave_lbl.draw()

        local_ready = bool(self.slot_state.get(self.local_pid, {}).get("ready", False))
        self._draw_button(self.ready_box, self.hovered_key == "ready", primary=local_ready)
        self.ready_lbl.text = "READY!" if local_ready else "READY UP"
        self.ready_lbl.color = (20, 24, 34, 255) if local_ready else COLOR_TEXT
        self.ready_lbl.draw()

        if self.is_host:
            can_start = len(self.players) >= 2
            self._draw_button(self.start_box, self.hovered_key == "start" and can_start, primary=True, disabled=not can_start)
            self.start_lbl.text = "START MATCH" if can_start else "NEED 2+ PLAYERS"
            self.start_lbl.color = (20, 24, 34, 255) if can_start else COLOR_TEXT_DIM
            self.start_lbl.draw()

        if self.notice_msg:
            self.notice_lbl.text = self.notice_msg
            self.notice_lbl.draw()

        _end_frame(self.window)

    def _hit_test(self, vx: float, vy: float) -> str | None:
        if _in_box(vx, vy, self.leave_box):
            return "leave"
        if _in_box(vx, vy, self.ready_box):
            return "ready"
        if self.is_host:
            if _in_box(vx, vy, self.vis_toggle_box):
                return "vis_toggle"
            if _in_box(vx, vy, self.max_minus_box):
                return "max_minus"
            if _in_box(vx, vy, self.max_plus_box):
                return "max_plus"
            if _in_box(vx, vy, self.start_box):
                return "start"
        for i, p in enumerate(self.players[:4]):
            if p["player_id"] == self.local_pid:
                if _in_box(vx, vy, self.prev_char_boxes[i]):
                    return f"prev_{i}"
                if _in_box(vx, vy, self.next_char_boxes[i]):
                    return f"next_{i}"
        return None

    def on_mouse_motion(self, x: float, y: float, dx: float, dy: float):
        vx, vy = _to_virtual(self.window, x, y)
        self.hovered_key = self._hit_test(vx, vy)

    def on_mouse_press(self, x: float, y: float, button: int, modifiers: int):
        if button != arcade.MOUSE_BUTTON_LEFT:
            return
        vx, vy = _to_virtual(self.window, x, y)
        hit = self._hit_test(vx, vy)
        if hit == "leave":
            self._leave_room()
        elif hit == "ready":
            self._toggle_local_ready()
        elif hit == "vis_toggle" and self.is_host and self.client:
            self.is_public = not self.is_public
            self.client.update_room(is_public=self.is_public)
        elif hit == "max_minus" and self.is_host and self.client:
            if self.max_players > max(2, len(self.players)):
                self.max_players -= 1
                self.client.update_room(max_players=self.max_players)
        elif hit == "max_plus" and self.is_host and self.client:
            if self.max_players < 4:
                self.max_players += 1
                self.client.update_room(max_players=self.max_players)
        elif hit == "start" and self.is_host:
            self._start_online_match_as_host()
        elif hit and hit.startswith("prev_"):
            self._cycle_local_char(-1)
        elif hit and hit.startswith("next_"):
            self._cycle_local_char(1)

    def on_key_press(self, key: int, modifiers: int):
        if key == arcade.key.ESCAPE:
            self._leave_room()
        elif key in (arcade.key.LEFT, arcade.key.A):
            self._cycle_local_char(-1)
        elif key in (arcade.key.RIGHT, arcade.key.D):
            self._cycle_local_char(1)
        elif key == arcade.key.SPACE:
            self._toggle_local_ready()
        elif key == arcade.key.ENTER and self.is_host:
            self._start_online_match_as_host()

    def _apply_remote_inputs(self, f: Fighter, inp: dict):
        if not inp:
            return
        f.move_left = bool(inp.get("ml", False))
        f.move_right = bool(inp.get("mr", False))
        f.up_held = bool(inp.get("up", False))
        f.crouching = bool(inp.get("cr", False))
        if inp.get("jp"):
            f.jump_pressed = True
        f.jump_held = bool(inp.get("jh", False))
        if inp.get("ap"):
            f.attack_pressed = True
        if inp.get("cp"):
            f.charge_pressed = True
        f.charge_held = bool(inp.get("ch", False))
        prev_shield = f.shield_held
        f.shield_held = bool(inp.get("sh", False))
        if f.shield_held and not prev_shield:
            f.trigger_tech_window()

    def _apply_host_sync(self, sync_map: dict):
        for slot_str, vals in sync_map.items():
            idx = int(slot_str) - 1
            if 0 <= idx < len(self.fighters) and len(vals) >= 7:
                f = self.fighters[idx]
                f.hurt_center_x, f.hurt_center_y, f.change_x, f.change_y, f.damage, f.stocks, f.facing_right = vals
                f._sync_sprite_to_hurtbox()

    def on_show_view(self):
        self._sync_camera_viewports()
        self.hud.refresh_control_labels()

    def on_resize(self, width: int, height: int):
        self._sync_camera_viewports()

    def setup(self):
        self.spawn_ratios = {
            2: (0.30, 0.70),
            3: (0.25, 0.50, 0.75),
            4: (0.22, 0.40, 0.60, 0.78),
        }[self.num_players]

        self.fighters: list[Fighter] = []
        self.fighter_sprites = arcade.SpriteList()
        char_counts: dict[str, int] = {}

        for i in range(self.num_players):
            cid = self.char_ids[i]
            char_counts[cid] = char_counts.get(cid, 0) + 1
            tint = PLAYER_COLORS[i] if char_counts[cid] > 1 else (255, 255, 255, 255)
            facing = 1 if self.spawn_ratios[i] <= 0.5 else -1
            f = Fighter(
                WINDOW_WIDTH * self.spawn_ratios[i], 450, f"Player {i + 1}",
                PLAYER_COLORS[i], facing=facing, char_id=cid, sprite_tint=tint,
            )
            f.last_hit_by = None
            self.fighters.append(f)
            self.fighter_sprites.append(f)

        for f in self.fighters:
            for dir_dict in f.vfx.values():
                for frames in dir_dict.values():
                    for tex in frames:
                        arcade.draw_texture_rect(tex, arcade.XYWH(-9999, -9999, 1, 1), alpha=0)

        self.cam_x = WINDOW_WIDTH * 0.5
        self.cam_y = 460.0
        self.cam_zoom = 1.12
        self.world_camera.position = (self.cam_x, self.cam_y)
        self.world_camera.zoom = self.cam_zoom

        self.accumulator = 0.0
        self.screen_shake = 0.0
        self.hitstop_timer = 0
        self.impact_freeze_timer = 0

        self.impact_point = (WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.5)
        self.impact_accent = (255, 80, 90)
        self.ko_flash_timer = 0

        self.intro_timer = 115
        self.game_set_timer = 0
        self.match_time = 0.0
        self.game_state = "INTRO"
        self.is_paused = False
        self.game_over_title = ""
        self.game_over_sub = ""

    def _open_char_select(self):
        ids = [c.char_id for c in CHARACTER_ROSTER]
        i1 = ids.index(self.char_ids[0]) if self.char_ids[0] in ids else 0
        i2 = ids.index(self.char_ids[1]) if self.char_ids[1] in ids else 1
        self.window.show_view(CharacterSelectView(p1_index=i1, p2_index=i2))

    def _execute_overlay_action(self, action: str):
        if action == "resume":
            self.is_paused = False
            self.hud.hovered_action = None
        elif action == "settings":
            self.window.show_view(SettingsView(return_view=self))
        elif action == "restart":
            self.setup()
        elif action == "char_select":
            self._open_char_select()
        elif action == "hitboxes":
            config.DEBUG_HITBOXES = not config.DEBUG_HITBOXES
        elif action == "main_menu":
            self.window.show_view(TitleView())

    def _update_active_camera(self, dt: float):
        def _tracked_point(f: Fighter) -> tuple[float, float]:
            tx = max(PLAY_AREA_MIN_X, min(PLAY_AREA_MAX_X, f.hurt_center_x + f.change_x * 3.5))
            ty = max(PLAY_AREA_MIN_Y, min(PLAY_AREA_MAX_Y, f.hurt_center_y + f.change_y * 2.5))
            return tx, ty

        active_fighters = [f for f in self.fighters if not f.is_ko_waiting and f.stocks > 0]
        if len(active_fighters) >= 2:
            pts = [_tracked_point(f) for f in active_fighters]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            mid_x = (min(xs) + max(xs)) * 0.5
            mid_y = (min(ys) + max(ys)) * 0.5 + CAMERA_Y_BIAS
            span_x = (max(xs) - min(xs)) + CAMERA_PADDING_X
            span_y = (max(ys) - min(ys)) + CAMERA_PADDING_Y
        elif len(active_fighters) == 1:
            x1, y1 = _tracked_point(active_fighters[0])
            mid_x = (x1 + WINDOW_WIDTH * 0.5) * 0.5
            mid_y = (y1 + 360.0) * 0.5 + CAMERA_Y_BIAS
            span_x = 1280.0
            span_y = 760.0
        else:
            mid_x = WINDOW_WIDTH * 0.5
            mid_y = 430.0
            span_x = 1500.0
            span_y = 860.0

        min_zoom = max(1.0, float(CAMERA_MIN_ZOOM))
        target_zoom = min(WINDOW_WIDTH / span_x, WINDOW_HEIGHT / span_y)
        target_zoom = max(min_zoom, min(CAMERA_MAX_ZOOM, target_zoom))
        if self.impact_freeze_timer > 0:
            target_zoom = min(CAMERA_MAX_ZOOM, target_zoom * 1.07)

        lerp_t = 1.0 - math.exp(-CAMERA_LERP_SPEED * dt)
        self.cam_zoom = max(min_zoom, min(CAMERA_MAX_ZOOM, self.cam_zoom + (target_zoom - self.cam_zoom) * lerp_t))
        self.cam_x += (mid_x - self.cam_x) * lerp_t
        self.cam_y += (mid_y - self.cam_y) * lerp_t

        half_w = (WINDOW_WIDTH * 0.5) / self.cam_zoom
        half_h = (WINDOW_HEIGHT * 0.5) / self.cam_zoom

        self.cam_x = max(PLAY_AREA_MIN_X + half_w, min(PLAY_AREA_MAX_X - half_w, self.cam_x))
        self.cam_y = max(PLAY_AREA_MIN_Y + half_h, min(PLAY_AREA_MAX_Y - half_h, self.cam_y))

        sx, sy = 0.0, 0.0
        if self.screen_shake > 0:
            self.screen_shake = max(0.0, self.screen_shake - dt * 65.0)
            sx = random.uniform(-self.screen_shake, self.screen_shake)
            sy = random.uniform(-self.screen_shake, self.screen_shake)

        self.world_camera.zoom = self.cam_zoom
        self.world_camera.position = (self.cam_x + sx, self.cam_y + sy)

    def _get_camera_world_bounds(self) -> tuple[float, float, float, float]:
        half_w = (WINDOW_WIDTH * 0.5) / max(0.01, self.cam_zoom)
        half_h = (WINDOW_HEIGHT * 0.5) / max(0.01, self.cam_zoom)
        return (
            self.cam_x - half_w,
            self.cam_x + half_w,
            self.cam_y - half_h,
            self.cam_y + half_h,
        )

    def on_update(self, delta_time: float):
        dt = min(delta_time, MAX_FRAME_TIME)
        if self.is_paused or self.game_state == "OVER":
            return

        if self.game_state == "PLAYING":
            self.match_time += dt

        self.stage.update(dt)
        self.effects.update()
        self._update_active_camera(dt)

        self.accumulator += dt
        steps = 0
        while self.accumulator >= PHYSICS_STEP and steps < MAX_STEPS_PER_FRAME:
            self.accumulator -= PHYSICS_STEP
            self._fixed_step()
            steps += 1

        self._check_blast_zones()

    def _sync_network_step(self):
        net = getattr(self.window, "net", None)
        if net is None or net.player_slot is None or not (1 <= net.player_slot <= len(self.fighters)):
            return

        local_f = self.fighters[net.player_slot - 1]
        sync_data = None
        if net.is_host:
            sync_data = {
                str(i + 1): [f.hurt_center_x, f.hurt_center_y, f.change_x, f.change_y, f.damage, f.stocks, f.facing_right]
                for i, f in enumerate(self.fighters)
            }
        net.send_frame(self._pack_fighter_inputs(local_f), host_sync=sync_data)

        for slot_id, pkt in list(net.slot_packets.items()):
            if slot_id == net.player_slot or not (1 <= slot_id <= len(self.fighters)):
                continue
            self._apply_remote_inputs(self.fighters[slot_id - 1], pkt.get("inputs", {}))
            if not net.is_host and slot_id == 1 and pkt.get("sync"):
                self._apply_host_sync(pkt["sync"])

    def _nearest_opponent(self, fighter: Fighter) -> Fighter | None:
        best = None
        best_dist = float("inf")
        for other in self.fighters:
            if other is fighter or other.is_ko_waiting or other.stocks <= 0:
                continue
            d = math.hypot(other.hurt_center_x - fighter.hurt_center_x, other.hurt_center_y - fighter.hurt_center_y)
            if d < best_dist:
                best_dist = d
                best = other
        return best

    def _fixed_step(self):
        self._sync_network_step()

        if self.ko_flash_timer > 0:
            self.ko_flash_timer -= 1

        if self.game_state == "INTRO":
            self.intro_timer -= 1
            if self.intro_timer <= 0:
                self.game_state = "PLAYING"
            return

        if self.game_state == "GAME_SET":
            if self.game_set_timer % 2 == 0:
                for f in self.fighters:
                    f.update_physics(self.stage.platforms, opponent=self._nearest_opponent(f))
                    f.update_animation(PHYSICS_STEP)
            self.game_set_timer -= 1
            if self.game_set_timer <= 0:
                self.game_state = "OVER"
            return

        for idx, f in enumerate(self.fighters):
            if f.is_ko_waiting and f.stocks > 0:
                f.respawn_timer -= 1
                if f.respawn_timer <= 0:
                    spawn_x = WINDOW_WIDTH * self.spawn_ratios[idx]
                    f.reset_after_ko(spawn_x, 590)
                    f.last_hit_by = None
                    self.effects.emit_sparkle(f.hurt_center_x, f.hurt_center_y, count=26)

        if self.hitstop_timer > 0:
            self.hitstop_timer -= 1
            if self.impact_freeze_timer > 0:
                self.impact_freeze_timer -= 1
            for f in self.fighters:
                if f.hit_flash_timer > 0:
                    f.hit_flash_timer -= 1
                    if f.hit_flash_timer == 0:
                        f.color = f.sprite_tint
            return

        self.impact_freeze_timer = 0

        for f in self.fighters:
            f.update_physics(self.stage.platforms, opponent=self._nearest_opponent(f))

        for f in self.fighters:
            if f.is_ko_waiting or f.stocks <= 0:
                continue
            if f.just_landed:
                self.effects.emit_land(f.hurt_center_x, f.hurt_bottom)
            if f.just_jumped:
                self.effects.emit_jump(f.hurt_center_x, f.hurt_bottom)
            if f.just_double_jumped:
                self.effects.emit_sparkle(f.hurt_center_x, f.hurt_bottom)
            if f.just_teched:
                self.effects.emit_tech(f.hurt_center_x, f.hurt_bottom, f.accent_color)
            if f.just_grabbed_ledge:
                edge_x = f.hurt_right if f.ledge_side == -1 else f.hurt_left
                self.effects.emit_ledge_grab(edge_x, f.hurt_top, f.accent_color)
            if f.launch_active and not f.is_grounded and math.hypot(f.change_x, f.change_y) > 10.5:
                self.effects.emit_launch_trail(f.hurt_center_x, f.hurt_center_y, f.accent_color)

        for f in self.fighters:
            f.update_animation(PHYSICS_STEP)

        for attacker in self.fighters:
            for defender in self.fighters:
                if attacker is not defender:
                    self._resolve_attack(attacker, defender)

    def _resolve_attack(self, attacker: Fighter, defender: Fighter):
        if attacker.is_ko_waiting or defender.is_ko_waiting or defender.stocks <= 0:
            return
        if not attacker.attack_hitbox or attacker.attack_has_hit:
            return
        if defender.invincible_timer > 0 or self.game_state != "PLAYING":
            return

        hx, hy, hw, hh = attacker.attack_hitbox
        if not (
            defender.hurt_right > hx
            and defender.hurt_left < hx + hw
            and defender.hurt_top > hy
            and defender.hurt_bottom < hy + hh
        ):
            return

        if defender.is_shielding and defender.shield_stun_timer == 0:
            attacker.attack_has_hit = True
            attacker.attack_hitbox = None
            shield_dmg = (
                28.0 if attacker.attack_state == "ATTACK_HEAVY"
                else (24.0 if attacker.attack_state == "ATTACK_SIDE_2" else 16.0)
            )
            defender.shield_health = max(0.0, defender.shield_health - shield_dmg)
            self.effects.emit_sparkle(defender.hurt_center_x, defender.hurt_center_y, count=10, color=(110, 195, 255, 255))
            if defender.shield_health <= 0:
                defender.shield_stun_timer = 110
                defender.is_shielding = False
                self.screen_shake = 16.0
                self.effects.emit_shield_break(defender.hurt_center_x, defender.hurt_center_y)
            return

        dmg = attacker.get_current_attack_damage()
        kb_mult = attacker.get_weapon_spec().kb_mult
        defender.damage += dmg
        defender.last_hit_by = attacker
        attacker.damage_dealt_total += dmg
        scale = (1.0 + defender.damage * KNOCKBACK_DAMAGE_SCALE) * kb_mult
        direction = 1 if attacker.facing_right else -1

        is_heavy = attacker.attack_state == "ATTACK_HEAVY"
        is_meteor = attacker.attack_state == "ATTACK_DOWN"
        is_up = attacker.attack_state == "ATTACK_UP"
        is_side_2 = attacker.attack_state == "ATTACK_SIDE_2"
        is_dash = attacker.attack_state == "ATTACK_DASH"
        is_dash_2 = attacker.is_dash_second_slash

        if is_heavy:
            mult = attacker.charge_power_multiplier
            defender.change_x = BASE_KNOCKBACK_X * scale * 1.85 * mult * direction
            defender.change_y = BASE_KNOCKBACK_Y * scale * 1.45 * mult
        elif is_dash and not is_dash_2:
            defender.change_x = (BASE_KNOCKBACK_X * 0.55 + abs(attacker.change_x) * 0.55) * direction
            defender.change_y = BASE_KNOCKBACK_Y * 0.65
        elif is_dash_2:
            defender.change_x = BASE_KNOCKBACK_X * scale * 1.38 * direction
            defender.change_y = BASE_KNOCKBACK_Y * scale * 1.22
        elif is_side_2:
            defender.change_x = BASE_KNOCKBACK_X * scale * SIDE_COMBO_KB_MULT * direction
            defender.change_y = BASE_KNOCKBACK_Y * scale * 1.25
        elif is_meteor:
            defender.change_x = BASE_KNOCKBACK_X * scale * 0.45 * direction
            defender.change_y = -BASE_KNOCKBACK_Y * scale * 1.85
        elif is_up:
            defender.change_x = BASE_KNOCKBACK_X * scale * 0.35 * direction
            defender.change_y = BASE_KNOCKBACK_Y * scale * 1.55
        else:
            defender.change_x = BASE_KNOCKBACK_X * scale * direction
            defender.change_y = BASE_KNOCKBACK_Y * scale * 0.95

        if is_dash and not is_dash_2:
            defender.hitstun_timer = 10
            defender.invincible_timer = 5
        else:
            defender.hitstun_timer = int(HITSTUN_BASE * scale * (1.45 if is_heavy else (1.25 if (is_side_2 or is_dash_2) else 1.0)))
            defender.invincible_timer = INVINCIBLE_HIT_FRAMES

        defender._release_ledge(regrab_cooldown=22)
        defender.is_grounded = False
        defender.hit_flash_timer = HIT_FLASH_FRAMES
        defender.color = COLOR_HIT_FLASH
        defender._impulse_squash(0.88, -0.02)

        launch_speed = math.hypot(defender.change_x, defender.change_y)
        if launch_speed > attacker.peak_launch_speed:
            attacker.peak_launch_speed = launch_speed

        is_big_hit = (
            is_heavy
            or is_meteor
            or is_side_2
            or is_dash_2
            or launch_speed >= LAUNCH_SPEED_THRESHOLD
        )
        if is_big_hit and not (is_dash and not is_dash_2):
            defender.start_launch(dmg)

        contact_x = defender.hurt_left if attacker.facing_right else defender.hurt_right
        contact_y = defender.hurt_center_y

        if (is_heavy or is_meteor or is_side_2 or is_dash_2 or launch_speed >= 15.0) and not (is_dash and not is_dash_2):
            freeze_len = IMPACT_FREEZE_FRAMES + (4 if is_heavy else 0)
            self.hitstop_timer = freeze_len
            self.impact_freeze_timer = freeze_len
            self.impact_point = (contact_x, contact_y)
            self.impact_accent = attacker.accent_color[:3]
            self.screen_shake = 26.0 if is_heavy else 19.0
        else:
            self.hitstop_timer = 3 if (is_dash and not is_dash_2) else HITSTOP_FRAMES
            self.screen_shake = 8.0 if (is_dash and not is_dash_2) else 11.0

        label_override = "DASH SLASH!" if is_dash_2 else None
        self.effects.emit_hit(
            contact_x, contact_y, direction,
            is_meteor=is_meteor,
            is_heavy=(is_heavy or is_side_2 or is_dash_2),
            label_override=label_override,
        )

        attacker.attack_has_hit = True
        attacker.attack_hitbox = None

    def _is_in_blast_zone(self, f: Fighter) -> bool:
        if f.is_ko_waiting or f.stocks <= 0:
            return False

        if f.hurt_center_y < -BOTTOM_BLAST_ZONE:
            return True

        if (
            f.hurt_center_x < -SIDE_BLAST_ZONE
            or f.hurt_center_x > WINDOW_WIDTH + SIDE_BLAST_ZONE
            or f.hurt_center_y > WINDOW_HEIGHT + TOP_BLAST_ZONE
        ):
            return True

        off_left = f.hurt_center_x < 0.0 and f.change_x < 0.0
        off_right = f.hurt_center_x > WINDOW_WIDTH and f.change_x > 0.0
        off_top = f.hurt_center_y > WINDOW_HEIGHT and f.change_y > 0.0
        if (off_left or off_right or off_top) and (f.launch_active or f.hitstun_timer > 0):
            if math.hypot(f.change_x, f.change_y) >= EXTREME_LAUNCH_KO_SPEED:
                return True

        return False

    def _check_blast_zones(self):
        if self.game_state != "PLAYING" or self.hitstop_timer > 0:
            return

        for f in self.fighters:
            if self._is_in_blast_zone(f):
                f.stocks -= 1
                if getattr(f, "last_hit_by", None) is not None:
                    f.last_hit_by.kos_scored += 1
                    f.last_hit_by = None
                self.effects.emit_ko(f.hurt_center_x, f.hurt_center_y, f.change_x, f.change_y, f.accent_color)
                self.screen_shake = 24.0
                self.ko_flash_timer = 8
                f._release_ledge(regrab_cooldown=0)
                f.is_ko_waiting = True
                f.attack_hitbox = None
                f.change_x = 0.0
                f.change_y = 0.0
                if f.stocks > 0:
                    f.respawn_timer = KO_RESPAWN_DELAY_FRAMES

        alive = [f for f in self.fighters if f.stocks > 0]
        if len(alive) == 0:
            self._trigger_game_set("DRAW", "Everyone was eliminated!")
        elif len(alive) == 1:
            champ = alive[0]
            self._trigger_game_set(f"{champ.player_name.upper()} ({champ.spec.display_name}) WINS", "Winter champion crowned.")

    def _trigger_game_set(self, title: str, sub: str):
        self.game_over_title = title
        self.game_over_sub = sub
        self.game_set_timer = GAME_SET_DELAY_FRAMES
        self.game_state = "GAME_SET"

    def _draw_impact_freeze_backdrop(self):
        phase = (self.impact_freeze_timer // 2) % 3
        if phase == 0:
            bg_col = (145, 14, 34, 255)
            bolt_col = (255, 245, 175, 235)
        elif phase == 1:
            bg_col = (12, 18, 34, 255)
            bolt_col = (255, 70, 95, 240)
        else:
            bg_col = (44, 14, 88, 255)
            bolt_col = (110, 240, 255, 235)

        arcade.draw_rect_filled(
            arcade.XYWH(WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.5, WINDOW_WIDTH, WINDOW_HEIGHT),
            bg_col,
        )

        for i in range(-4, 10):
            sx = i * 240.0 + (self.impact_freeze_timer * 35.0)
            poly = (
                (sx, 0),
                (sx + 90.0, 0),
                (sx + 340.0, WINDOW_HEIGHT),
                (sx + 250.0, WINDOW_HEIGHT),
            )
            arcade.draw_polygon_filled(poly, (255, 255, 255, 24))

        ix, iy = self.impact_point
        rng = random.Random(self.impact_freeze_timer * 97)
        for b in range(7):
            ang = (b / 7.0) * math.tau + rng.uniform(-0.25, 0.25)
            cx, cy = ix, iy
            for seg in range(5):
                step = rng.uniform(55.0, 105.0)
                nx = cx + math.cos(ang + rng.uniform(-0.35, 0.35)) * step
                ny = cy + math.sin(ang + rng.uniform(-0.35, 0.35)) * step
                arcade.draw_line(cx, cy, nx, ny, bolt_col, line_width=max(1.5, 5.0 - seg * 0.8))
                cx, cy = nx, ny

    def _draw_world_pass(self, cam_bounds: tuple[float, float, float, float]):
        cam_left, cam_right, cam_bottom, cam_top = cam_bounds

        with self.gui_camera.activate():
            if self.impact_freeze_timer > 0:
                self._draw_impact_freeze_backdrop()
            else:
                self.stage.draw_backdrop(self.cam_x, self.cam_y)

        with self.world_camera.activate():
            self.stage.draw_foreground()
            self.stage.draw_fighter_shadows(self.fighters)

            self._draw_charge_vfx()

            for f in self.fighters:
                if f.is_ko_waiting or f.stocks <= 0:
                    continue

                if f.respawn_invuln_timer > 0:
                    arcade.draw_ellipse_filled(f.hurt_center_x, f.hurt_bottom - 3, 64, 12, (255, 220, 90, 110))
                    arcade.draw_ellipse_outline(f.hurt_center_x, f.hurt_bottom - 3, 64, 12, (255, 235, 130, 220), border_width=2)

                if f.is_ledge_hanging and f.invincible_timer > 0:
                    arcade.draw_circle_outline(f.hurt_center_x, f.hurt_center_y, 44.0, (255, 225, 100, 185), border_width=2.5)

                if f.is_shielding:
                    radius = 52 * (0.55 + 0.45 * (f.shield_health / 100.0))
                    arcade.draw_circle_filled(f.hurt_center_x, f.hurt_center_y, radius, COLOR_SHIELD)
                    arcade.draw_circle_outline(f.hurt_center_x, f.hurt_center_y, radius, COLOR_SHIELD_RIM, 3)

            for f in self.fighters:
                in_view = (
                    not f.is_ko_waiting
                    and f.stocks > 0
                    and f.right >= cam_left
                    and f.left <= cam_right
                    and f.top >= cam_bottom
                    and f.bottom <= cam_top
                )
                f.visible = in_view

            try:
                self.fighter_sprites.draw(pixelated=True)
            except TypeError:
                self.fighter_sprites.draw()

            self._draw_attack_vfx()
            self.effects.draw()
            self._draw_player_tags(cam_bounds)

            if config.DEBUG_HITBOXES:
                for f in self.fighters:
                    if f.is_ko_waiting or f.stocks <= 0:
                        continue
                    arcade.draw_rect_outline(
                        arcade.XYWH(f.hurt_center_x, f.hurt_center_y, FIGHTER_HURTBOX_W, FIGHTER_HURTBOX_H),
                        COLOR_HURTBOX_DEBUG, 2,
                    )
                    if f.attack_hitbox:
                        hx, hy, hw, hh = f.attack_hitbox
                        arcade.draw_rect_outline(arcade.XYWH(hx + hw * 0.5, hy + hh * 0.5, hw, hh), COLOR_HITBOX_DEBUG, 2)

    def on_draw(self):
        self.clear()
        cam_bounds = self._get_camera_world_bounds()
        bloom = get_bloom_renderer(self.window) if getattr(SETTINGS, "bloom_enabled", True) else None

        if bloom and bloom.available:
            self._sync_camera_viewports(virtual_capture=True)
            with bloom.capture():
                self._draw_world_pass(cam_bounds)
            self._sync_camera_viewports(virtual_capture=False)
            with self.gui_camera.activate():
                bloom.render()
        else:
            self._sync_camera_viewports(virtual_capture=False)
            self._draw_world_pass(cam_bounds)

        with self.gui_camera.activate():
            if self.ko_flash_timer > 0:
                alpha = int(140 * (self.ko_flash_timer / 8.0))
                arcade.draw_rect_filled(
                    arcade.XYWH(WINDOW_WIDTH * 0.5, WINDOW_HEIGHT * 0.5, WINDOW_WIDTH, WINDOW_HEIGHT),
                    (255, 255, 255, alpha),
                )

            self.hud.draw(
                self.fighters,
                self.game_state, self.intro_timer, self.is_paused,
                self.game_over_title, self.game_over_sub,
                self.match_time, cam_bounds,
            )

    def _draw_player_tags(self, cam_bounds: tuple[float, float, float, float]):
        cam_left, cam_right, cam_bottom, cam_top = cam_bounds
        for f, tag in zip(self.fighters, self.player_tags):
            if f.is_ko_waiting or f.stocks <= 0:
                continue
            if f.right < cam_left or f.left > cam_right or f.bottom > cam_top or f.top < cam_bottom:
                continue
            ty = max(f.top, f.hurt_top) + 16.0
            tag.x = f.hurt_center_x
            tag.y = ty
            tag.draw()
            arcade.draw_triangle_filled(
                f.hurt_center_x - 5, ty - 4,
                f.hurt_center_x + 5, ty - 4,
                f.hurt_center_x, ty - 10,
                f.accent_color,
            )

    def _draw_charge_vfx(self):
        for f in self.fighters:
            if f.is_ko_waiting or f.stocks <= 0 or not f.is_charging:
                continue
            ratio = f.charge_timer / MAX_CHARGE_FRAMES
            stage = "WHITE" if ratio < 0.35 else ("RED" if ratio < 0.75 else "BLUE")
            dkey = "RIGHT" if f.facing_right else "LEFT"
            frames = f.vfx[dkey][f"CHARGE_{stage}"]
            tex = frames[(f.charge_timer // 6) % len(frames)]
            bx = f.hurt_center_x + (40 if f.facing_right else -40)
            by = f.hurt_center_y + 10
            arcade.draw_texture_rect(tex, arcade.XYWH(bx, by, 86, 86))

            if ratio >= 0.35:
                ring_col = (255, 95, 95, 165) if ratio < 0.75 else (100, 205, 255, 210)
                pulse_r = 46.0 + math.sin(f.charge_timer * 0.45) * 6.0
                arcade.draw_circle_outline(f.hurt_center_x, f.hurt_center_y, pulse_r, ring_col, border_width=2.5)

    def _draw_attack_vfx(self):
        for f in self.fighters:
            if f.is_ko_waiting or f.stocks <= 0 or not f.is_attacking:
                continue
            dkey = "RIGHT" if f.facing_right else "LEFT"
            frames = f.vfx[dkey][f.attack_vfx_key]
            tex = frames[min(f.attack_texture_index, len(frames) - 1)]
            w_spec = f.get_weapon_spec()

            if w_spec.vertical_mode in ("UP", "DOWN"):
                vx = f.hurt_center_x
                vy = f.hurt_center_y + w_spec.vfx_offset_y
            else:
                reach = ATTACK_REACH * w_spec.vfx_reach_mult
                vx = f.hurt_center_x + (reach if f.facing_right else -reach)
                vy = f.hurt_center_y + w_spec.vfx_offset_y

            arcade.draw_texture_rect(tex, arcade.XYWH(vx, vy, w_spec.vfx_size, w_spec.vfx_size))

    def on_mouse_motion(self, x: float, y: float, dx: float, dy: float):
        if self.is_paused or self.game_state == "OVER":
            vx, vy = _to_virtual(self.window, x, y)
            self.hud.hovered_action = self.hud.get_overlay_action_at(vx, vy, self.is_paused, self.game_state)
        else:
            self.hud.hovered_action = None

    def on_mouse_press(self, x: float, y: float, button: int, modifiers: int):
        if button != arcade.MOUSE_BUTTON_LEFT:
            return
        if self.is_paused or self.game_state == "OVER":
            vx, vy = _to_virtual(self.window, x, y)
            action = self.hud.get_overlay_action_at(vx, vy, self.is_paused, self.game_state)
            if action:
                self._execute_overlay_action(action)

    def _apply_key_press_to_fighter(self, f: Fighter, key: int, ctrl: dict):
        if key == ctrl["left"]:
            f.move_left = True
        elif key == ctrl["right"]:
            f.move_right = True
        elif key == ctrl["up"]:
            f.up_held = True
            f.jump_pressed = True
            f.jump_held = True
        elif key == ctrl["jump"]:
            f.jump_pressed = True
            f.jump_held = True
        elif key == ctrl["down"]:
            f.crouching = True
        elif key == ctrl["attack"]:
            f.attack_pressed = True
        elif key == ctrl["heavy"]:
            f.charge_pressed = True
            f.charge_held = True
        elif key == ctrl["shield"]:
            f.shield_held = True
            f.trigger_tech_window()

    def _apply_key_release_to_fighter(self, f: Fighter, key: int, ctrl: dict):
        if key == ctrl["left"]:
            f.move_left = False
        elif key == ctrl["right"]:
            f.move_right = False
        elif key == ctrl["up"]:
            f.up_held = False
            f.jump_held = False
        elif key == ctrl["jump"]:
            f.jump_held = False
        elif key == ctrl["down"]:
            f.crouching = False
        elif key == ctrl["heavy"]:
            f.charge_held = False
        elif key == ctrl["shield"]:
            f.shield_held = False

    def on_key_press(self, key: int, modifiers: int):
        if key == arcade.key.F1:
            config.DEBUG_HITBOXES = not config.DEBUG_HITBOXES
            return

        if key == arcade.key.ESCAPE and self.game_state == "PLAYING":
            self.is_paused = not self.is_paused
            self.hud.hovered_action = None
            if self.is_paused:
                self._clear_fighter_inputs()
            return

        if self.is_paused or self.game_state == "OVER":
            if self.is_paused and key == arcade.key.S:
                self._execute_overlay_action("settings")
            elif key == arcade.key.R:
                self._execute_overlay_action("restart")
            elif key == arcade.key.C:
                self._execute_overlay_action("char_select")
            elif key == arcade.key.Q:
                self._execute_overlay_action("main_menu")
            return

        net = getattr(self.window, "net", None)
        if net is not None and net.player_slot is not None and 1 <= net.player_slot <= len(self.fighters):
            self._apply_key_press_to_fighter(self.fighters[net.player_slot - 1], key, SETTINGS.p1_controls)
            return

        self._apply_key_press_to_fighter(self.p1, key, SETTINGS.p1_controls)
        if len(self.fighters) >= 2:
            self._apply_key_press_to_fighter(self.p2, key, SETTINGS.p2_controls)

    def on_key_release(self, key: int, modifiers: int):
        net = getattr(self.window, "net", None)
        if net is not None and net.player_slot is not None and 1 <= net.player_slot <= len(self.fighters):
            self._apply_key_release_to_fighter(self.fighters[net.player_slot - 1], key, SETTINGS.p1_controls)
            return

        self._apply_key_release_to_fighter(self.p1, key, SETTINGS.p1_controls)
        if len(self.fighters) >= 2:
            self._apply_key_release_to_fighter(self.p2, key, SETTINGS.p2_controls)