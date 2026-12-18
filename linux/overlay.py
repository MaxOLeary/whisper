"""Mac pill and card, drawn into the tray's Wayland buffer.

Sizes and motion follow Panel.swift. Logical pixels, origin top-left.
Cairo is imported only while painting so --check does not need it.
"""

from __future__ import annotations

import math

PILL_W = 132
PILL_H = 48
CARD_W = 376
CARD_H = 106
CARD_RADIUS = 28
# Draw-time only. Stored levels stay as the audio left them.
WAVE_GAIN = 1.8
GLASS_ALPHA = 0.70
# Recording card only. Idle pill and hints stay on GLASS_ALPHA.
CARD_GLASS_ALPHA = 0.90
# Band above the footer. The footer word sits on the left.
CARD_WAVE_TOP = 8.0
CARD_WAVE_SLOT = 66.0
IDLE_INSET = 3
TOP_INSET = 5
CORAL = (0xEF / 255, 0x5B / 255, 0x4A / 255)
GLYPH = (
    (287, 292, 440),
    (391, 530, 202),
    (495, 362, 291),
    (599, 530, 202),
    (703, 292, 440),
)
HINT_W = {0: 108, 1: 176, 2: 148}
HINT_H = 30


def pill_size(state: str, mini: bool) -> tuple[float, float]:
    if state == "idle":
        return 44, 6
    if state in ("action", "rec"):
        return 116, 38
    if state == "mini":
        return 54, 22
    return pill_size("mini" if mini else "rec", mini)


def pill_shape(state: str, mini: bool) -> tuple[float, float, float, float]:
    width, height = pill_size(state, mini)
    inset = IDLE_INSET if state == "idle" else TOP_INSET
    x = round((PILL_W - width) / 2)
    return float(x), float(inset), float(width), float(height)


def morph_ease(t: float, soft: bool, dur: float) -> float:
    """Hover-open spring, or ease-in-out cubic. t is 0..1."""
    if soft:
        zeta = 0.716
        omega = 16.0
        wd = omega * math.sqrt(1 - zeta * zeta)
        sec = t * dur
        env = math.exp(-zeta * omega * sec)
        return 1 - env * (math.cos(wd * sec) + (zeta * omega / wd) * math.sin(wd * sec))
    if t < 0.5:
        return 4 * t * t * t
    return 1 - ((-2 * t + 2) ** 3) / 2


def _lerp(a: float, b: float, e: float) -> float:
    return a + (b - a) * e


def lerp_rect(a, b, e: float):
    return (
        _lerp(a[0], b[0], e),
        _lerp(a[1], b[1], e),
        _lerp(a[2], b[2], e),
        _lerp(a[3], b[3], e),
    )


def _near(a, b, tol: float = 0.5) -> bool:
    return all(abs(a[i] - b[i]) < tol for i in range(4))


def _contains(rect, point) -> bool:
    if point is None or rect is None:
        return False
    x, y = point
    rx, ry, rw, rh = rect
    return rx <= x < rx + rw and ry <= y < ry + rh


def _input_box(hit, offset, width, height):
    x0 = math.floor(offset[0] + hit[0])
    y0 = math.floor(offset[1] + hit[1])
    x1 = math.ceil(offset[0] + hit[0] + hit[2])
    y1 = math.ceil(offset[1] + hit[1] + hit[3])
    x0 = max(0, min(width - 1, x0))
    y0 = max(0, min(height - 1, y0))
    x1 = max(x0 + 1, min(width, x1))
    y1 = max(y0 + 1, min(height, y1))
    return (int(x0), int(y0), int(x1 - x0), int(y1 - y0))


def drag_global(origin_xy, local_xy) -> tuple[float, float]:
    """Screen position from the layer origin plus the surface-local point."""
    return (float(origin_xy[0]) + float(local_xy[0]), float(origin_xy[1]) + float(local_xy[1]))


def _drawn_height(level: float, full: float, slot: float, floor: float) -> float:
    capped = min(1.0, max(0.0, float(level)))
    span = max(float(floor), capped * float(full) * WAVE_GAIN)
    if slot > 0:
        span = min(float(slot), span)
    return span


def _busy_height(level: float, full: float, slot: float, floor: float) -> float:
    """Pasting ripple. No WAVE_GAIN. min(slot, max(floor, level * full))."""
    return min(float(slot), max(float(floor), float(level) * float(full)))


def _hit_pad(shape):
    x, y, w, h = shape
    x2, y2 = x - 12, y - 10
    w2, h2 = w + 24, h + 20
    x0 = max(0, x2)
    y0 = max(0, y2)
    x1 = min(PILL_W, x2 + w2)
    y1 = min(PILL_H, y2 + h2)
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


