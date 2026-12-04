import arcade
from config import (
    COLOR_GOLD,
    COLOR_TEXT,
    COLOR_TEXT_DIM,
    MAX_FRAME_TIME,
    WINDOW_HEIGHT,
    WINDOW_WIDTH,
)
from stage import HolidayStage  # match your existing import

from .common import (
    _begin_frame,
    _draw_stage_with_optional_bloom,
    _end_frame,
    _in_box,
    _to_virtual,
)
from .online_helpers import stop_online_client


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
            from .character_select import CharacterSelectView
            self.window.show_view(CharacterSelectView())
        elif choice == "ONLINE MULTIPLAYER":
            from .online_menu import OnlineMenuView
            self.window.show_view(OnlineMenuView())
        elif choice == "SETTINGS":
            from .settings import SettingsView
            self.window.show_view(SettingsView())
        else:
            stop_online_client(self.window)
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