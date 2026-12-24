"""Чтение картинок: предметы в инвентаре, пустые ячейки для примочек, оставшиеся жизни."""
from pathlib import Path

import cv2
import numpy

ICONS_FILE = Path(__file__).resolve().parent / "icons.npz"
MIN_MATCH = 0.85
MIN_PART_MATCH = 0.76  # то же для открытой части картинки
PART_MARGIN = 0.15     # и настолько второй кандидат должен быть хуже
COLUMN, ROW, GEAR = 403, 88, 44  # шаг сетки инвентаря и ячеек на экране высотой 1440


class Slot:
    """Предмет в сетке инвентаря. name равен None, если картинка ещё не встречалась в лавке."""

    def __init__(self, box, name, empty, filled):
        self.box, self.name, self.empty, self.filled = box, name, empty, filled


def crop(image, x1, y1, x2, y2):
    height, width = image.shape[:2]
    x1, y1, x2, y2 = (round(v) for v in (x1, y1, x2, y2))
    return image[y1:y2, x1:x2] if 0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height else None


def feature(image, box, shift=(0, 0)):
    """Середина картинки без яркости и контраста: в лавке купленное затемнено."""
    x1, y1, x2, y2 = box
    width, height = x2 - x1, y2 - y1
    x1, y1 = x1 + shift[0], y1 + shift[1]
    picture = crop(image, x1 + 0.08 * width, y1 + 0.08 * height, x1 + 0.92 * width, y1 + 0.76 * height)
    if picture is None:  # ниже 0,76 в лавке и инвентаре нарисованы точки ячеек
        return None
    small = cv2.resize(picture, (20, 12), interpolation=cv2.INTER_AREA).astype(numpy.float32).flatten()
    small -= small.mean()
    length = numpy.linalg.norm(small)
    return small / length if length > 100 else None


def visible_part():
    """Клетки признака, которые в инвентаре не закрыты названием кнопки, маной и точками ячеек."""
    mask = numpy.ones((12, 20, 3), bool)
    mask[:4] = mask[7:, :7] = mask[7:, 13:] = False
    return mask.flatten()


def similarity(known, views):
    """Лучшее сходство каждой известной картинки с одним из видов."""
    def norm(rows):
        rows = rows - rows.mean(axis=1, keepdims=True)
        return rows / (numpy.linalg.norm(rows, axis=1, keepdims=True) + 1e-6)
    return (norm(known) @ norm(views).T).max(axis=1)


class Icons:
    """Картинки предметов. Запоминает их в лавке, где рядом с картинкой написано название."""

    def __init__(self, path=ICONS_FILE):
        self.path, self.known, self.candidates = path, {}, {}
        if path.exists():
            saved = numpy.load(path)
            self.known = dict(zip(saved["names"].tolist(), saved["features"]))

    def learn(self, image, screen):
        """Возвращает True, если появились новые картинки."""
        unit, fresh = image.shape[0] / 1440, False
        places = []
        for offer in screen.offers:
            if offer.goal and not offer.is_trinket and (offer.price or offer.owned):
                x1, y1 = offer.box[:2]
                places.append((offer.name, (x1 - 96 * unit, y1 - 11 * unit, x1 - 12 * unit, y1 + 49 * unit)))
            elif offer.kind == "offer" and offer.price and not offer.is_trinket and offer.discount:
                x1, y1 = offer.box[:2]  # ограниченное предложение: картинка стоит ниже
                places.append((offer.name, (x1 - 97 * unit, y1 - 24 * unit, x1 - 13 * unit, y1 + 38 * unit)))
        for name, (x1, y1, x2, _) in screen.goals:
            middle = (x1 + x2) / 2
            places.append((name, (middle - 50 * unit, y1 + 82 * unit, middle + 50 * unit, y1 + 156 * unit)))
        for name, box in places:
            found = feature(image, box) if name not in self.known else None
            if found is None:
                continue
            # Окно лавки выезжает с анимацией: верим картинке, увиденной дважды.
            if name in self.candidates and float(self.candidates[name] @ found) > 0.97:
                self.known[name], fresh = found, True
            self.candidates[name] = found
        return fresh

    def save(self):
        numpy.savez_compressed(self.path, names=numpy.array(list(self.known)),
                               features=numpy.array(list(self.known.values())))

    def find(self, image, box):
        """Название предмета в рамке. Сдвиг подбирается: рамка известна с точностью до нескольких точек."""
        unit = image.shape[0] / 1440
        views = [feature(image, box, (dx * unit, dy * unit)) for dx in (-4, 0, 4) for dy in (-4, 0, 4)]
        views = [view for view in views if view is not None]
        if not views or not self.known:
            return None
        names, known, views = list(self.known), numpy.array(list(self.known.values())), numpy.array(views)
        best = similarity(known, views)
        if best.max() >= MIN_MATCH:
            return names[int(best.argmax())]
        # На активном предмете поверх картинки написаны кнопка и мана: сравниваем только открытую часть.
        mask = visible_part()
        best = similarity(known[:, mask], views[:, mask])
        second, first = numpy.sort(best)[-2:] if len(best) > 1 else (0, best[0])
        return names[int(best.argmax())] if first >= MIN_PART_MATCH and first - second >= PART_MARGIN else None


