from __future__ import annotations

import time

import cv2
import numpy as np


last_execution_time = 0.0
coord_x_list = np.random.rand(3).tolist()
coord_y_list = np.random.rand(3).tolist()
dx_l = np.random.rand(5).tolist()
dy_l = np.random.rand(5).tolist()


class AbsoluteCursorController:
    def __init__(
        self,
        smoothing=0.18,
        min_interval=0.03,
        margin=8,
        deadzone=6.0,
        max_step=140.0,
    ):
        self.smoothing = float(np.clip(smoothing, 0.01, 1.0))
        self.min_interval = max(0.0, float(min_interval))
        self.margin = max(0, int(margin))
        self.deadzone = max(0.0, float(deadzone))
        self.max_step = max(1.0, float(max_step))
        self.last_move_time = 0.0
        self.cursor_x = None
        self.cursor_y = None
        self.error = None

        try:
            import pyautogui as pag

            pag.PAUSE = 0
            self.pag = pag
            self.screen_width, self.screen_height = pag.size()
            current = pag.position()
            self.cursor_x = float(current.x)
            self.cursor_y = float(current.y)
            print(
                f"[cursor] pyautogui pronto: tela={self.screen_width}x{self.screen_height} "
                f"posicao_inicial=({current.x},{current.y})",
                flush=True,
            )
        except Exception as exc:
            self.pag = None
            self.screen_width = 0
            self.screen_height = 0
            self.error = f"{type(exc).__name__}: {exc}"
            print(f"[cursor] indisponivel: {self.error}", flush=True)

    @property
    def available(self):
        return self.pag is not None

    def move(self, pos_x, pos_y, source_width, source_height):
        if not self.available:
            return None

        now = time.time()
        if now - self.last_move_time < self.min_interval:
            return None
        self.last_move_time = now

        usable_width = max(1, self.screen_width - 1 - (2 * self.margin))
        usable_height = max(1, self.screen_height - 1 - (2 * self.margin))
        target_x = self.margin + (float(pos_x) / max(1, source_width)) * usable_width
        target_y = self.margin + (float(pos_y) / max(1, source_height)) * usable_height

        delta_x = target_x - self.cursor_x
        delta_y = target_y - self.cursor_y
        distance = float(np.hypot(delta_x, delta_y))
        if distance <= self.deadzone:
            return int(round(self.cursor_x)), int(round(self.cursor_y))

        step_x = self.smoothing * delta_x
        step_y = self.smoothing * delta_y
        step_distance = float(np.hypot(step_x, step_y))
        if step_distance > self.max_step:
            scale = self.max_step / step_distance
            step_x *= scale
            step_y *= scale

        self.cursor_x += step_x
        self.cursor_y += step_y
        move_x = int(np.clip(round(self.cursor_x), self.margin, self.screen_width - 1 - self.margin))
        move_y = int(np.clip(round(self.cursor_y), self.margin, self.screen_height - 1 - self.margin))

        try:
            self.pag.moveTo(move_x, move_y, duration=0)
            actual = self.pag.position()
            self.cursor_x = float(actual.x)
            self.cursor_y = float(actual.y)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            print(f"[cursor] erro ao mover: {self.error}", flush=True)
            return None
        return actual.x, actual.y


def move_cursor(_results, kb_t, calc_t, google_t, pos_x, pos_y):
    global last_execution_time
    import pyautogui as pag

    current_time = time.time()

    coord_x_list.pop(0)
    coord_y_list.pop(0)
    coord_x_list.append(pos_x)
    coord_y_list.append(pos_y)

    coord_x = np.mean(coord_x_list)
    coord_y = np.mean(coord_y_list)

    center_all = 400 < coord_x < 1520 and 280 < coord_y < 800
    left = coord_x <= 400
    right = coord_x >= 1520
    top = coord_y <= 280
    bottom = coord_y >= 800

    if kb_t:
        interface_geral = False
        px, py = 160, 150
    elif calc_t:
        interface_geral = False
        px, py = 480, 160
    elif google_t:
        interface_geral = False
        px, py = 475, 0
    else:
        interface_geral = True
        px, py = 485, 320

    if current_time - last_execution_time < 0.5:
        return

    last_execution_time = current_time
    x, y = pag.position()
    max_x = 1600 if interface_geral else 1920
    min_x = 1000 if interface_geral else 10
    max_y = 910 if interface_geral else 1080
    min_y = 260 if interface_geral else 10

    if center_all:
        return
    if right and x + px < max_x:
        pag.moveTo(x + px, y)
    elif left and x - px > min_x:
        pag.moveTo(x - px, y)

    if top and y - py > min_y:
        pag.moveTo(x, y - py)
    elif bottom and y + py < max_y:
        pag.moveTo(x, y + py)


def draw_gaze(a, b, c, d, image_in, pitchyaw, thickness=2, color=(255, 255, 0), scale=1.7):
    image_out = image_in
    length = c * scale
    pos = (int(a + c / 2.0), int(b + d / 2.0))
    if len(image_out.shape) == 2 or image_out.shape[2] == 1:
        image_out = cv2.cvtColor(image_out, cv2.COLOR_GRAY2BGR)

    dx = -length * np.sin(pitchyaw[0]) * np.cos(pitchyaw[1])
    dy = -length * np.sin(pitchyaw[1])
    dx_l.pop(0)
    dy_l.pop(0)
    dx_l.append(dx)
    dy_l.append(dy)

    end = np.round([pos[0] + np.mean(dx_l), pos[1] + np.mean(dy_l)]).astype(int)
    cv2.arrowedLine(image_out, tuple(np.round(pos).astype(np.int32)), tuple(end), color, thickness, cv2.LINE_AA, tipLength=0.18)


def draw_bbox(frame: np.ndarray, bbox: np.ndarray):
    x_min = max(0, int(bbox[0]))
    y_min = max(0, int(bbox[1]))
    x_max = int(bbox[2])
    y_max = int(bbox[3])
    cv2.rectangle(frame, (x_min, y_min), (x_max, y_max), (0, 255, 0), 1)
    return frame
