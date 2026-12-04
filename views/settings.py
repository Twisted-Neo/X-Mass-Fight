"""SettingsView — display mode, resolution, bloom, keybinds, and preset management."""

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
from ..game_settings import (
    SETTINGS, ACTION_SPECS, DISPLAY_MODES,
    MAX_PRESET_NAME_LEN, get_available_resolutions,
)
from ..controls import key_name
from ..stage import HolidayStage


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
        self.selected_col = 0
        self.preset_action_idx = 0
        self.listening = False

        self.naming_player: int | None = None
        self.naming_text: str = ""
        self.naming_is_default: bool = False
        self.cursor_timer: float = 0.0
        self.modal_hover_btn: int | None = None

        self.header = arcade.Text(
            "SETTINGS", WINDOW_WIDTH * 0.5, WINDOW_HEIGHT - 68, COLOR_GOLD,
            font_size=48, anchor_x="center", bold=True,
        )
        self.status_lbl = arcade.Text(
            "Configure graphics, display, and control presets — changes save automatically to settings.json",
            WINDOW_WIDTH * 0.5, WINDOW_HEIGHT - 108, COLOR_TEXT_DIM,
            font_size=16, anchor_x="center",
        )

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

        self.p1_box = (WINDOW_WIDTH * 0.295, 456.0, 755.0, 608.0)
        self.p2_box = (WINDOW_WIDTH * 0.705, 456.0, 755.0, 608.0)
        self.lbl_p1_head = arcade.Text("PLAYER 1 CONTROLS", self.p1_box[0], 726.0, COLOR_HUD_P1, 22, anchor_x="center", bold=True)
        self.lbl_p2_head = arcade.Text("PLAYER 2 CONTROLS", self.p2_box[0], 726.0, COLOR_HUD_P2, 22, anchor_x="center", bold=True)

        self.preset_select_y = 680.0
        self.p1_preset_row_box = (self.p1_box[0], self.preset_select_y + 6.0, self.p1_box[2] - 44.0, 36.0)
        self.p2_preset_row_box = (self.p2_box[0], self.preset_select_y + 6.0, self.p2_box[2] - 44.0, 36.0)
        self.lbl_p1_preset_tag = arcade.Text("Preset", self.p1_box[0] - 335.0, self.preset_select_y, COLOR_TEXT_DIM, 18, bold=True)
        self.lbl_p1_preset_val = arcade.Text("", self.p1_box[0] + 335.0, self.preset_select_y, COLOR_GOLD, 18, anchor_x="right", bold=True)
        self.lbl_p2_preset_tag = arcade.Text("Preset", self.p2_box[0] - 335.0, self.preset_select_y, COLOR_TEXT_DIM, 18, bold=True)
        self.lbl_p2_preset_val = arcade.Text("", self.p2_box[0] + 335.0, self.preset_select_y, COLOR_GOLD, 18, anchor_x="right", bold=True)

        self.preset_btn_y = 636.0
        self.p1_save_box = (self.p1_box[0] - 115.0, self.preset_btn_y, 220.0, 32.0)
        self.p1_del_box = (self.p1_box[0] + 150.0, self.preset_btn_y, 180.0, 32.0)
        self.p2_save_box = (self.p2_box[0] - 115.0, self.preset_btn_y, 220.0, 32.0)
        self.p2_del_box = (self.p2_box[0] + 150.0, self.preset_btn_y, 180.0, 32.0)

        self.lbl_p1_save = arcade.Text("+ SAVE NEW", self.p1_save_box[0], self.preset_btn_y, COLOR_TEXT, 14, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_p1_del = arcade.Text("DELETE", self.p1_del_box[0], self.preset_btn_y, COLOR_TEXT_DIM, 14, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_p2_save = arcade.Text("+ SAVE NEW", self.p2_save_box[0], self.preset_btn_y, COLOR_TEXT, 14, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_p2_del = arcade.Text("DELETE", self.p2_del_box[0], self.preset_btn_y, COLOR_TEXT_DIM, 14, anchor_x="center", anchor_y="center", bold=True)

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

        self.reset_btn_box = (WINDOW_WIDTH * 0.36, 100.0, 420.0, 48.0)
        self.back_btn_box = (WINDOW_WIDTH * 0.64, 100.0, 420.0, 48.0)
        self.lbl_reset = arcade.Text("RESET TO DEFAULTS", self.reset_btn_box[0], 100.0, COLOR_TEXT, 19, anchor_x="center", anchor_y="center", bold=True)
        self.lbl_back = arcade.Text("SAVE & BACK", self.back_btn_box[0], 100.0, COLOR_TEXT, 19, anchor_x="center", anchor_y="center", bold=True)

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

    # ---------- helpers ----------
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
            # Lazy import to avoid a circular dependency with views.title
            from .title import TitleView
            self.window.show_view(TitleView())

    # ---------- lifecycle ----------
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

    # ---------- input ----------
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