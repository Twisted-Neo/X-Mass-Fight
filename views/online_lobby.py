import arcade
from config import (
    COLOR_GOLD,
    COLOR_TEXT,
    COLOR_TEXT_DIM,
    MAX_FRAME_TIME,
    PLAYER_COLORS,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from fighters import CHARACTER_ROSTER, get_fighter_animations  # match your existing import
from online_client import OnlineClient
from stage import HolidayStage  # match your existing import

from .common import (
    _begin_frame,
    _draw_stage_with_optional_bloom,
    _end_frame,
    _in_box,
    _to_virtual,
    draw_ui_button,
    get_roster_preview_texture,
)
from .online_helpers import (
    ensure_online_client,
    extract_relay_message,
    format_server_error,
    normalize_room_players,
)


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
            self.players = normalize_room_players(room)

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
        self.client = ensure_online_client(self.window, force_reconnect=False)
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
        from .fight import FightView

        num_players = max(2, min(4, len(char_ids)))
        p1_cid = char_ids[0] if len(char_ids) > 0 else CHARACTER_ROSTER[0].char_id
        p2_cid = char_ids[1] if len(char_ids) > 1 else CHARACTER_ROSTER[1 % len(CHARACTER_ROSTER)].char_id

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
        from .online_menu import OnlineMenuView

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
                from .online_menu import OnlineMenuView
                self.window.show_view(OnlineMenuView(initial_error="Host closed the room", player_name=self.player_name))
                return

            elif mtype == "disconnected":
                from .online_menu import OnlineMenuView
                self.window.show_view(OnlineMenuView(initial_error="Connection timed out", player_name=self.player_name))
                return

            elif mtype == "error":
                self._set_notice(format_server_error(msg))

            else:
                sender_id, payload = extract_relay_message(msg)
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

    def on_draw(self):
        self.clear()
        _begin_frame(self.window)
        _draw_stage_with_optional_bloom(self.window, self.stage)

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
            draw_ui_button(self.vis_toggle_box, self.hovered_key == "vis_toggle")
            self.vis_lbl.text = "VISIBILITY: PUBLIC" if self.is_public else "VISIBILITY: PRIVATE"
            self.vis_lbl.color = (115, 235, 155, 255) if self.is_public else COLOR_GOLD
            self.vis_lbl.draw()

            can_dec = self.max_players > max(2, len(self.players))
            can_inc = self.max_players < 4
            draw_ui_button(self.max_minus_box, self.hovered_key == "max_minus" and can_dec, disabled=not can_dec)
            draw_ui_button(self.max_plus_box, self.hovered_key == "max_plus" and can_inc, disabled=not can_inc)
            self.max_minus_lbl.draw()
            self.max_val_lbl.text = f"MAX {self.max_players}"
            self.max_val_lbl.draw()
            self.max_plus_lbl.draw()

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

            tex = get_roster_preview_texture(spec.char_id, get_fighter_animations)
            if tex is not None:
                arcade.draw_texture_rect(tex, arcade.XYWH(cx, cy + 12.0, 148.0, 148.0))
            else:
                arcade.draw_circle_filled(cx, cy + 12.0, 48.0, PLAYER_COLORS[i])

            self.card_char_lbls[i].text = getattr(spec, "display_name", spec.char_id)
            self.card_char_lbls[i].draw()

            if is_local:
                draw_ui_button(self.prev_char_boxes[i], self.hovered_key == f"prev_{i}")
                draw_ui_button(self.next_char_boxes[i], self.hovered_key == f"next_{i}")
                self.arrow_l_lbls[i].draw()
                self.arrow_r_lbls[i].draw()

            is_ready = bool(st.get("ready", False))
            self.card_ready_lbls[i].text = "READY" if is_ready else "SELECTING..."
            self.card_ready_lbls[i].color = (110, 238, 148, 255) if is_ready else COLOR_TEXT_DIM
            self.card_ready_lbls[i].draw()

        draw_ui_button(self.leave_box, self.hovered_key == "leave")
        self.leave_lbl.draw()

        local_ready = bool(self.slot_state.get(self.local_pid, {}).get("ready", False))
        draw_ui_button(self.ready_box, self.hovered_key == "ready", primary=local_ready)
        self.ready_lbl.text = "READY!" if local_ready else "READY UP"
        self.ready_lbl.color = (20, 24, 34, 255) if local_ready else COLOR_TEXT
        self.ready_lbl.draw()

        if self.is_host:
            can_start = len(self.players) >= 2
            draw_ui_button(self.start_box, self.hovered_key == "start" and can_start, primary=True, disabled=not can_start)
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