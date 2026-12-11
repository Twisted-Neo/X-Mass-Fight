import arcade

from config import COLOR_GOLD, WINDOW_WIDTH, WINDOW_HEIGHT
from settings import SETTINGS
from bloom import get_bloom_renderer
from stage import HolidayStage


def _begin_frame(window: arcade.Window):
    if hasattr(window, "begin_scene_capture"):
        window.begin_scene_capture()


def _end_frame(window: arcade.Window):
    if hasattr(window, "end_scene_capture"):
        window.end_scene_capture()


def _activate_default_camera(window: arcade.Window):
    """Resets the camera to the standard 1920x1080 virtual canvas."""
    if hasattr(window, "sync_default_camera"):
        window.sync_default_camera()
    window.default_camera.use()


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


def draw_ui_button(box, hovered: bool, primary: bool = False, disabled: bool = False):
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


def draw_input_box(box, active: bool):
    cx, cy, bw, bh = box
    fill = (22, 32, 52, 245) if active else (16, 23, 38, 225)
    rim = COLOR_GOLD if active else (95, 120, 162, 175)
    arcade.draw_rect_filled(arcade.XYWH(cx, cy, bw, bh), fill)
    arcade.draw_rect_outline(arcade.XYWH(cx, cy, bw, bh), rim, border_width=2)


def get_roster_preview_texture(char_id: str, get_fighter_animations_fn):
    """Best-effort idle preview texture for lobby character cards."""
    try:
        anims = get_fighter_animations_fn(char_id)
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