def read_inventory(image, icons):
    """({(ряд, столбец): предмет}, неузнанные ячейки). Ряд 2: рюкзак, его только проверяем на пустоту.

    Место инвентаря отсчитывается от середины низа окна. Если его не видно, возвращает ({}, None).
    """
    height, width = image.shape[:2]
    unit = height / 1440
    names, unknown = {}, set()
    for row in range(3):
        for column in range(3):
            x, y = width / 2 + (197 + 88 * column) * unit, (1257 + 64 * row) * unit
            box = (x, y, x + 82 * unit, y + (61 if row < 2 else 40) * unit)
            cell = crop(image, box[0] + 5 * unit, box[1] + 5 * unit, box[2] - 5 * unit, box[3] - 5 * unit)
            if cell is None:
                return {}, None
            color = numpy.ptp(cell.reshape(-1, 3).astype(int), axis=1).mean()
            if row == 2:
                if cell.std() >= 18:
                    unknown.add((row, column))
            elif color > 25 or cell.std() > 32:
                name = icons.find(image, box)
                if name:
                    names[row, column] = name
                else:
                    unknown.add((row, column))
    return names, unknown


DOTS = [(9, 51), (18, 46), (9, 41), (18, 36), (9, 31), (18, 26)]  # точки ячеек на картинке предмета, по порядку


def read_dot(image, x, y, unit):
    """Точка ячейки на предмете в инвентаре: "empty" (серая с белым бликом), "filled" (яркая цветная) или None."""
    rows, columns = numpy.mgrid[-8:9, -8:9]
    distance = numpy.hypot(columns, rows)
    core, edge, glint = distance <= 2.6, (distance >= 4.6) & (distance <= 6.6), (
        (distance >= 3.4) & (distance <= 5.6) & (columns >= 0) & (rows >= 0) & (columns + rows >= 4))
    for dx in (0, 1, -1):
        for dy in (1, 0, -1):
            patch = crop(image, (x + dx - 8.5) * unit, (y + dy - 8.5) * unit, (x + dx + 8.5) * unit, (y + dy + 8.5) * unit)
            if patch is None:
                return None
            patch = cv2.resize(patch, (17, 17), interpolation=cv2.INTER_AREA).astype(int)
            middle = patch[core]
            light, color, spread = middle.max(axis=1).mean(), numpy.ptp(middle, axis=1).mean(), middle.std(axis=0).mean()
            if light > 215 and color > 165 and spread < 40 and (patch[edge].max(axis=1) < 110).mean() > 0.15:
                return "filled"
            if 35 < light < 85 and color < 16 and spread < 14 and patch[glint].min(axis=1).max() > 140:
                return "empty"
    return None


