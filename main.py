"""Entry point for X-Mass-Fight: Holiday Brawl."""

import ctypes
import sys

if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

import arcade

from config import WINDOW_HEIGHT, WINDOW_TITLE, WINDOW_WIDTH
from online_client import OnlineClient
from settings import SETTINGS
from views import OnlineLobbyView, TitleView


class XMassFightWindow(arcade.Window):
    def __init__(self, net_node: OnlineClient | None = None):
        init_w, init_h = SETTINGS.resolution
        super().__init__(
            init_w, init_h, WINDOW_TITLE,
            resizable=True, vsync=True,
            fullscreen=False,
        )
        self.set_minimum_size(640, 360)
        self.net = net_node
        self._last_fb_size = (0, 0)
        self._last_render_key = None
        self.viewport_rect = arcade.LBWH(0, 0, *self.get_framebuffer_size())

        self._rt_size = (0, 0)
        self._rt_tex = None
        self._rt_fbo = None
        self._capturing_rt = False

        SETTINGS.apply_display(self)

    def on_close(self):
        if self.net is not None:
            self.net.stop()
        super().on_close()

    def _target_render_resolution(self) -> tuple[int, int]:
        if SETTINGS.display_mode == "borderless":
            fb_w, fb_h = self.get_framebuffer_size()
            return max(1, fb_w), max(1, fb_h)
        rw, rh = SETTINGS.resolution
        return max(1, int(rw)), max(1, int(rh))

    def _ensure_render_target(self):
        rw, rh = self._target_render_resolution()
        if self._rt_fbo is not None and self._rt_size == (rw, rh):
            return
        self._rt_size = (rw, rh)
        self._rt_tex = self.ctx.texture((rw, rh), components=4)
        # Use LINEAR for smooth upscaling or NEAREST for sharp pixel-art scaling
        self._rt_tex.filter = (self.ctx.NEAREST, self.ctx.NEAREST)
        self._rt_fbo = self.ctx.framebuffer(color_attachments=[self._rt_tex])

    def get_active_viewport(self) -> arcade.Viewport:
        if self._capturing_rt and self._rt_size[0] > 0:
            return arcade.LBWH(0, 0, self._rt_size[0], self._rt_size[1])
        return self.viewport_rect
    
    def begin_scene_capture(self):
        """Routes view rendering into the offscreen FBO matching SETTINGS.resolution."""
        self._ensure_render_target()
        self._capturing_rt = True
        rw, rh = self._rt_size
        self._rt_fbo.use()
        self._rt_fbo.clear(color=(0, 0, 0, 255))
        self.ctx.viewport = (0, 0, rw, rh)
        self.ctx.projection_2d = (0.0, float(WINDOW_WIDTH), 0.0, float(WINDOW_HEIGHT))

    def end_scene_capture(self):
        """Blits the resolution-scaled offscreen FBO onto the physical window/fullscreen surface."""
        self._capturing_rt = False
        fb_w, fb_h = self.get_framebuffer_size()
        self.use()
        self.ctx.viewport = (0, 0, fb_w, fb_h)
        self.clear(color=(0, 0, 0, 255))

        vp = self.viewport_rect
        self.ctx.viewport = (int(vp.left), int(vp.bottom), int(vp.width), int(vp.height))
        self._rt_tex.use(0)
        self._rt_prog["u_tex"] = 0
        self._rt_quad.render(self._rt_prog)
        self.ctx.viewport = (0, 0, fb_w, fb_h)

    def sync_default_camera(self):
        """Locks projection to 1920x1080 logical coordinates."""
        if self._capturing_rt:
            rw, rh = self._rt_size
            self.ctx.viewport = (0, 0, rw, rh)
            self.ctx.projection_2d = (0.0, float(WINDOW_WIDTH), 0.0, float(WINDOW_HEIGHT))
            return

        fb_w, fb_h = self.get_framebuffer_size()
        if self._current_render_key(fb_w, fb_h) != self._last_render_key and fb_w > 0 and fb_h > 0:
            self.update_viewport(fb_w, fb_h)
            return

        vp = self.viewport_rect
        self.ctx.viewport = (int(vp.left), int(vp.bottom), int(vp.width), int(vp.height))
        self.ctx.projection_2d = (0.0, float(WINDOW_WIDTH), 0.0, float(WINDOW_HEIGHT))
    
        if not hasattr(self, "_rt_quad"):
            self._rt_quad = arcade.gl.geometry.quad_2d_fs()
            self._rt_prog = self.ctx.program(
                vertex_shader="""
                #version 330
                in vec2 in_vert;
                in vec2 in_uv;
                out vec2 v_uv;
                void main() {
                    gl_Position = vec4(in_vert, 0.0, 1.0);
                    v_uv = in_uv;
                }
                """,
                fragment_shader="""
                #version 330
                uniform sampler2D u_tex;
                in vec2 v_uv;
                out vec4 f_color;
                void main() {
                    f_color = texture(u_tex, v_uv);
                }
                """,
            )

    def _current_render_key(self, fb_w: int, fb_h: int):
        return (fb_w, fb_h, SETTINGS.display_mode, SETTINGS.resolution)

    def screen_to_virtual(self, x: float, y: float) -> tuple[float, float]:
        """Maps window mouse coordinates into the 1920x1080 virtual canvas."""
        fb_w, fb_h = self.get_framebuffer_size()
        scale_x = fb_w / max(1, self.width)
        scale_y = fb_h / max(1, self.height)
        fx = x * scale_x
        fy = y * scale_y

        vp = self.viewport_rect
        vx = ((fx - vp.left) / max(1.0, vp.width)) * WINDOW_WIDTH
        vy = ((fy - vp.bottom) / max(1.0, vp.height)) * WINDOW_HEIGHT
        return vx, vy

    def update_viewport(self, fb_w: int, fb_h: int):
        """Fills the physical window/monitor while preserving 16:9 aspect ratio."""
        self._last_fb_size = (fb_w, fb_h)
        self._last_render_key = self._current_render_key(fb_w, fb_h)

        target_aspect = WINDOW_WIDTH / WINDOW_HEIGHT
        win_aspect = max(1, fb_w) / max(1, fb_h)

        if win_aspect > target_aspect:
            vp_h = fb_h
            vp_w = int(round(fb_h * target_aspect))
        else:
            vp_w = fb_w
            vp_h = int(round(fb_w / target_aspect))

        vp_x = (fb_w - vp_w) // 2
        vp_y = (fb_h - vp_h) // 2

        self.viewport_rect = arcade.LBWH(vp_x, vp_y, vp_w, vp_h)
        self.sync_default_camera()

        if isinstance(self.current_view, arcade.View) and hasattr(self.current_view, "_sync_camera_viewports"):
            self.current_view._sync_camera_viewports()

    def on_resize(self, width: int, height: int):
        fb_w, fb_h = self.get_framebuffer_size()
        self.update_viewport(fb_w, fb_h)

        if self.current_view is not None:
            self.current_view.on_resize(width, height)


def main():
    # The old P2P command-line arguments (host/join) are no longer used.
    # You will now connect to matches using the OnlineMenuView inside the game.
    net_node = None
    
    window = XMassFightWindow(net_node=net_node)
    
    # Launch TitleView. If a network connection is active, route to OnlineLobbyView.
    if net_node is not None:
        window.show_view(OnlineLobbyView())
    else:
        window.show_view(TitleView())
        
    arcade.run()


if __name__ == "__main__":
    main()