class Model:
    """Pill, card, morph, and clicks. No Wayland and no files."""

    def __init__(self) -> None:
        self.compact = True
        self.pill_mini = False
        self.card_origin = None
        self.had_origin = False
        self.phase = "idle"
        self.pill = "idle"
        self.morph_from_pill = "idle"
        self.morph_t = 1.0
        self.morphing = False
        self.shape = pill_shape("idle", False)
        self.hover = None
        self.hint = None
        self.panel_state = "wave"
        self.footer_dim = False
        self.bars: list[float] = []
        self.smooth = 0.0
        self.ticks = 0
        self.phase_angle = 0.0
        self.level = 0.0
        self.visible = False
        self.mode = "pill"
        self.alpha = 1.0
        self.screen = (1280, 800)
        self.offset = (0.0, 0.0)
        self.geom: dict = {"visible": False}
        self.request_toggle = False
        self._prefs_dirty: dict = {}
        self._saved: dict = {}
        self._morph_from = self.shape
        self._morph_to = self.shape
        self._morph_start = 0.0
        self._morph_dur = 0.28
        self._morph_soft = False
        self._outside_since = None
        self._hover_since = None
        self._press_kind = None
        self._press_pill = None
        self._press_local = None
        self._press_global = None
        self._press_origin = None
        self._dragging = False
        self._fade_out = None
        self._seen_phase = False
        self._settle_now = False

    def load_prefs(self, compact: bool, mini: bool, origin, had_compact: bool, had_mini: bool, had_origin: bool) -> None:
        self.compact = bool(compact)
        self.pill_mini = bool(mini)
        self.card_origin = origin
        self.had_origin = had_origin
        self._saved = {}
        if had_compact:
            self._saved["panelCompact"] = bool(compact)
        if had_mini:
            self._saved["pillMini"] = bool(mini)
        if had_origin and origin is not None:
            self._saved["panelOrigin"] = {"x": int(round(origin[0])), "y": int(round(origin[1]))}

    def pop_prefs(self) -> dict:
        dirty = self._prefs_dirty
        self._prefs_dirty = {}
        return dirty

    def pop_toggle(self) -> bool:
        value = self.request_toggle
        self.request_toggle = False
        return value

    def _mark(self, key: str, value) -> None:
        if key in self._saved and self._saved[key] == value:
            self._prefs_dirty.pop(key, None)
            return
        self._prefs_dirty[key] = value
        self._saved[key] = value

    def _set_mini(self, value: bool) -> None:
        if self.pill_mini == value:
            return
        self.pill_mini = value
        self._mark("pillMini", value)

    def live_level(self) -> float:
        return min(1.0, (max(0.0, self.smooth) * 1.35) ** 0.9)

    def black_k(self) -> float:
        to_idle = self.pill == "idle"
        from_idle = self.morph_from_pill == "idle"
        if to_idle:
            return 0.0 if from_idle else 1.0 - self.morph_t
        if from_idle:
            return self.morph_t
        return 1.0

    def shown(self) -> str:
        if self.pill == "idle":
            return self.morph_from_pill
        return self.pill

    def _target(self, state: str) -> tuple[float, float, float, float]:
        return pill_shape(state, self.pill_mini)

    def _pill_for_take(self) -> str:
        if self.phase == "busy":
            return "busy"
        if self.phase == "rec":
            return "mini" if self.pill_mini else "rec"
        return "idle"

    def set_pill(self, state: str, animated: bool, now: float) -> None:
        if state == "rec":
            self._set_mini(False)
        elif state == "mini":
            self._set_mini(True)
        target = self._target(state)
        if (
            state == self.pill
            and not self.morphing
            and self.morph_t >= 1
            and _near(self.shape, target)
        ):
            return
        opening = state == "action" and self.pill == "idle"
        self.morph_from_pill = self.pill
        self.pill = state
        self.hover = None
        self.hint = None
        self._hover_since = None
        self._outside_since = None
        self._settle_now = False
        self._start_morph(target, animated and self.visible, opening, now)

    def _start_morph(self, target, animated: bool, soft: bool, now: float) -> None:
        if animated:
            self._morph_from = self.shape
            self._morph_to = target
            self._morph_start = now
            self._morph_dur = 0.46 if soft else 0.28
            self._morph_soft = soft
            self.morph_t = 0.0
            self.morphing = True
            return
        self.morphing = False
        self.morph_t = 1.0
        self.shape = target
        self._morph_to = target

    def set_compact(self, on: bool, now: float) -> None:
        self.hover = None
        self.hint = None
        self._hover_since = None
        self._outside_since = None
        self._settle_now = False
        self._fade_out = None
        self.alpha = 1.0
        if self.compact != on:
            self.compact = on
            self._mark("panelCompact", on)
        else:
            self.compact = on
        if on:
            self.mode = "pill"
            self.visible = True
            self.morphing = False
            self.morph_t = 1.0
            self.pill = self._pill_for_take()
            self.morph_from_pill = self.pill
            self.shape = self._target(self.pill)
            return
        if self.phase == "idle":
            self.mode = "card"
            self.visible = False
            return
        self.mode = "card"
        self.visible = True

    def _reset_wave(self) -> None:
        self.bars = []
        self.smooth = 0.0
        self.ticks = 0
        self.phase_angle = 0.0
        self.level = 0.0

    def advance(self, now: float, dt: float, recording: bool, take: bool) -> None:
        if recording:
            new = "rec"
        elif take:
            new = "busy"
        else:
            new = "idle"
        if not self._seen_phase or new != self.phase:
            self._seen_phase = True
            self.phase = new
            self._apply_phase(now)
        self._advance_morph(now)
        if self._fade_out is not None and self.mode == "card":
            t = (now - self._fade_out) / 0.12
            self.alpha = max(0.0, 1.0 - t)
            if t >= 1:
                self.visible = False
                self._fade_out = None
                self.alpha = 1.0
        self._tick_levels(min(max(dt, 0.0), 0.05))

    def _apply_phase(self, now: float) -> None:
        if self.phase == "rec":
            self._fade_out = None
            self.alpha = 1.0
            self.panel_state = "wave"
            self.footer_dim = False
            self._reset_wave()
            if self.compact:
                animated = self.visible
                self.mode = "pill"
                self.visible = True
                self.set_pill(self._pill_for_take(), animated, now)
            else:
                self.mode = "card"
                self.visible = True
            return
        if self.phase == "busy":
            self.panel_state = "busy"
            self.footer_dim = True
            if self.compact:
                self.mode = "pill"
                self.visible = True
                self.set_pill("busy", False, now)
            return
        self.panel_state = "wave"
        self.footer_dim = False
        self.level = 0.0
        if self.compact:
            self._fade_out = None
            self.alpha = 1.0
            animated = self.visible
            self.mode = "pill"
            self.visible = True
            self.set_pill("idle", animated, now)
            return
        if self.visible and self.mode == "card":
            self._fade_out = now

    def _advance_morph(self, now: float) -> None:
        if not self.morphing:
            return
        dur = self._morph_dur
        t = min(1.0, max(0.0, (now - self._morph_start) / dur)) if dur else 1.0
        e = morph_ease(t, self._morph_soft, dur)
        self.morph_t = e
        self.shape = self._morph_to if t >= 1 else lerp_rect(self._morph_from, self._morph_to, e)
        if t >= 1:
            self.morph_t = 1.0
            self.morphing = False
            self.shape = self._morph_to
            self._settle_now = True

    def _after_settle(self, box, now: float) -> None:
        if not self._settle_now:
            return
        if not self.compact or not self.visible or self.morphing or box is None:
            return
        self._settle_now = False
        if self.pill == "idle" and self.panel_state != "wave":
            self._reset_wave()
        inside = _contains(self.hit_rect(), box)
        if self.pill == "idle" and inside:
            self.set_pill("action", True, now)
            return
        if self.pill == "action" and not inside:
            self.set_pill("idle", True, now)

    def _tick_levels(self, dt: float) -> None:
        if self.panel_state == "busy":
            self.phase_angle += dt
            return
        if self.phase != "rec":
            return
        current = self.level
        gain = 0.35 if current > self.smooth else 0.12
        self.smooth += (current - self.smooth) * gain
        self.ticks += 1
        step = 3 if self.compact else 5
        if self.ticks % step == 0:
            self.bars.append(self.live_level())
            slots = 6 if self.compact and self.pill_mini else (22 if self.compact else self.card_slots())
            if len(self.bars) > slots:
                del self.bars[:-slots]

    def card_slots(self) -> int:
        return max(2, int((CARD_W - 48) / 3))

    def levels(self, n: int) -> tuple[list[float], list[float]]:
        levels = [0.0] * n
        alphas = [1.0] * n
        if n <= 0:
            return levels, alphas
        if self.panel_state != "busy":
            recent = self.bars[-(n - 1) :] if n > 1 else []
            start = n - 1 - len(recent)
            for index, value in enumerate(recent):
                levels[start + index] = value
            levels[n - 1] = self.live_level()
            return levels, alphas
        denom = max(1, n - 1)
        for i in range(n):
            x = i / denom
            env = math.sin(math.pi * x) ** 0.6
            sine = 0.5 + 0.5 * math.sin(2 * math.pi * (x * 2.2 + self.phase_angle * 0.9))
            levels[i] = 0.08 + 0.55 * env * sine
            alphas[i] = 0.45 + 0.35 * sine
        return levels, alphas

    def buttons(self, events, now: float) -> None:
        for pressed, local, global_pos in events:
            self._button(pressed, local, global_pos, now)

    def _box(self, local):
        if local is None:
            return None
        return (local[0] - self.offset[0], local[1] - self.offset[1])

    def _button(self, pressed: bool, local, global_pos, now: float) -> None:
        box = self._box(local)
        if pressed:
            self._press_pill = self.pill
            self._press_local = box
            self._press_global = global_pos
            self._dragging = False
            if not self.visible:
                self._press_kind = None
                return
            if not self.compact and self.mode == "card":
                self._press_origin = self._card_top_left()
                if self._in_chevron(box):
                    self._press_kind = "chevron"
                else:
                    self._press_kind = "card"
                return
            self._press_kind = "pill"
            return
        kind = self._press_kind
        self._press_kind = None
        if kind == "chevron" and self._in_chevron(box):
            self.set_compact(True, now)
            return
        if kind == "card":
            self._remember_origin()
            return
        if kind == "pill" and not self._dragging:
            self._pill_click(self._press_local, now)

    def pointer(self, local, global_pos, now: float) -> None:
        if self._press_kind == "card" and global_pos and self._press_global and self._press_origin:
            dx = global_pos[0] - self._press_global[0]
            dy = global_pos[1] - self._press_global[1]
            if abs(dx) >= 3 or abs(dy) >= 3:
                self._dragging = True
            if self._dragging:
                self._move_card(self._press_origin[0] + dx, self._press_origin[1] + dy)
        box = self._box(local)
        self._hover(box, now)
        self._after_settle(box, now)

    def _hover(self, box, now: float) -> None:
        if not self.visible or self.morphing:
            return
        if not self.compact or self.mode != "pill":
            return
        if self.pill == "idle":
            if _contains(self.hit_rect(), box):
                self.set_pill("action", True, now)
            return
        if self.pill != "action":
            return
        inside = _contains(self.shape, box)
        if inside:
            self._outside_since = None
            self._set_hover(self.action_at(box), now)
            return
        self.hover = None
        self.hint = None
        self._hover_since = None
        if self._outside_since is None:
            self._outside_since = now
        elif now - self._outside_since >= 0.2:
            self.set_pill("idle", True, now)

    def _set_hover(self, button, now: float) -> None:
        if button != self.hover:
            self.hover = button
            self._hover_since = now if button is not None else None
            self.hint = None
            return
        if button is None or self.hint:
            return
        if self._hover_since is not None and now - self._hover_since >= 0.7:
            self.hint = ("Settings", "Record", "Expand window")[button]

    def _pill_click(self, box, now: float) -> None:
        state = self._press_pill
        if state == "busy" or self.phase == "busy":
            return
        if state == "idle":
            if _contains(self.hit_rect(), box):
                self.set_pill("action", True, now)
            return
        if state == "action":
            button = self.action_at(box)
            if button == 1:
                self.request_toggle = True
            elif button == 2:
                self.set_compact(False, now)
            return
        if state in ("rec", "mini"):
            if not _contains(self.shape, box):
                return
            if state == "rec" and self.disc_contains(box):
                self.request_toggle = True
                return
            self._set_mini(not self.pill_mini)
            self.set_pill("mini" if self.pill_mini else "rec", True, now)

    def hit_rect(self):
        if self.compact and self.pill == "idle" and self.morph_t >= 1 and not self.morphing:
            return _hit_pad(self.shape)
        return self.shape

    def action_rect(self, index: int):
        sx, sy, sw, sh = self.shape
        mid_x = sx + sw / 2
        mid_y = sy + sh / 2
        x = mid_x + (index - 1) * 40 - 15
        y = mid_y - 15
        return (x, y, 30.0, 30.0)

    def action_at(self, point):
        if point is None:
            return None
        for index in range(3):
            if _contains(self.action_rect(index), point):
                return index
        return None

    def disc_rect(self):
        sx, sy, sw, sh = self.shape
        return (sx + 4, sy + (sh - 30) / 2, 30.0, 30.0)

    def disc_contains(self, point) -> bool:
        return _contains(self.disc_rect(), point)

    def _in_chevron(self, point) -> bool:
        return _contains((CARD_W - 18 - 12, 10, 18, 18), point)

    def chevron_hot(self, local) -> bool:
        if self.compact or not self.visible or self.mode != "card":
            return False
        return self._in_chevron(self._box(local))

    def _card_top_left(self):
        sw, sh = self.screen
        if self.card_origin is not None:
            x, y = self.card_origin
            if x < sw and y < sh and x + CARD_W > 0 and y + CARD_H > 0:
                return self._clamp(x, y, CARD_W, CARD_H)
        x = (sw - CARD_W) / 2
        y = sh - 90 - CARD_H
        return self._clamp(x, y, CARD_W, CARD_H)

    def _clamp(self, x, y, w, h):
        sw, sh = self.screen
        x = min(max(x, 0), max(0, sw - w))
        y = min(max(y, 0), max(0, sh - h))
        return (x, y)

    def _move_card(self, x, y) -> None:
        self.card_origin = self._clamp(x, y, CARD_W, CARD_H)

    def _remember_origin(self) -> None:
        if self.card_origin is None:
            self.card_origin = self._card_top_left()
        x, y = self.card_origin
        self._mark("panelOrigin", {"x": int(round(x)), "y": int(round(y))})

    def hint_box(self):
        if not self.hint or not self.compact or self.pill != "action" or self.hover is None:
            return None
        rect = self.action_rect(self.hover)
        cx = rect[0] + rect[2] / 2
        width = HINT_W.get(self.hover, 120)
        height = HINT_H
        return (cx - width / 2, self.shape[1] + self.shape[3] + 4, float(width), float(height))

    def layout(self) -> dict:
        if not self.visible:
            self.offset = (0.0, 0.0)
            self.geom = {"visible": False}
            return self.geom
        if self.mode == "card":
            x, y = self._card_top_left()
            self.offset = (0.0, 0.0)
            self.geom = {
                "visible": True,
                "w": CARD_W,
                "h": CARD_H,
                "x": int(round(x)),
                "y": int(round(y)),
                "anchor": "top-left",
                "input": (0, 0, CARD_W, CARD_H),
                "offset": (0.0, 0.0),
            }
            return self.geom
        hint = self.hint_box()
        left, top, right, bottom = 0.0, 0.0, float(PILL_W), float(PILL_H)
        if hint:
            hx, hy, hw, hh = hint
            left = min(left, math.floor(hx))
            right = max(right, math.ceil(hx + hw))
            bottom = max(bottom, math.ceil(hy + hh))
        width = int(right - left)
        height = int(bottom - top)
        offset = (-left, -top)
        self.offset = offset
        sw = self.screen[0]
        pill_x = int(round((sw - PILL_W) / 2))
        if left == 0 and width == PILL_W:
            anchor = "top"
            origin_x = pill_x
        else:
            anchor = "top-left"
            origin_x = int(round(pill_x + left))
        hit = self.hit_rect()
        ix, iy, iw, ih = _input_box(hit, offset, width, height)
        self.geom = {
            "visible": True,
            "w": width,
            "h": height,
            "x": origin_x,
            "y": 0,
            "anchor": anchor,
            "input": (ix, iy, iw, ih),
            "offset": offset,
        }
        return self.geom


