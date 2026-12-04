"""FightView — the two-player (up to four-player) match view.

Holds the world camera, GUI camera, combat loop, hit resolution, blast-zone
checks, and the pause / victory overlays. Also owns the PLAY_AREA_* bounds,
which were module-level in the old views.py but are only used here.
"""

import math
import random

import arcade

from .common import (
    _begin_frame,
    _end_frame,
    _to_virtual,
    get_bloom_renderer,
)
# TODO: adjust these import paths to match your project layout
from .. import config
from ..constants import (
    WINDOW_WIDTH, WINDOW_HEIGHT, MAX_FRAME_TIME,
    CAMERA_Y_BIAS, CAMERA_PADDING_X, CAMERA_PADDING_Y,
    CAMERA_MIN_ZOOM, CAMERA_MAX_ZOOM, CAMERA_LERP_SPEED,
    PHYSICS_STEP, MAX_STEPS_PER_FRAME,
    KNOCKBACK_DAMAGE_SCALE, BASE_KNOCKBACK_X, BASE_KNOCKBACK_Y,
    SIDE_COMBO_KB_MULT, HITSTUN_BASE, INVINCIBLE_HIT_FRAMES,
    HIT_FLASH_FRAMES, IMPACT_FREEZE_FRAMES, HITSTOP_FRAMES,
    LAUNCH_SPEED_THRESHOLD, BOTTOM_BLAST_ZONE, SIDE_BLAST_ZONE,
    TOP_BLAST_ZONE, EXTREME_LAUNCH_KO_SPEED, KO_RESPAWN_DELAY_FRAMES,
    GAME_SET_DELAY_FRAMES, MAX_CHARGE_FRAMES, ATTACK_REACH,
    FIGHTER_HURTBOX_W, FIGHTER_HURTBOX_H, PLAYER_COLORS,
    COLOR_HIT_FLASH, COLOR_SHIELD, COLOR_SHIELD_RIM,
    COLOR_HURTBOX_DEBUG, COLOR_HITBOX_DEBUG,
)
from ..game_settings import SETTINGS
from ..characters import CHARACTER_ROSTER
from ..fighter import Fighter
from ..hud import MatchHUD
from ..effects import EffectSystem
from ..stage import HolidayStage


# Moved out of views.py — only FightView uses these
PLAY_AREA_MIN_X = 0.0
PLAY_AREA_MAX_X = float(WINDOW_WIDTH)
PLAY_AREA_MIN_Y = 0.0
PLAY_AREA_MAX_Y = float(WINDOW_HEIGHT)


class FightView(arcade.View):
    def __init__(self, p1_char_id: str = "Xteve", p2_char_id: str = "Xanta", num_players: int = 2):
        super().__init__()
        self.num_players = max(2, min(4, num_players))
        roster_ids = [c.char_id for c in CHARACTER_ROSTER]
        default_ids = [p1_char_id, p2_char_id, roster_ids[2 % len(roster_ids)], roster_ids[0]]
        self.char_ids = default_ids[:self.num_players]

        self.stage = HolidayStage(include_platforms=True, snow_count=120)
        self.effects = EffectSystem()
        self.world_camera = arcade.Camera2D()
        self.gui_camera = arcade.Camera2D()
        self.hud = MatchHUD(num_players=self.num_players)
        self.player_tags = [
            arcade.Text(f"P{i + 1}", 0, 0, PLAYER_COLORS[i], 14, anchor_x="center", bold=True)
            for i in range(self.num_players)
        ]
        self.setup()

    @property
    def p1(self) -> Fighter:
        return self.fighters[0]

    @property
    def p2(self) -> Fighter:
        return self.fighters[1]

    def _sync_camera_viewports(self, virtual_capture: bool = False):
        if self.window is None:
            return
        if virtual_capture:
            vp = arcade.LBWH(0, 0, WINDOW_WIDTH, WINDOW_HEIGHT)
        elif hasattr(self.window, "get_active_viewport"):
            vp = self.window.get_active_viewport()
        else:
            fb_w, fb_h = self.window.get_framebuffer_size()
            vp = getattr(self.window, "viewport_rect", arcade.LBWH(0, 0, fb_w, fb_h))

    def _clear_fighter_inputs(self):
        for f in self.fighters:
            f.move_left = False
            f.move_right = False
            f.up_held = False
            f.crouching = False
            f.jump_pressed = False
            f.jump_held = False
            f.attack_pressed = False
            f.charge_pressed = False
            f.charge_held = False
            f.shield_held = False

    def _pack_fighter_inputs(self, f: Fighter) -> dict:
        return {
            "ml": f.move_left,
            "mr": f.move_right,
            "up": f.up_held,
            "cr": f.crouching,
            "jp": f.jump_pressed,
            "jh": f.jump_held,
            "ap": f.attack_pressed,
            "cp": f.charge_pressed,
            "ch": f.charge_held,
            "sh": f.shield_held,
        }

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
        # Lazy import to avoid circular dependency with views.character_select
        from .character_select import CharacterSelectView
        ids = [c.char_id for c in CHARACTER_ROSTER]
        i1 = ids.index(self.char_ids[0]) if self.char_ids[0] in ids else 0
        i2 = ids.index(self.char_ids[1]) if self.char_ids[1] in ids else 1
        self.window.show_view(CharacterSelectView(p1_index=i1, p2_index=i2))

    def _execute_overlay_action(self, action: str):
        if action == "resume":
            self.is_paused = False
            self.hud.hovered_action = None
        elif action == "settings":
            # Lazy import to avoid circular dependency with views.settings
            from .settings import SettingsView
            self.window.show_view(SettingsView(return_view=self))
        elif action == "restart":
            self.setup()
        elif action == "char_select":
            self._open_char_select()
        elif action == "hitboxes":
            config.DEBUG_HITBOXES = not config.DEBUG_HITBOXES
        elif action == "main_menu":
            # Lazy import to avoid circular dependency with views.title
            from .title import TitleView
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
        _begin_frame(self.window)
        cam_bounds = self._get_camera_world_bounds()
        bloom = get_bloom_renderer(self.window) if getattr(SETTINGS, "bloom_enabled", True) else None

        if bloom and bloom.available:
            self._sync_camera_viewports(virtual_capture=True)
            with bloom.capture():
                self._draw_world_pass(cam_bounds)
            if getattr(self.window, "_capturing_rt", False) and getattr(self.window, "_rt_fbo", None) is not None:
                self.window._rt_fbo.use()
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
        _end_frame(self.window)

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