def read_sockets(image, places):
    """places: {(ряд, столбец): предмет} из read_inventory. Возвращает {место: сколько пустых ячеек}, где точки видны."""
    height, width = image.shape[:2]
    unit, result = height / 1440, {}
    for row, column in places:
        if row == 2:
            continue  # в рюкзаке предмет не работает, и точки там мельче
        states = []
        for x, y in DOTS:
            state = read_dot(image, width / 2 / unit + 197 + 88 * column + x, 1257 + 64 * row + y, unit)
            if state is None:
                break
            states.append(state)
        if states:
            result[row, column] = states.count("empty")
    return result


def has_waiting_trinket(image):
    """Лежит ли справа от инвентаря купленная, но не вставленная примочка: цветная шестерёнка."""
    height, width = image.shape[:2]
    unit = height / 1440
    patch = crop(image, width / 2 + 475 * unit, 1289 * unit, width / 2 + 511 * unit, 1325 * unit)
    if patch is None:
        return False
    patch = patch.astype(int)
    return bool(((numpy.ptp(patch, axis=2) > 90) & (patch.max(axis=2) > 110)).mean() > 0.2)


class SouvenirIcons:
    """Взятые сувениры видны только значками справа внизу. Значок запоминаем с карточки, где рядом есть название."""
    SIZE = 51           # сторона середины значка у надписи «Сувениры» при высоте 1440
    MATCH = 0.75        # у своего значка сходство 0,9, у чужих не выше 0,55
    SAME = 0.97         # два чтения карточки подряд: она уже не движется

    def __init__(self, path=Path(__file__).parent / "souvenirs.npz"):
        self.path, self.known, self.pending = path, {}, {}
        if path.exists():
            data = numpy.load(path, allow_pickle=False)
            self.known = dict(zip(data["names"].tolist(), data["images"]))

    def learn(self, image, screen, names):
        """Возвращает True, если запомнили новый значок."""
        if not screen.free:
            self.pending = {}
            return False
        unit, added = image.shape[0] / 1440, False
        for offer in screen.offers:
            if offer.name not in names or offer.name in self.known:
                continue
            middle, top = (offer.box[0] + offer.box[2]) / 2, offer.box[1]
            patch = crop(image, middle - 32 * unit, top - 92 * unit, middle + 32 * unit, top - 28 * unit)
            if patch is None:
                continue
            patch = cv2.resize(patch, (self.SIZE, self.SIZE), interpolation=cv2.INTER_AREA)
            before = self.pending.get(offer.name)
            self.pending[offer.name] = patch
            if before is not None and cv2.matchTemplate(before, patch, cv2.TM_CCOEFF_NORMED).max() > self.SAME:
                self.known[offer.name], added = patch, True
        return added

    def find(self, image):
        """Названия взятых сувениров."""
        height, width = image.shape[:2]
        unit, middle = height / 1440, width / 2
        strip = crop(image, middle + 570 * unit, 1352 * unit, middle + 1060 * unit, 1418 * unit)
        if strip is None:
            return []
        if unit != 1:
            strip = cv2.resize(strip, None, fx=1 / unit, fy=1 / unit)
        return [name for name, icon in self.known.items()
                if cv2.matchTemplate(strip, icon, cv2.TM_CCOEFF_NORMED).max() >= self.MATCH]

    def save(self):
        numpy.savez_compressed(self.path, names=numpy.array(list(self.known)), images=numpy.array(list(self.known.values())))


def backpack_scores(image, icons, column):
    """Сходство ячейки рюкзака с известными предметами. Картинка там серая, мельче и обрезана сверху и снизу."""
    height, width = image.shape[:2]
    unit = height / 1440
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    mask = numpy.zeros((12, 20), bool)
    mask[3:] = True
    mask[7:, :5] = mask[4:, 10:] = False  # точки ячеек и счётчик зарядов
    views = []
    for dx in (-2, 0, 2):
        for dy in (-2, 0, 2):
            x, y = width / 2 + (202 + 88 * column + dx) * unit, (1381 + dy) * unit
            patch = crop(gray, x + 5.6 * unit, y + 4.3 * unit, x + 64.4 * unit, y + 41 * unit)
            if patch is None:
                return {}
            views.append(cv2.resize(patch, (20, 12), interpolation=cv2.INTER_AREA).astype(numpy.float32)[mask])
    if not icons.known:
        return {}
    weights = numpy.array([0.114, 0.587, 0.299])  # как в cvtColor
    known = numpy.array([(found.reshape(12, 20, 3) @ weights)[mask] for found in icons.known.values()])
    return dict(zip(icons.known, similarity(known, numpy.array(views)).tolist()))