def _cairo():
    import ctypes

    cairo = ctypes.CDLL("libcairo.so.2")
    pango = ctypes.CDLL("libpango-1.0.so.0")
    pangocairo = ctypes.CDLL("libpangocairo-1.0.so.0")
    gobject = ctypes.CDLL("libgobject-2.0.so.0")
    void = ctypes.c_void_p
    cairo.cairo_image_surface_create_for_data.restype = void
    cairo.cairo_image_surface_create_for_data.argtypes = [
        void,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    cairo.cairo_create.restype = void
    cairo.cairo_create.argtypes = [void]
    for name in (
        "cairo_destroy",
        "cairo_surface_destroy",
        "cairo_surface_flush",
        "cairo_save",
        "cairo_restore",
        "cairo_new_path",
        "cairo_new_sub_path",
        "cairo_close_path",
        "cairo_fill",
        "cairo_stroke",
        "cairo_clip",
        "cairo_paint",
        "cairo_push_group",
        "cairo_pop_group_to_source",
    ):
        getattr(cairo, name).argtypes = [void]
    cairo.cairo_scale.argtypes = [void, ctypes.c_double, ctypes.c_double]
    cairo.cairo_translate.argtypes = [void, ctypes.c_double, ctypes.c_double]
    cairo.cairo_rotate.argtypes = [void, ctypes.c_double]
    cairo.cairo_set_source_rgba.argtypes = [void, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    cairo.cairo_set_operator.argtypes = [void, ctypes.c_int]
    cairo.cairo_set_line_width.argtypes = [void, ctypes.c_double]
    cairo.cairo_set_line_cap.argtypes = [void, ctypes.c_int]
    cairo.cairo_set_antialias.argtypes = [void, ctypes.c_int]
    cairo.cairo_arc_negative.argtypes = [void, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    cairo.cairo_move_to.argtypes = [void, ctypes.c_double, ctypes.c_double]
    cairo.cairo_line_to.argtypes = [void, ctypes.c_double, ctypes.c_double]
    cairo.cairo_arc.argtypes = [void, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    cairo.cairo_rectangle.argtypes = [void, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    cairo.cairo_paint_with_alpha.argtypes = [void, ctypes.c_double]
    cairo.cairo_set_fill_rule.argtypes = [void, ctypes.c_int]
    pango.pango_font_description_from_string.restype = void
    pango.pango_font_description_from_string.argtypes = [ctypes.c_char_p]
    pango.pango_font_description_set_absolute_size.argtypes = [void, ctypes.c_double]
    pango.pango_font_description_set_weight.argtypes = [void, ctypes.c_int]
    pango.pango_font_description_free.argtypes = [void]
    pango.pango_layout_set_font_description.argtypes = [void, void]
    pango.pango_layout_set_text.argtypes = [void, ctypes.c_char_p, ctypes.c_int]
    pango.pango_layout_get_pixel_size.argtypes = [void, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
    pangocairo.pango_cairo_create_layout.restype = void
    pangocairo.pango_cairo_create_layout.argtypes = [void]
    pangocairo.pango_cairo_show_layout.argtypes = [void, void]
    gobject.g_object_unref.argtypes = [void]
    return cairo, pango, pangocairo, gobject


_LIBS = None
_FONTS: dict = {}


def _libs():
    global _LIBS
    if _LIBS is None:
        _LIBS = _cairo()
    return _LIBS


def _font(px: float, weight: int, family: str = "Sans"):
    key = (family, px, weight)
    if key in _FONTS:
        return _FONTS[key]
    _, pango, _, _ = _libs()
    desc = pango.pango_font_description_from_string(family.encode("utf-8"))
    pango.pango_font_description_set_absolute_size(desc, float(px) * 1024)
    pango.pango_font_description_set_weight(desc, int(weight))
    _FONTS[key] = desc
    return desc


def _layout(cr, text: str, px: float, weight: int, family: str = "Sans"):
    import ctypes

    _, pango, pangocairo, _ = _libs()
    layout = pangocairo.pango_cairo_create_layout(cr)
    pango.pango_layout_set_font_description(layout, _font(px, weight, family))
    pango.pango_layout_set_text(layout, text.encode("utf-8"), -1)
    width = ctypes.c_int()
    height = ctypes.c_int()
    pango.pango_layout_get_pixel_size(layout, ctypes.byref(width), ctypes.byref(height))
    return layout, width.value, height.value


def _unref(layout) -> None:
    _, _, _, gobject = _libs()
    gobject.g_object_unref(layout)


def _round(cr, x, y, w, h, r) -> None:
    cairo, _, _, _ = _libs()
    if w <= 0 or h <= 0:
        return
    r = max(0.0, min(r, w / 2, h / 2))
    cairo.cairo_new_sub_path(cr)
    cairo.cairo_arc(cr, x + w - r, y + r, r, -math.pi / 2, 0)
    cairo.cairo_arc(cr, x + w - r, y + h - r, r, 0, math.pi / 2)
    cairo.cairo_arc(cr, x + r, y + h - r, r, math.pi / 2, math.pi)
    cairo.cairo_arc(cr, x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cairo.cairo_close_path(cr)


def _fill_round(cr, x, y, w, h, r, color) -> None:
    cairo, _, _, _ = _libs()
    if w <= 0 or h <= 0:
        return
    cairo.cairo_new_path(cr)
    _round(cr, x, y, w, h, r)
    cairo.cairo_set_source_rgba(cr, *color)
    cairo.cairo_fill(cr)


def _stroke_round(cr, x, y, w, h, r, width, color) -> None:
    cairo, _, _, _ = _libs()
    cairo.cairo_new_path(cr)
    _round(cr, x, y, w, h, r)
    cairo.cairo_set_source_rgba(cr, *color)
    cairo.cairo_set_line_width(cr, width)
    cairo.cairo_stroke(cr)


def _text(cr, text: str, x: float, y: float, px: float, weight: int, color, align: str = "left", family: str = "Sans") -> None:
    cairo, _, pangocairo, _ = _libs()
    layout, width, height = _layout(cr, text, px, weight, family)
    try:
        if align == "center":
            x -= width / 2
            y -= height / 2
        cairo.cairo_set_source_rgba(cr, *color)
        cairo.cairo_move_to(cr, x, y)
        pangocairo.pango_cairo_show_layout(cr, layout)
    finally:
        _unref(layout)


def _text_size(cr, text: str, px: float, weight: int, family: str = "Sans"):
    layout, width, height = _layout(cr, text, px, weight, family)
    _unref(layout)
    return width, height


def _glyph(cr, cx, cy, size, color) -> None:
    cairo, _, _, _ = _libs()
    k = size * 1.8 / 1024
    cairo.cairo_set_source_rgba(cr, *color)
    for bar_x, bar_y, bar_h in GLYPH:
        x = cx + (bar_x - 512) * k
        y = cy + (bar_y - 512) * k
        cairo.cairo_rectangle(cr, x, y, 34 * k, bar_h * k)
        cairo.cairo_fill(cr)


def _gear(cr, cx, cy, alpha: float) -> None:
    cairo, _, _, _ = _libs()
    cairo.cairo_save(cr)
    cairo.cairo_translate(cr, cx, cy)
    cairo.cairo_set_source_rgba(cr, 1, 1, 1, alpha)
    for i in range(8):
        cairo.cairo_save(cr)
        cairo.cairo_rotate(cr, i * math.pi / 4)
        cairo.cairo_rectangle(cr, -1.35, -7.6, 2.7, 3.4)
        cairo.cairo_fill(cr)
        cairo.cairo_restore(cr)
    # Even-odd hole so the black capsule stays behind the gear.
    cairo.cairo_set_fill_rule(cr, 1)
    cairo.cairo_new_path(cr)
    cairo.cairo_arc(cr, 0, 0, 5.3, 0, math.tau)
    cairo.cairo_new_sub_path(cr)
    cairo.cairo_arc(cr, 0, 0, 2.15, 0, math.tau)
    cairo.cairo_fill(cr)
    cairo.cairo_restore(cr)


def _arrow(cr, x0, y0, x1, y1) -> None:
    cairo, _, _, _ = _libs()
    cairo.cairo_set_line_width(cr, 1.6)
    cairo.cairo_set_line_cap(cr, 1)
    cairo.cairo_new_path(cr)
    cairo.cairo_move_to(cr, x0, y0)
    cairo.cairo_line_to(cr, x1, y1)
    ang = math.atan2(y1 - y0, x1 - x0)
    head = 3.1
    cairo.cairo_move_to(cr, x1, y1)
    cairo.cairo_line_to(cr, x1 - head * math.cos(ang - 0.5), y1 - head * math.sin(ang - 0.5))
    cairo.cairo_move_to(cr, x1, y1)
    cairo.cairo_line_to(cr, x1 - head * math.cos(ang + 0.5), y1 - head * math.sin(ang + 0.5))
    cairo.cairo_stroke(cr)


def _expand(cr, cx, cy, alpha: float) -> None:
    cairo, _, _, _ = _libs()
    cairo.cairo_set_source_rgba(cr, 1, 1, 1, alpha)
    span = 5.0
    _arrow(cr, cx - 1.1, cy - 1.1, cx - span, cy - span)
    _arrow(cr, cx + 1.1, cy + 1.1, cx + span, cy + span)


def _chevron(cr, cx, cy, alpha: float) -> None:
    cairo, _, _, _ = _libs()
    cairo.cairo_set_source_rgba(cr, 1, 1, 1, alpha)
    span = 5.0
    _arrow(cr, cx - span, cy - span, cx - 1.3, cy - 1.3)
    _arrow(cr, cx + span, cy + span, cx + 1.3, cy + 1.3)


def _bars(cr, n, pitch, bar_w, center_x, mid_y, heights, alphas) -> None:
    total = n * pitch - (pitch - bar_w)
    x0 = center_x - total / 2
    for i in range(n):
        h = heights[i]
        _fill_round(
            cr,
            x0 + i * pitch,
            mid_y - h / 2,
            bar_w,
            h,
            bar_w / 2,
            (1, 1, 1, alphas[i]),
        )


def _glass(cr, x, y, w, h, radius, alpha: float | None = None) -> None:
    plate = GLASS_ALPHA if alpha is None else alpha
    _fill_round(cr, x, y, w, h, radius, (0.16, 0.16, 0.16, plate))
    inset = 0.5
    _stroke_round(
        cr,
        x + inset,
        y + inset,
        w - 2 * inset,
        h - 2 * inset,
        max(0.0, radius - inset),
        1,
        (1, 1, 1, 0.10),
    )


def _action_bar(cr, model: Model, content: float) -> None:
    cairo, _, _, _ = _libs()
    sx, sy, sw, sh = model.shape
    grow = 0.8 + 0.2 * content
    cairo.cairo_save(cr)
    cairo.cairo_translate(cr, sx + sw / 2, sy + sh / 2)
    cairo.cairo_scale(cr, grow, grow)
    cairo.cairo_translate(cr, -(sx + sw / 2), -(sy + sh / 2))
    for index in range(3):
        rect = model.action_rect(index)
        hot = model.hover == index
        color = (1, 1, 1, 1 if hot else 0.92)
        cx = rect[0] + rect[2] / 2
        cy = rect[1] + rect[3] / 2
        if hot:
            cairo.cairo_new_path(cr)
            cairo.cairo_arc(cr, cx, cy, 15, 0, math.tau)
            cairo.cairo_set_source_rgba(cr, 1, 1, 1, 0.22)
            cairo.cairo_fill(cr)
        if index == 0:
            _gear(cr, cx, cy, color[3])
        elif index == 1:
            _glyph(cr, cx, cy, 16, color)
        else:
            _expand(cr, cx, cy, color[3])
    cairo.cairo_restore(cr)


def _disc(cr, model: Model, busy: bool) -> None:
    rect = model.disc_rect()
    cx = rect[0] + 15
    cy = rect[1] + 15
    cairo, _, _, _ = _libs()
    if busy:
        fill = (1, 1, 1, 0.12)
        glyph = (1, 1, 1, 0.55)
    else:
        fill = (*CORAL, 0.32)
        glyph = (*CORAL, 1)
    cairo.cairo_new_path(cr)
    cairo.cairo_arc(cr, cx, cy, 15, 0, math.tau)
    cairo.cairo_set_source_rgba(cr, *fill)
    cairo.cairo_fill(cr)
    _glyph(cr, cx, cy, 13, glyph)


def _ticker(cr, model: Model) -> None:
    n = 22
    levels, alphas = model.levels(n)
    sx, sy, sw, sh = model.shape
    disc = model.disc_rect()
    center_x = (disc[0] + disc[2] + sx + sw) / 2
    mid_y = sy + sh / 2
    if model.panel_state == "busy":
        heights = [_busy_height(levels[i], 18, sh, 2.0) for i in range(n)]
        shade = alphas
    else:
        heights = [_drawn_height(levels[i], 18, sh, 2.0) for i in range(n)]
        shade = [0.45 + 0.55 * i / (n - 1) for i in range(n)]
    _bars(cr, n, 3, 1.5, center_x, mid_y, heights, shade)


def _mini_bars(cr, model: Model) -> None:
    n = 6
    sx, sy, sw, sh = model.shape
    live = model.live_level()
    ripple, ripple_a = model.levels(n) if model.panel_state == "busy" else ([], [])
    heights = []
    alphas = []
    for i in range(n):
        bell = math.sin(math.pi * (i + 0.5) / n)
        if model.panel_state == "busy":
            level = ripple[i]
            alphas.append(ripple_a[i])
            heights.append(_busy_height(level, 12, sh, 2.0))
        else:
            level = 0.15 + 0.85 * live * bell
            alphas.append(1.0)
            heights.append(_drawn_height(level, 12, sh, 2.0))
    _bars(cr, n, 4, 2, sx + sw / 2, sy + sh / 2, heights, alphas)


def _pill_contents(cr, model: Model, content: float) -> None:
    shown = model.shown()
    if shown == "action":
        _action_bar(cr, model, content)
    elif shown == "rec":
        _disc(cr, model, False)
        _ticker(cr, model)
    elif shown == "mini":
        _mini_bars(cr, model)
    elif shown == "busy":
        if model.pill_mini:
            _mini_bars(cr, model)
        else:
            _disc(cr, model, True)
            _ticker(cr, model)


def _hint(cr, model: Model) -> None:
    box = model.hint_box()
    if box is None or not model.hint:
        return
    x, y, w, h = box
    _glass(cr, x, y, w, h, h / 2)
    if model.hover == 1:
        label = "Record"
        keys = "  ⌥ Space"
        lw, lh = _text_size(cr, label, 13, 400)
        kw, kh = _text_size(cr, keys, 13, 400)
        total = lw + kw
        left = x + (w - total) / 2
        mid = y + h / 2
        _text(cr, label, left, mid - lh / 2, 13, 400, (1, 1, 1, 0.95))
        _text(cr, keys, left + lw, mid - kh / 2, 13, 400, (1, 1, 1, 0.55))
        return
    _text(cr, model.hint, x + w / 2, y + h / 2, 13, 400, (1, 1, 1, 0.95), align="center")


def _footer_items(model: Model):
    if model.footer_dim:
        return [("Close", "esc")]
    return [("Stop", None), ("", "⌥"), ("", "Space"), ("Close", "esc")]


def _card_bars(cr, model: Model) -> None:
    n = model.card_slots()
    levels, busy_a = model.levels(n)
    full = 62.0
    floor = 1.6
    gain = 1.0 if model.panel_state == "busy" else WAVE_GAIN
    heights = []
    alphas = []
    for i in range(n):
        grown = min(1.0, max(0.0, levels[i])) * full * gain
        heights.append(min(CARD_WAVE_SLOT, max(floor, grown)))
        if grown <= floor:
            alphas.append(0.30)
        elif model.panel_state == "busy":
            alphas.append(busy_a[i])
        else:
            alphas.append(0.40 + 0.60 * min(1.0, levels[i] * 1.5))
    mid = CARD_WAVE_TOP + CARD_WAVE_SLOT / 2
    _bars(cr, n, 3, 1.5, 24 + (CARD_W - 48) / 2, mid, heights, alphas)


def _draw(cr, model: Model, pointer_box=None) -> None:
    cairo, _, _, _ = _libs()
    if model.mode == "card":
        _glass(cr, 0, 0, CARD_W, CARD_H, CARD_RADIUS, CARD_GLASS_ALPHA)
        cairo.cairo_save(cr)
        cairo.cairo_new_path(cr)
        _round(cr, 0, 0, CARD_W, CARD_H, CARD_RADIUS)
        cairo.cairo_clip(cr)
        _card_bars(cr, model)
        _draw_footer(cr, model)
        if _contains((CARD_W - 18 - 12, 10, 18, 18), pointer_box):
            _chevron(cr, CARD_W - 12 - 9, 10 + 9, 0.55)
        cairo.cairo_restore(cr)
        return
    look = 1 - model.black_k()
    shape = model.shape
    radius = min(shape[2], shape[3]) / 2 if shape[2] and shape[3] else 0
    if look > 0.001 and radius > 0:
        cairo.cairo_save(cr)
        cairo.cairo_push_group(cr)
        _glass(cr, *shape, radius)
        cairo.cairo_pop_group_to_source(cr)
        cairo.cairo_paint_with_alpha(cr, max(0.0, min(1.0, look)))
        cairo.cairo_restore(cr)
    k = model.black_k()
    shown = model.shown()
    if k <= 0 or shown == "idle" or radius <= 0:
        _hint(cr, model)
        return
    cairo.cairo_save(cr)
    cairo.cairo_new_path(cr)
    _round(cr, *shape, radius)
    cairo.cairo_clip(cr)
    _fill_round(cr, *shape, radius, (0.04, 0.04, 0.04, max(0.0, min(1.0, k))))
    content = max(0.0, min(1.0, (k - 0.35) / 0.65))
    if content > 0:
        cairo.cairo_push_group(cr)
        _pill_contents(cr, model, content)
        cairo.cairo_pop_group_to_source(cr)
        cairo.cairo_paint_with_alpha(cr, content)
    cairo.cairo_restore(cr)
    _hint(cr, model)


def _draw_footer(cr, model: Model) -> None:
    dim_a = 0.28 if model.footer_dim else 0.45
    bright_a = 0.55 if model.footer_dim else 0.9
    mid = 90.0
    _, th = _text_size(cr, "Whisper", 13, 400, "Libron")
    _text(cr, "Whisper", 16, mid - th / 2, 13, 400, (1, 1, 1, dim_a), family="Libron")
    x = float(CARD_W - 24)
    for label, cap in reversed(_footer_items(model)):
        if cap:
            # Libron has no option glyph. Space and esc are Libron Bold.
            if cap == "⌥":
                face, weight = "Sans", 600
            else:
                face, weight = "Libron", 700
            tw, th = _text_size(cr, cap, 12, weight, face)
            w = tw + 14
            cap_x = x - w
            _fill_round(cr, cap_x, mid - 10, w, 20, 5, (1, 1, 1, 0.13))
            _text(cr, cap, cap_x + 7, mid - th / 2, 12, weight, (1, 1, 1, bright_a), family=face)
            x = cap_x - 5
        if label:
            tw, th = _text_size(cr, label, 13, 400, "Libron")
            _text(cr, label, x - tw, mid - th / 2, 13, 400, (1, 1, 1, dim_a), family="Libron")
            x -= tw + 18


def paint(model: Model, buf, buf_w: int, buf_h: int, stride: int, scale: int, pointer_box=None, byte_offset: int = 0) -> None:
    """Draw one frame into an ARGB8888 buffer. buf is writable (bytearray or mmap)."""
    import ctypes

    cairo, _, _, _ = _libs()
    nbytes = stride * buf_h
    storage = (ctypes.c_char * nbytes).from_buffer(buf, byte_offset)
    surface = cairo.cairo_image_surface_create_for_data(ctypes.addressof(storage), 0, buf_w, buf_h, stride)
    cr = cairo.cairo_create(surface)
    try:
        cairo.cairo_set_operator(cr, 1)
        cairo.cairo_set_source_rgba(cr, 0, 0, 0, 0)
        cairo.cairo_paint(cr)
        cairo.cairo_set_operator(cr, 2)
        cairo.cairo_scale(cr, float(scale), float(scale))
        ox, oy = model.offset
        if ox or oy:
            cairo.cairo_translate(cr, ox, oy)
        cairo.cairo_push_group(cr)
        _draw(cr, model, pointer_box)
        cairo.cairo_pop_group_to_source(cr)
        cairo.cairo_paint_with_alpha(cr, max(0.0, min(1.0, model.alpha)))
        cairo.cairo_surface_flush(surface)
    finally:
        cairo.cairo_destroy(cr)
        cairo.cairo_surface_destroy(surface)
        del storage
