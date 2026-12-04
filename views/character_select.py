"""CharacterSelectView — 2-player Smash-style character selection."""

import arcade

from .common import (
    _begin_frame,
    _end_frame,
    _to_virtual,
    _in_box,
    _draw_stage_with_optional_bloom,
)
# TODO: adjust these to match your project layout
from ..constants import (
    WINDOW_WIDTH, WINDOW_HEIGHT, MAX_FRAME_TIME,
    COLOR_GOLD, COLOR_TEXT, COLOR_TEXT_DIM,
    COLOR_HUD_BG, COLOR_HUD_P1, COLOR_HUD_P2,
)
from ..game_settings import SETTINGS
from ..controls import key_name
from ..characters import CHARACTER_ROSTER
from ..animations import get_fighter_animations
from ..stage import HolidayStage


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

    # ---------- helpers ----------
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
        # Lazy imports to avoid circular dependencies with views.fight / views.title
        from .fight import FightView
        p1_id = self.roster[self.p1_idx].char_id
        p2_id = self.roster[self.p2_idx].char_id
        self.window.show_view(FightView(p1_char_id=p1_id, p2_char_id=p2_id))

    # ---------- draw ----------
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

    # ---------- input ----------
    def on_key_press(self, key: int, modifiers: int):
        if key == arcade.key.ESCAPE:
            from .title import TitleView  # lazy import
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
            from .title import TitleView  # lazy import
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