from __future__ import annotations

import math


def get_screen_size(default_width: int = 1920, default_height: int = 1080) -> tuple[int, int]:
    try:
        import pyautogui

        size = pyautogui.size()
        return int(size.width), int(size.height)
    except Exception:
        return default_width, default_height


def compute_window_layout(
    total_windows: int,
    slot_index: int,
    screen_width: int | None = None,
    screen_height: int | None = None,
    margin: int = 12,
    reserved_taskbar_height: int = 56,
) -> dict[str, int]:
    if total_windows <= 0:
        total_windows = 1
    if slot_index <= 0:
        slot_index = 1

    if screen_width is None or screen_height is None:
        screen_width, screen_height = get_screen_size()

    usable_screen_height = max(screen_height - reserved_taskbar_height, 360)

    if total_windows == 1:
        return {
            "x": int(margin),
            "y": int(margin),
            "width": int(max(screen_width - margin * 2, 480)),
            "height": int(max(usable_screen_height - margin * 2, 360)),
        }

    screen_aspect = screen_width / usable_screen_height
    columns = 1
    rows = total_windows
    best_score = float("inf")
    for candidate_columns in range(1, total_windows + 1):
        candidate_rows = math.ceil(total_windows / candidate_columns)
        cell_aspect = (screen_width / candidate_columns) / (usable_screen_height / candidate_rows)
        empty_slots = candidate_columns * candidate_rows - total_windows
        score = abs(cell_aspect - screen_aspect) + empty_slots * 0.15
        if score < best_score:
            best_score = score
            columns = candidate_columns
            rows = candidate_rows

    usable_width = max(screen_width - margin * (columns + 1), 640)
    usable_height = max(usable_screen_height - margin * (rows + 1), 480)

    cell_width = max(480, usable_width // columns)
    cell_height = max(360, usable_height // rows)

    zero_based = slot_index - 1
    row = zero_based // columns
    column = zero_based % columns

    x = margin + column * (cell_width + margin)
    y = margin + row * (cell_height + margin)

    return {
        "x": int(x),
        "y": int(y),
        "width": int(cell_width),
        "height": int(cell_height),
    }
