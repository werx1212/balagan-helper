"""Чтение чисел игры (золото, цены) по образцам цифр. Обычное распознавание теряет в них наклонную единицу."""
from pathlib import Path

import cv2
import numpy

SAMPLES_FILE = Path(__file__).resolve().parent / "digits.npz"
SIZE = (12, 18)      # к этому размеру приводится каждая цифра
MIN_MATCH = 0.80     # ниже этого сходства фигура не считается цифрой


def text_mask(image):
    """Яркий текст: у жёлтых и красных цифр красный канал близок к 255 на любом фоне игры."""
    red = image[:, :, 2].astype(int)
    background = min(numpy.median(red), 190)
    return (red > (background + 250) / 2).astype(numpy.uint8)


def glyphs(image, unit):
    """Фигуры ростом с цифру, слева направо: [(x, ширина, высота, картинка)]."""
    scale = 2
    big = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    mask = text_mask(big)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    result = []
    for index in range(1, count):
        x, y, width, height, _ = stats[index]
        if not 12.5 * unit * scale <= height <= 27 * unit * scale or width > 0.95 * height:
            continue
        piece = (labels[y:y + height, x:x + width] == index).astype(numpy.float32)
        result.append((x / scale, y / scale, width / scale, height / scale, piece))
    return sorted(result, key=lambda glyph: glyph[0])


def feature(glyph):
    _, _, width, height, piece = glyph
    shape = cv2.resize(piece, SIZE, interpolation=cv2.INTER_AREA).flatten()
    shape = shape - shape.mean()
    # Узкая единица после растягивания похожа на что угодно, поэтому ширина тоже признак.
    return numpy.append(shape / (numpy.linalg.norm(shape) or 1), width / height)


class Digits:
    def __init__(self, path=SAMPLES_FILE):
        saved = numpy.load(path)
        self.features, self.labels = saved["features"], saved["labels"]

    def classify(self, glyph):
        found = feature(glyph)
        match = self.features[:, :-1] @ found[:-1] - abs(self.features[:, -1] - found[-1]) * 0.6
        best = int(match.argmax())
        return int(self.labels[best]) if match[best] >= MIN_MATCH else None

    def read(self, image, unit):
        """Число на картинке или None. unit: высота окна игры, делённая на 1440.

        Если вплотную к числу стоит неузнанная фигура, возвращает None: лучше не знать цену, чем обрезать её.
        """
        runs = []
        for glyph in glyphs(image, unit):
            x, y, width, height, _ = glyph
            digit = self.classify(glyph)
            if runs:
                _, last_x, last_y, last_width, last_height = runs[-1][-1]
                level = abs((y + height) - (last_y + last_height)) < 0.3 * height
                if level and x - (last_x + last_width) <= 0.8 * height:
                    runs[-1].append((digit, x, y, width, height))
                    continue
            runs.append([(digit, x, y, width, height)])
        # Новая цена стоит правее старой, поэтому нужно последнее число.
        found = [[item[0] for item in run] for run in runs if any(item[0] is not None for item in run)]
        if not found or None in found[-1]:
            return None
        return int("".join(map(str, found[-1])))