def read_slots(image, title, icons, inventory):
    """title: рамка надписи «Выберите ячейку, в которую…». Сетка всегда стоит одинаково относительно неё.

    Порядок предметов в сетке такой же, как в инвентаре, поэтому inventory из read_inventory подсказывает названия.
    """
    unit, result = image.shape[0] / 1440, []
    left, top = title[0] - 355 * unit, title[1] + 50 * unit
    for row in range(3):
        for column in range(3):
            x, y = left + column * COLUMN * unit, top + row * ROW * unit
            empty = filled = 0
            for number in range(6):
                state = gear(image, x + (115 + number * GEAR) * unit, y + 27 * unit, unit)
                if state is None:
                    break
                empty, filled = empty + (state == "empty"), filled + (state == "filled")
            if empty or filled:
                box = (x, y - 2 * unit, x + 79 * unit, y + 56 * unit)
                result.append(Slot(box, icons.find(image, box) or inventory.get((row, column)), empty, filled))
    return result


def gear(image, x, y, unit):
    """Шестерёнка в точке: "empty" (тёмная середина в светлом ободе), "filled" (цветная) или None."""
    patch = crop(image, x - 28 * unit, y - 28 * unit, x + 28 * unit, y + 28 * unit)
    if patch is None:
        return None
    patch = patch.astype(int)
    rows, columns = numpy.mgrid[:patch.shape[0], :patch.shape[1]]
    distance = numpy.hypot(columns - patch.shape[1] / 2, rows - patch.shape[0] / 2) / unit
    ring, center = patch[(distance > 21) & (distance < 25)], patch[distance < 10]
    # Цвет обода не важен: под мышью он зеленеет, а сбоку его задевают зубцы соседней шестерёнки.
    if center.mean() < 45 and numpy.ptp(center, axis=1).mean() < 20 and (ring.mean(axis=1) > center.mean() + 20).mean() > 0.4:
        return "empty"
    return "filled" if numpy.ptp(center, axis=1).mean() > 45 else None


def count_lives(image, title):
    """Сколько сердец закрашено в блоке «Жизни»; title: рамка этого слова."""
    unit = image.shape[0] / 1440
    middle = (title[0] + title[2]) / 2
    patch = crop(image, middle - 150 * unit, title[1] + 48 * unit, middle + 140 * unit, title[1] + 118 * unit)
    if patch is None:
        return None
    patch = patch.astype(int)
    red = ((patch[:, :, 2] > 110) & (patch[:, :, 2] - patch[:, :, 1] > 60)).astype(numpy.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(red, connectivity=8)
    return sum(1 for index in range(1, count) if stats[index][4] > 450 * unit * unit)


def is_pinned(image, x, y):
    """Закреплена ли колонка: у закреплённой булавка светится. (x, y): середина булавки."""
    unit = image.shape[0] / 1440
    patch = crop(image, x - 14 * unit, y - 14 * unit, x + 14 * unit, y + 14 * unit)
    return patch is not None and patch.mean() > 115


def has_discount(image, x, y):
    """Есть ли зелёный значок «Скидка 20%» над названием. (x, y): левый верхний угол названия."""
    unit = image.shape[0] / 1440
    for top, bottom in ((28, 4), (50, 32)):  # в колонке и в ограниченном предложении
        patch = crop(image, x + 145 * unit, y - top * unit, x + 225 * unit, y - bottom * unit)
        if patch is None:
            continue
        blue, green, red = (patch[:, :, i].astype(int) for i in range(3))
        if ((green > blue + 25) & (green > red + 25)).mean() > 0.3:
            return True
    return False
