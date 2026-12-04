import random
import arcade
from config import (
    COLOR_GOLD,
    COLOR_TEXT,
    COLOR_TEXT_DIM,
    MAX_FRAME_TIME,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from online_client import OnlineClient
from stage import HolidayStage  # match your existing import

from .common import (
    _begin_frame,
    _draw_stage_with_optional_bloom,
    _end_frame,
    _in_box,
    _to_virtual,
    draw_input_box,
    draw_ui_button,
)
from .online_helpers import (
    ONLINE_TIMEOUT_SECONDS,
    ROOM_REFRESH_INTERVAL,
    ensure_online_client,
    format_server_error,
    room_player_count,
)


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

        self.active_field: str | None = None
        self.hovered_key: str | None = None
        self.cursor_blink = 0.0

        self.rooms: list[dict] = []
        self.selected_room_idx: int = -1
        self.scroll_offset: int = 0
        self.refresh_timer: float = 0.0

        self.pending_action: str | None = None
        self.pending_timer: float = 0.0
        self.error_msg: str = initial_error
        self.error_timer: float = 6.0 if initial_error else 0.0

        self._build_layout()
        self._build_texts()

    def _build_layout(self):
        w, h = float(WINDOW_WIDTH), float(WINDOW_HEIGHT)
        margin = w * 0.045
        gap = w * 0.025

        self.top_bar_y = h - 54.0
        self.name_box = (w * 0.56, self.top_bar_y, 240.0, 38.0)
        self.reconnect_box = (w - margin - 72.0, self.top_bar_y, 144.0, 36.0)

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
        self.client = ensure_online_client(self.window, force_reconnect=False)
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
                from .online_lobby import OnlineLobbyView
                self.pending_action = None
                room = msg.get("room", {})
                self.window.show_view(OnlineLobbyView(room_data=room, player_name=self.player_name))
                return

            elif mtype == "error":
                self.pending_action = None
                self._set_error(format_server_error(msg))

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

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)

        caret = "|" if int(self.cursor_blink * 2.2) % 2 == 0 else ""

        arcade.draw_rect_filled(
            arcade.XYWH(WINDOW_WIDTH * 0.5, self.top_bar_y, WINDOW_WIDTH, 66.0),
            (12, 18, 32, 215),
        )
        self.title_lbl.draw()
        self.name_tag_lbl.draw()
        draw_input_box(self.name_box, self.active_field == "player_name")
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

        draw_ui_button(self.reconnect_box, self.hovered_key == "reconnect")
        self.reconnect_lbl.draw()

        for panel in (self.browser_panel, self.host_panel, self.join_panel):
            px, py, pw, ph = panel
            arcade.draw_rect_filled(arcade.XYWH(px, py, pw, ph), (14, 20, 36, 220))
            arcade.draw_rect_outline(arcade.XYWH(px, py, pw, ph), (92, 120, 168, 170), border_width=2)

        self.browser_title_lbl.draw()
        draw_ui_button(self.refresh_box, self.hovered_key == "refresh", disabled=not connected)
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
                count = room_player_count(room)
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
                draw_ui_button(
                    self.room_join_boxes[i],
                    hovered=(self.hovered_key == f"join_{i}" and can_join),
                    primary=can_join,
                    disabled=not can_join,
                )
                self.row_btn_lbls[i].text = "FULL" if full else ("BUSY" if in_match else "JOIN")
                self.row_btn_lbls[i].color = (20, 24, 34, 255) if can_join else COLOR_TEXT_DIM
                self.row_btn_lbls[i].draw()

        self.host_title_lbl.draw()
        self.room_name_tag_lbl.draw()
        draw_input_box(self.room_name_box, self.active_field == "room_name")
        self.room_name_val_lbl.text = self.room_name + (caret if self.active_field == "room_name" else "")
        self.room_name_val_lbl.draw()

        self.max_tag_lbl.draw()
        draw_ui_button(self.max_minus_box, self.hovered_key == "max_minus", disabled=self.host_max_players <= 2)
        draw_ui_button(self.max_plus_box, self.hovered_key == "max_plus", disabled=self.host_max_players >= 4)
        self.max_minus_lbl.draw()
        self.max_val_lbl.text = str(self.host_max_players)
        self.max_val_lbl.draw()
        self.max_plus_lbl.draw()

        self.vis_tag_lbl.draw()
        draw_ui_button(self.visibility_box, self.hovered_key == "visibility")
        self.vis_val_lbl.text = "PUBLIC (LISTED)" if self.host_is_public else "PRIVATE (CODE)"
        self.vis_val_lbl.color = (115, 235, 155, 255) if self.host_is_public else COLOR_GOLD
        self.vis_val_lbl.draw()

        can_host = connected and self.pending_action is None
        draw_ui_button(self.host_btn_box, self.hovered_key == "host_btn" and can_host, primary=True, disabled=not can_host)
        self.host_btn_lbl.text = "CREATING..." if self.pending_action == "creating" else "HOST ROOM"
        self.host_btn_lbl.color = (20, 24, 34, 255) if can_host else COLOR_TEXT_DIM
        self.host_btn_lbl.draw()

        self.join_title_lbl.draw()
        draw_input_box(self.code_input_box, self.active_field == "room_code")
        if self.room_code_input or self.active_field == "room_code":
            self.code_val_lbl.text = self.room_code_input + (caret if self.active_field == "room_code" else "")
            self.code_val_lbl.color = COLOR_GOLD
        else:
            self.code_val_lbl.text = "ABCDE"
            self.code_val_lbl.color = (110, 124, 150, 180)
        self.code_val_lbl.draw()

        can_code_join = connected and len(self.room_code_input) == 5 and self.pending_action is None
        draw_ui_button(
            self.code_join_box,
            self.hovered_key == "code_join" and can_code_join,
            primary=can_code_join,
            disabled=not can_code_join,
        )
        self.code_join_lbl.text = "JOINING..." if self.pending_action == "joining" else "JOIN ROOM"
        self.code_join_lbl.color = (20, 24, 34, 255) if can_code_join else COLOR_TEXT_DIM
        self.code_join_lbl.draw()

        draw_ui_button(self.back_box, self.hovered_key == "back")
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
            from .title import TitleView
            self.window.show_view(TitleView())
        elif hit == "reconnect":
            self.client = ensure_online_client(self.window, force_reconnect=True)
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
                from .title import TitleView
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