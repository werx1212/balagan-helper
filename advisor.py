"""Помощник для «Балагана безумия»: читает экран и советует, что купить.

Запуск:            python advisor.py
Проверка на фото:  python advisor.py --image tests/shop_real.jpg

Программа только делает снимки экрана. Она не нажимает кнопки
и не обращается к процессу игры.
"""
import argparse
import copy
import difflib
import itertools
import json
import queue
import re
import sys
import threading
import time
from pathlib import Path

from digits import Digits
from journal import Journal
from slots import Icons, SouvenirIcons, backpack_scores, count_lives, has_discount, has_waiting_trinket, is_pinned, read_inventory, read_slots, read_sockets

FOLDER = Path(__file__).resolve().parent
CONFIG_FILE = FOLDER / "config.json"
SCAN_INTERVAL = 0.4   # лавка или выбор открыты
IDLE_INTERVAL = 1.0   # бой: реже, чтобы не отнимать кадры у игры

COMPONENT_WEIGHT = 0.6   # компонент ценится ниже готового предмета
PROGRESS_WEIGHT = 0.3    # и тем выше, чем больше остальных деталей уже куплено
MIN_VALUE = 12           # ниже этой оценки предмет не советуем
FREEZE_VALUE = 25        # от этой оценки предмет стоит закрепить, если не хватает золота
WEAK_VALUE = 20          # товар слабее этого хуже замены товаров, если золота хватает на неё и на покупку
AFTER_REROLL = 700       # столько золота должно остаться после замены, иначе новое не на что купить
SAVE_RATIO = 0.5         # не тратимся на товар, если он вдвое слабее того, на что копим
DISCOUNT = 0.2           # значок «Скидка 20%»
DISCOUNT_BONUS = 1.15    # во столько раз привлекательнее полезный предмет со скидкой
WAIT_WEIGHT = 0.6        # примочка, которой пока некуда встать, ценится ниже
WEAK_TRINKET = 8         # примочка слабее этого не стоит своей наценки
TRINKET_MARKUP = {"обычная": 250, "необычная": 500, "редкая": 800}  # наценка за примочку на предмете, снято с лавки
CURSE = 4                # штраф за жуткую примочку на предмете
LIFE_VALUES = {0: 90, 1: 55, 2: 20}  # ценность дополнительной жизни, когда их осталось столько
MAX_STEPS = 4            # покупок в одном плане
SAVE_ROUNDS = 3          # дольше копить не советуем
SELL_SHARE = 0.75        # игра возвращает три четверти цены
ACT_INCOME = {1: 1300, 2: 2400, 3: 3500}  # золото за раунд по главам, dotatrack.com
RANDOM_VALUES = {"обычная": 12, "необычная": 18, "редкая": 25, "легендарная": 35}  # карточка «случайная примочка»
BACKPACK_MATCH = 0.6     # сходство с картинкой в рюкзаке, если предмет точно был куплен
NO_DATA_DELTA = -5       # проходимость сборки, о которой мало данных
SOUVENIR_FIT = 0.1       # сколько п.п. сборке даёт взятый сувенир за каждый процент забегов с ним
MAIN_SOUVENIR_FIT = 2    # и ещё столько, если он у сборки главный
TRINKET_FIT = 0.05       # сколько п.п. даёт вставленная примочка за единицу её оценки
ITEM_FIT = 0.02          # сколько п.п. даёт готовый предмет за каждый процент забегов
SWITCH_MARGIN = 1        # на столько п.п. новая сборка должна быть лучше, чтобы сменить прежнюю
HERO_READS = 5           # столько раз подряд надо увидеть в лавке другого героя, чтобы поверить
SHOP_WIDTH = 1.17         # ширина лавки в долях высоты окна
STANDARD_HEIGHT = 1440   # к такой высоте приводится снимок
CRAFT_VALUE = 60         # все детали уже есть: остался рецепт, и предмет заработает
STARTED_VALUE = 40       # оценка предмета вне сборки, если почти все детали уже куплены
STARTED_SHARE = 0.5      # и такая доля цены уже должна быть вложена
LOOSE_LIMIT = 2          # с таким числом отдельных деталей новый предмет не начинаем
LOOSE_VALUE = 20         # деталь слабее этого покупаем, только если предмет уже начат
CHEAP_PART = 1000        # деталь дешевле этого берём, только когда она заканчивает предмет
CROWDED = 4              # с такого числа занятых ячеек советуем продавать ненужные детали
INVENTORY_SIZE = 6
TRINKET_WEIGHT = 0.4     # примочка ценится ниже предмета с той же долей забегов
TRINKET_PRICES = {"обычная": 500, "необычная": 1000, "редкая": 1200, "легендарная": 2400}  # сколько стоит отдельная примочка
FULL_VALUE = 40          # при полном инвентаре деталь слабее этого в рюкзак не берём
INCOME_SPREAD = 1.5      # доход за босса или пропущенную лавку не считаем обычным раундом
USELESS_HOST = 0.5
MAIN_TRINKET_WEIGHT = 0.8  # но примочка на способность, на которой держится сборка, важнее детали
GENERAL_WEIGHT = 0.5     # предмет популярен на герое, но не входит в выбранную сборку
NOTED_WINS = 20          # с такой поправки по победам говорим о ней в пояснении
SOUVENIR_VALUE = 60      # сувенир, на котором держится сборка
NEXT_SOUVENIRS = (50, 45, 40)  # следующие по популярности сувениры сборки
OWN_COLUMN_BONUS = 5     # деталь в колонке нужного предмета лучше такой же в чужой: колонку можно закрепить
SPARE_SOUVENIR = 30      # сувенир из советов редакции сайта для героя
DEFAULT_CONFIG = {"hero": "Legion Commander", "build": None, "reroll_price": 75,
                  "overlay": True, "auto": True, "journal": False}


# Модуль русского языка путает похожие буквы: ТООТН, ВИ6НТ. Возвращаем их в латиницу.
LOOKALIKE = str.maketrans({"а": "a", "в": "b", "е": "e", "з": "3", "и": "li", "к": "k", "м": "m", "н": "h", "о": "o",
                           "п": "n", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x", "ё": "e"})
RARITIES = {"обычная": 1, "необычная": 1.3, "редкая": 1.6, "легендарная": 2}
AMPLIFIERS = {"Augment Amplifier", "Neighbor Amplifier"}
LABELS_EN = {"cooldown": "перезарядка", "mana cost": "расход маны"}


def normalize(text):
    """Ключ для сравнения названий. O и 0, I, L и 1 распознавание не различает, поэтому они равны."""
    key = re.sub(r"[^a-z0-9]", "", text.lower().translate(LOOKALIKE))
    return key.translate(str.maketrans("0i1", "oll"))


def russian(text):
    return re.sub(r"[^а-яa-z ]", "", text.lower().replace("ё", "е")).strip()


def similar(first, second, cutoff):
    return difflib.SequenceMatcher(None, first, second).ratio() >= cutoff


def find_rarity(text):
    """«ОБЫЧ АЛ» тоже обычная. Из похожих берётся ближайшая, иначе необычная сойдёт за обычную."""
    match = difflib.get_close_matches(russian(text), RARITIES, n=1, cutoff=0.7)
    return match[0] if match and text.isupper() else None


def same_label(first, second):
    """Подписи примочек в игре и на сайте: «урон от копий» и «урон копья» совпадают по началам слов."""
    def stems(text):
        return {word[:3] for word in text.split() if len(word) > 2}
    return similar(first, second, 0.8) or stems(first) == stems(second) != set()


class Names:
    """Поиск названия с опечатками распознавания."""

    def __init__(self, names):
        self.by_key = {normalize(name): name for name in names}
        self.cache = {}

    def find(self, text):
        key = normalize(text)
        if key not in self.cache:
            match = [key] if key in self.by_key else []
            if not match and len(key) >= 4:
                match = difflib.get_close_matches(key, self.by_key, n=1, cutoff=0.76 if len(key) > 5 and text.isupper() else 0.84)
            self.cache[key] = self.by_key[match[0]] if match else None
        return self.cache[key]


class Knowledge:
    def __init__(self, path=FOLDER / "data.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        self.heroes, self.parts, self.prices = data["heroes"], data["parts"], data["prices"]
        self.souvenir_prices = data["souvenir_prices"]
        self.costs, self.recipe_costs = data["costs"], data["recipe_costs"]
        self.item_wins = data.get("item_wins", {})  # поправки по победам, считает train_items.py
        self.boots = {name for hero in self.heroes.values() for source in (hero, *hero["builds"])
                      for name in source["boots"]} | {"Power Treads", "Phase Boots", "Arcane Boots", "Tranquil Boots"}
        items = set(self.parts) | set(self.prices) | set(self.souvenir_prices) | set(data["item_names"])
        for components in self.parts.values():
            items.update(components)
        abilities = set()
        for hero in self.heroes.values():
            items.update(hero["items"], hero["boots"])
            abilities.update(hero["abilities"])
            for build in hero["builds"]:
                items.update(build["items"], build["boots"])
                abilities.update(trinket[0] for trinket in build["trinket_shares"])
        self.item_names, self.ability_names, self.hero_names = Names(items), Names(abilities), Names(self.heroes)

    def builds(self, hero_name):
        """Сборки героя от сильной к слабой; без данных о проходимости в конце."""
        def strength(build):
            return -999 if build["delta"] is None else build["delta"]
        return sorted(self.heroes[hero_name]["builds"], key=strength, reverse=True)

    def build(self, hero_name, build_name):
        builds = self.builds(hero_name)
        return next((b for b in builds if b["name"] == build_name), builds[0])

    def fit(self, hero_name, build, owned, trinkets, offered=()):
        """Насколько сборка подходит к тому, что выпало: (очки в п.п., что сыграло). offered: сувениры на выбор."""
        found = []
        shares = dict(build["souvenirs"])
        for name, share in build["start"].items():
            shares[name] = max(share, shares.get(name, 0))

        def souvenir(name):
            return shares.get(name, 0) * SOUVENIR_FIT + (MAIN_SOUVENIR_FIT if name == build["souvenir"] else 0)
        for name in owned:
            if name in self.souvenir_prices:
                found.append((souvenir(name), name))
            elif name in build["items"]:
                found.append((build["items"][name] * ITEM_FIT, name))
        found += [(self.trinket_value(build, trinket) * TRINKET_FIT, f"примочка {trinket[0]}") for trinket in trinkets]
        found.append(max(((souvenir(name), name) for name in offered), default=(0, "")))
        base = NO_DATA_DELTA if build["delta"] is None else build["delta"]
        reasons = [name for value, name in sorted(found, reverse=True) if value >= 1]
        return base + sum(value for value, _ in found), list(dict.fromkeys(reasons))

    def best_build(self, hero_name, current, owned, trinkets, offered=()):
        """Сборка, которая лучше подходит к выпавшему. Прежняя остаётся, пока новая не лучше заметно."""
        def score(build):
            return self.fit(hero_name, build, owned, trinkets, offered)[0]
        best = max(self.builds(hero_name), key=score)
        return best if score(best) >= score(current) + SWITCH_MARGIN else current

    def strongest(self, count):
        """Рейтинг: проходимость героя плюс поправка сборки, в п.п. к среднему по режиму."""
        rating = [(hero["delta"] + build["delta"], name, build["name"])
                  for name, hero in self.heroes.items()
                  for build in hero["builds"] if build["delta"] is not None]
        return sorted(rating, reverse=True)[:count]

    def souvenirs(self, hero_name, build):
        """Лучшие сувениры сборки: {название: очки}, от главного к запасным."""
        hero = self.heroes[hero_name]
        shares = dict(build["start"])
        for name, share in build["souvenirs"].items():
            shares[name] = max(share, shares.get(name, 0))
        shares.pop(build["souvenir"], None)
        result = {build["souvenir"]: SOUVENIR_VALUE}
        result.update(zip(sorted(shares, key=shares.get, reverse=True), NEXT_SOUVENIRS))
        for name in hero["souvenirs"]:
            result.setdefault(name, SPARE_SOUVENIR)
        return result

    def targets(self, hero_name, build, owned):
        """К чему идём: {предмет: доля забегов с поправкой на то, как часто с ним побеждают}."""
        hero = self.heroes[hero_name]
        targets = {item: share * GENERAL_WEIGHT for item, share in hero["items"].items()}
        targets.update(build["items"])
        all_boots = {**hero["boots"], **build["boots"]}
        if not any(item in all_boots for item in owned):
            targets.update(all_boots)  # ботинки от сборки почти не зависят
        for item, share in targets.items():  # больше чем вдвое не поднимаем: редкий предмет герою может не подходить
            targets[item] = max(share + min(self.item_wins.get(item, 0), share), 0)
        targets.update(self.souvenirs(hero_name, build))
        return targets

    def build_values(self, hero_name, build, owned):
        """Оценка того, что ещё нужно сборке, без начатого вне её."""
        result = {}
        for target, share in self.targets(hero_name, build, owned).items():
            if target not in owned:
                self._add(result, target, share, target, owned)
        return result

    def values(self, hero_name, build, owned):
        """Оценка каждого полезного предмета: (очки, во что собирается)."""
        targets, result = self.targets(hero_name, build, owned), self.build_values(hero_name, build, owned)
        for target, value in self.started(hero_name, build, owned):
            if target not in targets:
                self._add(result, target, value, target, owned)
        return result

    def wanted(self, hero_name, build):
        """К чему сборка идёт: её предметы, предметы героя и их детали."""
        hero = self.heroes[hero_name]
        goals = {*build["items"], *build["boots"], *hero["items"], *hero["boots"], *self.souvenirs(hero_name, build)}
        return goals.union(*(self.all_parts(goal) for goal in goals))

    def host_weight(self, offer, price):
        """Примочка на ненужном предмете: он займёт место, а платить придётся и за него."""
        return USELESS_HOST * min(1, TRINKET_PRICES[offer.trinket[2]] / price) if price else USELESS_HOST

    def completes(self, item, owned):
        """Соберётся ли из этой детали предмет сразу, без новой занятой ячейки."""
        return any(item in parts and all(part in owned for part in parts if part != item) for parts in self.parts.values())

    def started(self, hero_name, build, owned):
        """Что можно достроить из купленного вне сборки: [(предмет, очки)]. Чем больше уже вложено, тем ценнее."""
        extra, result = {item for _, item in self.spare(hero_name, build, owned)}, []
        for target, parts in self.parts.items():
            if target in owned or not extra.intersection(parts):
                continue
            costs = [self.cost(part) for part in parts]
            whole = [1] * len(parts) if None in costs else costs  # цену не знаем: считаем детали поровну
            recipe = 0 if None in costs else self.recipe_costs.get(target, 0)
            have = sum(cost for part, cost in zip(parts, whole) if part in owned)
            share = have / (sum(whole) + recipe)
            if share >= STARTED_SHARE:  # из-за одной дешёвой детали новый предмет не начинаем
                result.append((target, STARTED_VALUE * share))
        return result

    def trinket_value(self, build, trinket):
        """Доля забегов сборки с такой примочкой, с поправкой на редкость."""
        ability, rows, rarity = trinket
        labels = []
        for row in rows:
            label = russian(row.split(":")[0])
            labels.append(next((ru for en, ru in LABELS_EN.items() if similar(label, en, 0.6)), label))
        shares = [share for name, wanted, share in build["trinket_shares"] if name == ability
                  and any(same_label(label, russian(wanted)) for label in labels)]
        weight = MAIN_TRINKET_WEIGHT if ability in build["name"] else TRINKET_WEIGHT
        return max(shares, default=0) * weight * RARITIES[rarity]

    def all_parts(self, item):
        """Детали предмета вместе с деталями деталей."""
        found = []
        for part in self.parts.get(item, []):
            found += [part, *self.all_parts(part)]
        return found

    def cost(self, item):
        """Цена предмета без примочек или None, если не знаем."""
        if item in self.costs:
            return self.costs[item]
        if item in self.prices:
            return self.prices[item]
        parts = [self.cost(part) for part in self.parts.get(item, [])]
        if item not in self.recipe_costs or not parts or None in parts:
            return None
        return sum(parts) + self.recipe_costs[item]

    def spare(self, hero_name, build, owned):
        """Купленное, которое сборке не нужно или уже не нужно: [(сколько вернут, предмет)], от дешёвых."""
        kept = {*build["items"], *build["boots"], *self.boots, *self.souvenir_prices, "Fragile Egg"}
        kept.update(item for item, share in self.heroes[hero_name]["items"].items() if share * GENERAL_WEIGHT >= MIN_VALUE)
        result = []
        for item in owned:
            if item in kept or not self.cost(item):
                continue
            # Деталь нужна, пока не собрано то, куда она идёт: у готового Аганима деталей больше не просим.
            rest = [other for other in owned if other != item]
            values = self.build_values(hero_name, build, rest)
            started = any(item in parts and values.get(target, (0, ""))[0] >= MIN_VALUE and any(part in rest for part in parts)
                          for target, parts in self.parts.items())
            if not started and values.get(item, (0, ""))[0] < MIN_VALUE:
                result.append((round(self.cost(item) * SELL_SHARE), item))
        return sorted(result)

    def loose(self, build, owned):
        """Детали, которые просто занимают место: сами по себе они почти ничего не дают."""
        return [item for item in owned if item not in self.parts and item not in build["items"] and item not in self.boots
                and item not in build["boots"] and item not in self.souvenir_prices and item != "Fragile Egg"]

    def learn_recipes(self, screen):
        """Колонка лавки показывает рецепт целиком: запоминаем те, которых нет в data.json."""
        for offer in screen.offers:  # обычная цена нужна, чтобы знать, сколько вернут при продаже
            if offer.price and offer.goal and not offer.is_trinket and offer.markup is not None:
                self.costs.setdefault(offer.name, offer.full_price - offer.markup)
        for goal, _ in screen.goals:
            column = [o for o in screen.offers if o.goal == goal and not o.is_trinket and (o.price or o.owned)]
            parts = [o.name for o in column]
            if not screen.totals.get(goal) or sum(o.price or 0 for o in column) > screen.totals[goal]:
                continue  # в колонку попало чужое
            if len(parts) > 1 and len(parts) > len(self.parts.get(goal, [])):
                self.parts[goal] = parts

    def _add(self, result, item, value, target, owned):
        if value > result.get(item, (0, ""))[0]:
            result[item] = (value, target)
        parts = self.parts.get(item, [])
        ready = sum(part in owned for part in parts) / max(len(parts), 1)
        for part in parts:
            if part not in owned:
                self._add(result, part, value * (COMPONENT_WEIGHT + PROGRESS_WEIGHT * ready), target, owned)


TRINKET_PIN = "примочки"


class Offer:
    """То, что предлагают на экране: предмет, сувенир или примочка."""

    def __init__(self, name, box, price=None, goal=None, owned=False):
        self.name, self.box, self.price, self.goal, self.owned = name, box, price, goal, owned
        self.trinket = None       # (способность, подписи, редкость), если на предмете есть примочка
        self.is_trinket = False   # примочка продаётся сама по себе
        self.cursed = False       # на предмете жуткая примочка со штрафом
        self.discount = False     # на предмете значок скидки
        self.rarity = None        # у карточки «случайная примочка»
        self.foreign = False      # лежит в колонке, которая сборке не нужна
        self.outside = False      # сборке не нужен: только ради примочки или чтобы достроить начатое
        self.place = None         # куда встанет отдельная примочка, см. trinket_place
        self.kind = "offer"       # "column": вся колонка сразу, "life": дополнительная жизнь

    @property
    def key(self):
        return self.name, self.price, self.goal, self.owned, str(self.trinket), self.discount

    @property
    def full_price(self):
        """Цена без скидки."""
        return round(self.price / (1 - DISCOUNT)) if self.discount else self.price

    @property
    def markup(self):
        """Наценка за примочку до скидки. None, если для такой редкости её не знаем."""
        return TRINKET_MARKUP.get(self.trinket[2]) if self.trinket else 0


class Screen:
    """Разобранный кадр. offers пуст, если ни лавка, ни выбор не открыты."""

    def __init__(self):
        self.hero = self.gold = self.reroll = self.taken = None
        self.free = False
        self.offers = []
        self.goals = []  # [(предмет, box)]: что собирают колонки лавки
        self.totals = {}  # {предмет: сколько стоит купить всю колонку сразу}
        self.lives = self.life_price = self.life_box = None
        self.inserting = None  # примочка (способность, подписи, редкость), которую просят вставить
        self.slots = []        # предметы инвентаря на экране вставки
        self.inventory, self.cells = [], {}  # предметы списком и по местам
        self.backpack = {}     # {место: {предмет: сходство}} для занятых ячеек рюкзака
        self.sockets = None    # {предмет: сколько пустых ячеек}, None если точки видны не у всех предметов
        self.waiting = False   # купленная примочка ждёт справа от инвентаря
        self.unknown = None    # неузнанные места, None если инвентаря не видно
        self.covered = False   # лавку закрыла всплывающая подсказка
        self.souvenirs = []    # взятые сувениры, узнанные по значкам
        self.pinned = set()    # названия закреплённых колонок и TRINKET_PIN
        self.act = None        # глава следующего раунда
        self.picking = False    # выбор героя или улучшений перед забегом
        self.entrance = False   # вступление, первый бесплатный сувенир
        self.last_shop = False  # дальше только гранд-финал, копить незачем

    @property
    def look(self):
        """То, что видно в лавке, без мелких подписей: они читаются каждый раз чуть иначе."""
        slots = [(slot.name, slot.empty, slot.filled) for slot in self.slots]
        return (self.free, [name for name, _ in self.goals], self.totals, self.reroll, self.life_price, slots,
                [(o.name, o.price, o.goal, o.owned, o.discount) for o in self.offers])

    @property
    def key(self):
        slots = [(slot.name, slot.empty, slot.filled) for slot in self.slots]
        return (self.free, self.reroll, [offer.key for offer in self.offers], self.totals, self.lives, self.life_price,
                self.inserting, slots, self.inventory, self.pinned, self.act, self.sockets, self.waiting)


def last_number(text):
    """Последнее число строки: «1 600 А 1 850» даёт 1850. У зачёркнутой старой цены новая стоит правее."""
    compact = re.sub(r"(?<=\d) (?=\d{3}\b)", "", text.replace("З", "3").replace("О", "0"))
    numbers = re.findall(r"\d+", compact)
    if not numbers:
        return None
    return int(numbers[-1]) if len(numbers[-1]) <= 5 else int(numbers[-1][-3:])


def read_screen(boxes, image, knowledge, digits, icons):
    """boxes: [(текст, x1, y1, x2, y2)] всего окна игры. Размеры интерфейса зависят от высоты окна.

    Золото и цены читает digits: обычное распознавание теряет в них единицу (1 031 превращается в 31).
    """
    height, width = image.shape[:2]
    screen, unit, middle = Screen(), height / 1440, width / 2

    def number(x1, y1, x2, y2):
        x1, y1, x2, y2 = (max(0, round(v)) for v in (x1, y1, x2, y2))
        return digits.read(image[y1:y2, x1:x2], unit) if x2 > x1 and y2 > y1 else None

    def price(*box):
        """Цена. Число меньше 25 бывает только обрывком большего."""
        value = number(*box)
        return value if value and value >= 25 else None

    screen.gold = number(width - 210 * unit, 1365 * unit, width - 15 * unit, 1420 * unit)
    rarities, names, totals, curses, slots_title, craft_line = [], [], [], [], None, None
    for first in boxes:  # узор под редкостью рвёт слово: «ОБ» и «ЧНАЯ»
        for second in boxes:
            joined = f"{first[0]}{second[0]}"
            if (abs(first[2] - second[2]) < 5 * unit and 0 < second[1] - first[3] < 30 * unit
                    and find_rarity(joined) and not find_rarity(second[0])):
                rarities.append((find_rarity(joined), (joined, *first[1:3], *second[3:])))
    screen.picking = any(re.search("выберите героя|улучшения перед началом", box[0].lower()) for box in boxes)
    for box in boxes:
        text, x1, y1, x2, y2 = box
        center = (x1 + x2) / 2
        lower = text.lower()
        if screen.picking and x1 < 200 * unit and 180 * unit < y1 < 240 * unit:  # имя над портретом выбранного героя
            screen.hero = knowledge.hero_names.find(text) or screen.hero
        if y1 < 100 * unit and similar(russian(text), "вступление", 0.8):
            screen.entrance = True
        if y1 > 1200 * unit and y2 < 1262 * unit and middle - 560 * unit < center < middle - 250 * unit:
            screen.hero = knowledge.hero_names.find(text) or screen.hero
        if "заменить" in lower:
            written = last_number(text) or 0  # значок стрелок читается как цифра, а цена бывает отдельной строкой
            screen.reroll = (written if written >= 25
                             else price(x2 + 4 * unit, y1 - 4 * unit, x2 + 95 * unit, y2 + 6 * unit))
        if "создать из" in lower:
            craft_line = box
        # «Выберите награду!», «Выберите бесплатный сувенир!». А «Выберите ячейку…» просит вставить примочку.
        if "выберите" in lower and "ячейк" not in lower and re.search("наград|бесплатн|сувенир|примочк", lower):
            screen.free = True
        if lower.startswith("далее"):
            act = re.search(r"раунд\D{0,3}([123])", lower)
            screen.act = int(act[1]) if act else None
            screen.last_shop = "гранд" in lower
        if similar(russian(text), TRINKET_PIN, 0.8) and y1 < 200 * unit and is_pinned(image, x2 + 27 * unit, y1 + 8 * unit):
            screen.pinned.add(TRINKET_PIN)
        if "цена продажи" in lower or lower.strip() == "подробнее" or re.match(r"(тип|активное|пассивное)\s*:", lower):
            screen.covered = True
        if "выберите" in lower and "ячейк" in lower:
            slots_title = box[1:]
        if similar(russian(text), "жизни", 0.8) and center > middle + 300 * unit:
            cost = price(center - 65 * unit, y1 + 132 * unit, center + 65 * unit, y1 + 168 * unit)
            if cost:
                screen.lives, screen.life_price = count_lives(image, box[1:]), cost
                screen.life_box = (center - 150 * unit, y1 + 30 * unit, center + 150 * unit, y1 + 165 * unit)
        if "получает" in lower and "сувенир" in lower:
            screen.taken = knowledge.item_names.find(re.split("сувенир", text, flags=re.IGNORECASE)[1])
        if not (100 * unit < y1 < 1150 * unit and abs(center - middle) < 860 * unit):
            continue
        if text.isupper() and similar(russian(text), "жуткая", 0.75):
            curses.append(box)
        rarity = find_rarity(text)
        name = knowledge.item_names.find(text) or knowledge.ability_names.find(text)
        if rarity:
            rarities.append((rarity, box))
        elif similar(russian(text), "всего", 0.75) or lower.startswith("всего"):
            totals.append(box)
        elif name:
            names.append((name, box))

    def same_column(first, second):
        return abs((first[1] + first[3]) / 2 - (second[1] + second[3]) / 2) < 200 * unit

    def below(box, distance):
        """Строки под box в той же колонке, сверху вниз."""
        rows = [b for b in boxes if 0 < b[2] - box[2] < distance * unit and same_column(box, b)]
        return sorted(rows, key=lambda b: b[2])

    # Заголовок колонки: название прямо над строкой «Всего».
    goal_rows = []
    for total in totals:
        above = [n for n in names if 0 < total[2] - n[1][2] < 230 * unit and same_column(total, n[1])]
        if above:
            goal_rows.append(max(above, key=lambda n: n[1][2]))
            _, x1, y1, _, y2 = total
            screen.totals[goal_rows[-1][0]] = price(x1 + 65 * unit, y1 - 4 * unit, x1 + 225 * unit, y2 + 6 * unit)
    screen.goals = [(name, box[1:]) for name, box in goal_rows]
    if screen.goals and screen.reroll is None:  # подпись кнопки не прочиталась, но место цены известно
        screen.reroll = price(middle + 136 * unit, 1172 * unit, middle + 255 * unit, 1206 * unit)
    screen.pinned |= {name for name, box in goal_rows if is_pinned(image, (box[1] + box[3]) / 2, box[2] + 45 * unit)}
    rest = [n for n in names if n not in goal_rows]

    # Примочка: ближайшее название над строкой редкости.
    trinkets = []
    for rarity, line in rarities:
        above = [n for n in rest if 0 < line[2] - n[1][2] < 420 * unit and same_column(line, n[1])]
        if above:
            owner = max(above, key=lambda n: n[1][2])
            rest.remove(owner)
            rows = [b[0] for b in below(owner[1], (line[2] - owner[1][2]) / unit - 1)]
            trinkets.append((owner[0], owner[1], rows, rarity, line))

    for name, box in rest:
        goal = next((g for g, goal_box in goal_rows if same_column(box, goal_box)), None)
        offer = Offer(name, box[1:], goal=goal)
        offer.owned = any("есть у" in row[0].lower() for row in below(box, 40))
        if not offer.owned:
            _, x1, y1, x2, y2 = box
            offer.price = price(x1 - 6 * unit, y2 + unit, x1 + 225 * unit, y2 + 28 * unit)  # монеты справа целиком: их обрезок похож на цифру
            if offer.price is None and goal is None:  # ограниченное предложение: цена ниже и по центру
                offer.price = price(x1 - 25 * unit, y1 + 54 * unit, x1 + 135 * unit, y1 + 80 * unit)
        if not screen.free and offer.price is None and not offer.owned:
            continue  # заголовок колонки или всплывающая подсказка, а не товар
        offer.discount = bool(offer.price) and not screen.free and has_discount(image, box[1], box[2])
        screen.offers.append(offer)
    if screen.free:
        for text, *box in boxes:  # «РЕДКАЯ ПРИМОЧКА ДЛЯ СУВЕНИРА»: что выпадет, неизвестно
            words = russian(text).split()
            if text.isupper() and len(words) > 1 and words[1].startswith("примочк") and find_rarity(words[0].upper()):
                offer = Offer("случайную примочку", tuple(box))
                offer.kind, offer.rarity = "random", find_rarity(words[0].upper())
                screen.offers.append(offer)
    if craft_line:  # «Можно создать из инвентаря»: названия нет, только картинка и цена рецепта
        _, _, y1, x2, _ = craft_line
        icon = (x2 + 30 * unit, y1 - 17 * unit, x2 + 108 * unit, y1 + 38 * unit)
        craft = Offer(icons.find(image, icon), (*icon[:2], icon[2] + 125 * unit, icon[3]))
        craft.price, craft.kind = price(x2 + 118 * unit, y1 - 4 * unit, x2 + 245 * unit, y1 + 26 * unit), "craft"
        if craft.name and craft.price:
            screen.offers.append(craft)
    for name, box, rows, rarity, line in trinkets:
        hosts = [o for o in screen.offers if 0 < box[2] - o.box[1] < 110 * unit and same_column(box, (0, *o.box))]
        if hosts:
            max(hosts, key=lambda o: o.box[1]).trinket = (name, rows, rarity)
            continue
        offer = Offer(name, box[1:])
        offer.is_trinket, offer.trinket = True, (name, rows, rarity)
        for row in below(line, 110):  # между редкостью и ценой бывает строка со штрафом
            if last_number(row[0]) and not re.search(r"[A-Za-zА-Яа-я]{3}|[%+-]", row[0].replace("О", "0")):
                offer.price = price(row[1] - 45 * unit, row[2] - 5 * unit, row[3] + 5 * unit, row[4] + 5 * unit)
                break
        screen.offers.append(offer)

    for offer in screen.offers:  # редкость на экране мелкая и читается с ошибками, а наценка её выдаёт
        base = knowledge.costs.get(offer.name)
        if offer.trinket and not offer.is_trinket and offer.price and base:
            rarity = next((name for name, extra in TRINKET_MARKUP.items()
                           if abs(offer.full_price - base - extra) <= 25), offer.trinket[2])
            offer.trinket = (*offer.trinket[:2], rarity)

    for line in curses:
        hosts = [o for o in screen.offers if 0 < line[2] - o.box[1] < 200 * unit and same_column(line, (0, *o.box))]
        if hosts:
            max(hosts, key=lambda o: o.box[1]).cursed = True

    if slots_title:  # лавка под этим окном видна, но сейчас нужно выбрать предмет
        above = [t for t in trinkets if t[1][2] < slots_title[1] and slots_title[0] < t[1][1] < slots_title[2]]
        if above:
            name, _, rows, rarity, _ = max(above, key=lambda t: t[1][2])
            screen.inserting = (name, rows, rarity)
        screen.slots = read_slots(image, slots_title, icons, read_inventory(image, icons)[0])
        screen.offers, screen.goals, screen.totals, screen.free = [], [], {}, False
    elif screen.free:
        for offer in screen.offers:  # числа в описаниях карточек не цены
            offer.price = None
    elif screen.reroll is None and not screen.goals:
        screen.offers = []  # случайное совпадение в бою или в подсказке
    if screen.hero:
        screen.cells, screen.unknown = read_inventory(image, icons)
        screen.inventory = list(screen.cells.values())
        sockets = read_sockets(image, screen.cells)
        if not screen.unknown and set(sockets) == {place for place in screen.cells if place[0] < 2}:
            screen.sockets = {}
            for place, empty in sockets.items():
                name = screen.cells[place]
                screen.sockets[name] = screen.sockets.get(name, 0) + empty
        screen.waiting = has_waiting_trinket(image)
        screen.backpack = {place: backpack_scores(image, icons, place[1]) for place in screen.unknown or () if place[0] == 2}
    screen.offers.sort(key=lambda o: (o.box[0] // (200 * unit), o.box[1]))
    return screen


def staying(knowledge, hero, build, name, filled=0):
    """Насколько точно предмет останется до конца: (оценка, почему). При сборке примочки переходят в новый предмет."""
    kept = {**build["items"], **build["boots"]}
    if name in kept:
        return 3, "он остаётся в сборке до конца"
    targets = [item for item in kept if name in knowledge.all_parts(item)]
    if targets:
        return 2.5, f"из него соберётся {max(targets, key=kept.get)}, примочка сохранится"
    if name and (name in knowledge.boots or any(name in knowledge.all_parts(boots) for boots in knowledge.boots)):
        return 2, "ботинки останутся с тобой, при улучшении примочка сохранится"
    if filled > 1:
        return 1.5, "в него уже вложены примочки, такой предмет не продают"
    if name in knowledge.wanted(hero, build):
        return 1.2, "он может пойти в сборку"
    return 1, "других подходящих ячеек нет"


def next_item(knowledge, build, owned):
    """Предмет сборки, который ещё предстоит собрать: в нём появятся новые ячейки."""
    left = {item: share for item, share in {**build["boots"], **build["items"]}.items() if item not in owned}
    return max(left, key=left.get, default=None)


def free_places(knowledge, hero, build, screen):
    """Предметы с пустыми ячейками, которые стоит занимать: от самых надёжных, по разу на каждую ячейку."""
    rated = sorted(screen.sockets or {}, key=lambda item: -staying(knowledge, hero, build, item)[0])
    return [item for item in rated if staying(knowledge, hero, build, item)[0] > 1 for _ in range(screen.sockets[item])]


def trinket_place(knowledge, hero, build, screen, owned):
    """Куда денется купленная примочка: ("now", предмет), ("wait", будущий предмет), ("none", None) или None, если ячеек не видно."""
    if screen.sockets is None:
        return None
    free = free_places(knowledge, hero, build, screen)
    if len(free) > screen.waiting:  # первую ячейку займёт та, что уже ждёт
        return "now", free[screen.waiting]
    future = next_item(knowledge, build, owned)
    if screen.waiting or screen.last_shop or not future:
        return "none", None
    return "wait", future


def judge(knowledge, hero, build, screen, owned):
    """Оценка каждого предложения: [(очки, пояснение)]."""
    values = knowledge.values(hero, build, owned)
    souvenirs = knowledge.souvenirs(hero, build)
    wanted = knowledge.wanted(hero, build)
    result = []
    for offer in screen.offers:
        value, target = (0, "") if offer.is_trinket else values.get(offer.name, (0, ""))
        goal_value = values.get(offer.goal, (0, ""))[0] * COMPONENT_WEIGHT
        if goal_value > value and offer.goal != offer.name:
            value, target = goal_value, offer.goal
        if value and offer.goal == target:
            value += OWN_COLUMN_BONUS
        if value and offer.kind == "craft":
            value = max(value, CRAFT_VALUE)
        reasons = []
        offer.outside = not offer.is_trinket and (value < MIN_VALUE or target not in wanted)
        if offer.kind == "random":
            result.append((RANDOM_VALUES[offer.rarity], f"случайная, {offer.rarity}"))
            continue
        if offer.owned or (offer.name in owned and offer.name in knowledge.souvenir_prices and not offer.is_trinket):
            result.append((0, "уже есть"))
            continue
        if value >= MIN_VALUE:
            if offer.name == build["souvenir"]:
                reasons.append("главный сувенир сборки")
            elif offer.name in souvenirs:
                reasons.append("сильный сувенир" if value > SPARE_SOUVENIR else "запасной сувенир")
            elif target != offer.name:
                reasons.append(f"деталь для {target}")
            elif offer.name in build["items"] or offer.name in build["boots"]:
                share = build["items"].get(offer.name) or build["boots"][offer.name]
                wins = knowledge.item_wins.get(offer.name, 0)
                reasons.append(f"в сборке у {share:.0f} % игроков"
                               + (", с ним чаще побеждают" if wins >= NOTED_WINS else ", но с ним реже побеждают" if wins <= -NOTED_WINS else ""))
            elif offer.name in knowledge.heroes[hero]["items"]:
                reasons.append("запасной вариант")
            else:
                reasons.append("достроить начатое")
        if offer.trinket:
            bonus = knowledge.trinket_value(build, offer.trinket)
            offer.place = trinket_place(knowledge, hero, build, screen, owned) if offer.is_trinket else None
            if offer.place and offer.place[0] == "wait":
                bonus = bonus * WAIT_WEIGHT if bonus >= LOOSE_VALUE else 0  # слабую ради ожидания не берём
            elif offer.place and offer.place[0] == "none":
                bonus = 0
            if offer.outside:
                bonus *= knowledge.host_weight(offer, offer.price)
            value += bonus
            if bonus:
                reasons.append(f"примочка на {offer.trinket[0]}" + (", сам предмет сборке не нужен" if offer.outside else ""))
            if value >= MIN_VALUE and offer.price and offer.markup and not offer.is_trinket and bonus < WEAK_TRINKET:
                value *= 1 - offer.markup / offer.full_price
                extra = round(offer.markup * offer.price / offer.full_price)
                reasons.append(f"переплата {extra} за слабую примочку")
        if offer.discount and value >= MIN_VALUE:
            value *= DISCOUNT_BONUS
            reasons.append(f"скидка, выгода {offer.full_price - offer.price}")
        if offer.cursed and value:
            value = max(value - CURSE, 0)
        result.append((value, " + ".join(reasons) if value >= MIN_VALUE else "не для этой сборки"))
    return result


def title(offer):
    if offer.kind == "life":
        return "дополнительную жизнь"
    if offer.kind == "column":
        return f"{offer.name} целиком"
    if offer.kind == "craft":
        return f"рецепт {offer.name} (собрать из инвентаря)"
    return f"примочку {offer.name}" if offer.is_trinket else offer.name


def candidates(knowledge, hero, build, screen, owned, offers):
    """Всё, что можно купить: [(очки, товар, пояснение)]. Кроме отдельных товаров это колонка целиком и жизнь."""
    part = Screen()
    part.offers, part.sockets, part.waiting, part.last_shop = offers, screen.sockets, screen.waiting, screen.last_shop
    rated = judge(knowledge, hero, build, part, owned)
    result = [(value, offer, note) for offer, (value, note) in zip(offers, rated)]
    values, wanted = knowledge.values(hero, build, owned), knowledge.wanted(hero, build)
    for name, box in screen.goals:
        value, target = values.get(name, (0, ""))
        column = [offer for offer in offers if offer.goal == name]
        if not value or not column or not screen.totals.get(name):
            continue
        done = sum(o.price or 0 for o in screen.offers if o.goal == name and o not in offers)  # уже в плане
        whole = Offer(name, box, screen.totals[name] - done, name)
        whole.kind, whole.outside = "column", target not in wanted
        value += sum(knowledge.trinket_value(build, o.trinket) * (knowledge.host_weight(o, o.price) if whole.outside else 1)
                     for o in column if o.trinket and not o.owned)
        result.append((value, whole, ("в сборке" if name in build["items"] or name in build["boots"] else "достроить начатое")
                       if target == name else f"деталь для {target}" if target else ""))
    if screen.life_price and screen.lives in LIFE_VALUES:
        life = Offer("Жизнь", screen.life_box, screen.life_price)
        life.kind = "life"
        result.append((LIFE_VALUES[screen.lives], life, f"осталось жизней: {screen.lives}"))
    return [item for item in result if item[0] >= MIN_VALUE]


class Plan:
    def __init__(self, steps, pins, left, change, dear):
        self.steps = steps    # [(товар, пояснение)] по порядку
        self.pins = pins      # [(что закрепить, товар)]
        self.left = left      # золото после покупок
        self.change = change  # заменить ли потом товары
        self.dear = dear      # [(очки, товар, пояснение)] полезное не по карману, от лучшего


def make_plan(knowledge, hero, build, gold, screen, owned, reroll_price, income):
    """Раскладывает всё золото: что купить по порядку, что закрепить, на что копить."""
    owned, offers, bought_life, steps, pins = list(owned), list(screen.offers), False, [], []
    wanted = knowledge.wanted(hero, build)
    screen = copy.copy(screen)  # ячейки по ходу плана меняются
    screen.sockets = None if screen.sockets is None else dict(screen.sockets)

    def fill_sockets(offer):
        """Как покупка меняет ячейки: у каждой детали своя, при сборке они складываются."""
        if screen.sockets is None:
            return
        if offer.is_trinket:
            state, item = offer.place or (None, None)
            if state == "now":
                screen.sockets[item] -= 1
            elif state == "wait":
                screen.waiting = True
        elif offer.kind == "column":
            parts = [o for o in offers if o.goal == offer.name]
            screen.sockets[offer.name] = sum(screen.sockets.pop(o.name, 0) if o.owned else not o.trinket for o in parts)
        elif offer.kind == "craft":
            screen.sockets[offer.name] = sum(screen.sockets.pop(part, 0) for part in knowledge.parts.get(offer.name, []))
        elif offer.kind == "offer" and not offer.trinket and offer.name not in knowledge.parts:
            screen.sockets[offer.name] = 1

    def cheaper(offer):
        """Есть ли в лавке такая же вещь дешевле. С хорошей примочкой это уже другая вещь."""
        if offer.kind != "offer" or offer.is_trinket or offer.trinket and knowledge.trinket_value(build, offer.trinket) >= WEAK_TRINKET:
            return False
        return any(o.name == offer.name and not o.is_trinket and o.price and o.price < offer.price for o in offers)

    def lasting(offer):
        """Стоит ли ждать товар. Ради обычной детали чужую колонку не держим: такая же попадётся ещё."""
        if offer.outside and offer.kind != "craft":
            return False
        return (offer.kind != "offer" or offer.is_trinket or offer.goal in wanted or offer.discount
                or bool(offer.trinket) and knowledge.trinket_value(build, offer.trinket) >= WEAK_TRINKET)

    def fits(value, offer):
        """При полном инвентаре слабую деталь класть некуда: в рюкзаке она не работает."""
        items = [item for item in owned if item not in knowledge.souvenir_prices]
        if offer.kind != "offer" or offer.is_trinket or len(items) < INVENTORY_SIZE or value >= FULL_VALUE:
            return True
        return knowledge.completes(offer.name, owned) or any(back < offer.price for back, _ in knowledge.spare(hero, build, owned))

    def finishes(offer):
        """Соберётся ли нужный предмет сразу: последняя деталь, и на рецепт золота тоже хватает."""
        return any(target in wanted and target not in owned and offer.name in parts
                   and all(part in owned for part in parts if part != offer.name)
                   and gold >= offer.price + knowledge.recipe_costs.get(target, 0) for target, parts in knowledge.parts.items())

    def carrier(offer):
        """Деталь с сильной примочкой, которая и сама сборке очень нужна: примочка останется в готовом предмете."""
        return (bool(offer.trinket) and knowledge.trinket_value(build, offer.trinket) >= LOOSE_VALUE
                and knowledge.build_values(hero, build, owned).get(offer.name, (0, ""))[0] >= LOOSE_VALUE)

    def early(offer):
        """Дешёвая деталь раньше времени: кольца и шапки берём последними, иначе они забивают инвентарь."""
        if offer.name in final or (offer.full_price - (offer.markup or 0)) >= CHEAP_PART:
            return False
        if carrier(offer) or finishes(offer):
            return False
        rest = (screen.totals.get(offer.goal) or 0) - sum(o.price or 0 for o in screen.offers if o.goal == offer.goal and o not in offers)
        return not (offer.discount and offer.goal in wanted and 0 < rest <= gold + income)  # скидка, а остальное купим через раунд

    def scattered(value, offer):
        """Лишняя отдельная деталь: предмет из неё ещё не начат, а место она займёт."""
        if offer.kind != "offer" or offer.is_trinket:
            return False
        if early(offer):
            return True
        if offer.name in knowledge.parts or offer.name in final:
            return False
        if carrier(offer) or finishes(offer):
            return False
        if offer.outside:
            return True  # и с хорошей примочкой: вещь навсегда займёт место, а примочки продаются отдельно
        if offer.name in [item for _, item in knowledge.spare(hero, build, owned + [offer.name])]:
            return True  # сразу после покупки пришлось бы продавать
        for target, parts in knowledge.parts.items():
            if target in wanted and target not in owned and offer.name in parts and any(part in owned for part in parts):
                return False
        if offer.trinket:  # одна примочка ненужную деталь нужной не делает
            value = min(value, knowledge.values(hero, build, owned).get(offer.name, (0, ""))[0])
        return value < LOOSE_VALUE or len(knowledge.loose(build, owned)) >= LOOSE_LIMIT

    final = {*build["items"], *build["boots"], *knowledge.boots}
    while True:
        found = [c for c in candidates(knowledge, hero, build, screen, owned, offers)
                 if not (bought_life and c[1].kind == "life")]
        taken = {o.name for o, _ in steps}
        found = [c for c in found if c[1].kind != "column" or c[1].name not in taken
                 and not (c[1].outside and taken.intersection(knowledge.parts.get(c[1].name, [])))]  # деталь куплена для другого
        # Ограниченное предложение закрепить нельзя, к следующей лавке оно пропадёт: копить на него незачем.
        dear = sorted((c for c in found if c[0] >= FREEZE_VALUE and c[1].price and c[1].price > gold
                       and (c[1].goal or c[1].is_trinket or c[1].kind in ("life", "craft")) and lasting(c[1])), key=lambda c: -c[0])
        goal = dear[0][0] if dear else 0

        def allowed(value, offer, price):
            """Не мешает ли покупка накопить на самое нужное."""
            if not dear or screen.last_shop or value >= goal:
                return True
            target = dear[0][1]
            if offer and offer.goal and offer.goal == target.goal:
                return True  # шаг к той же колонке
            wait, wait_after = (-(-(target.price - money) // income) for money in (gold, gold - price))
            return wait_after == wait or wait > 1 and value >= goal * SAVE_RATIO

        weakest = WEAK_VALUE if gold >= reroll_price + AFTER_REROLL else MIN_VALUE
        ready = [c for c in found if c[1].price and c[1].price <= gold and c[0] >= weakest and allowed(c[0], c[1], c[1].price)
                 and fits(c[0], c[1]) and not cheaper(c[1]) and not scattered(c[0], c[1])]
        if not ready or len(steps) == MAX_STEPS:
            break
        _, best, note = min(ready, key=lambda c: (-c[0], c[1].price))  # при равной пользе дешевле
        steps.append((best, note))
        gold -= best.price
        best.place = best.place and tuple(best.place)
        fill_sockets(best)
        if best.kind == "life":
            bought_life = True
        elif best.kind == "column":
            parts = [o.name for o in offers if o.goal == best.name]
            owned = [item for item in owned if item not in parts] + [best.name]
            offers = [o for o in offers if o.goal != best.name]
        else:
            # Одинаковая деталь в другой колонке после покупки тоже станет «Есть у вас».
            offers = [o for o in offers if o is not best and (best.is_trinket or o.is_trinket or o.name != best.name)]
            if not best.is_trinket:
                owned.append(best.name)
    for _, offer, _ in dear:
        if offer.kind not in ("life", "craft") and not screen.last_shop:
            pin = TRINKET_PIN if offer.is_trinket else offer.goal
            if pin not in [p[0] for p in pins]:
                offer.foreign = not offer.is_trinket and offer.goal not in wanted
                pins.append((pin, offer))
    change = not ready and gold >= reroll_price + AFTER_REROLL and (not dear or screen.last_shop)
    return Plan(steps, pins[:2], gold, change, dear)


def useless_pins(knowledge, hero, build, screen, owned):
    """Закреплённые колонки, в которых для сборки ничего нет. Начатые не трогаем: игрок их собирает."""
    useful = candidates(knowledge, hero, build, screen, owned, screen.offers)
    good = {TRINKET_PIN if offer.is_trinket else offer.goal for _, offer, _ in useful}
    names = {offer.name for offer in screen.offers}
    return sorted(pin for pin in screen.pinned if pin not in good and not screen.last_shop
                  and knowledge.parts.get(pin) and names.issuperset(knowledge.parts[pin])  # колонка прочитана целиком
                  and not set(knowledge.parts.get(pin, [])) & set(owned))


def pin_name(pin, offer=None):
    if pin == TRINKET_PIN and offer:
        return f"примочку {offer.name}"
    return f"{pin} ради {offer.name}" if offer and offer.foreign else pin


def advise_slot(knowledge, hero, build, screen):
    """Куда вставить примочку: (совет, предмет из сетки или None)."""
    if not screen.inserting:
        return "Не разобрал примочку. Вставляй в предмет, который не продашь", None
    ability, _, _ = screen.inserting
    free = [slot for slot in screen.slots if slot.empty]
    if not free:
        return f"Пустых ячеек нет. Оставь примочку {ability} до новой детали", None

    def stay(slot):
        return staying(knowledge, hero, build, slot.name, slot.filled)

    future = next_item(knowledge, build, [slot.name for slot in screen.slots])
    if (all(slot.name for slot in free) and max(stay(slot)[0] for slot in free) <= 1 and future and not screen.last_shop
            and (ability in AMPLIFIERS or knowledge.trinket_value(build, screen.inserting) >= LOOSE_VALUE)):
        return f"Пока не вставляй примочку {ability}: эти предметы сборке не нужны, подожди деталь для {future}", None
    if len(free) == 1:
        return f"Вставь примочку {ability} в {free[0].name or 'отмеченный предмет'}: в других предметах пустых ячеек нет", free[0]
    amplifier = ability in AMPLIFIERS
    useful = amplifier or knowledge.trinket_value(build, screen.inserting) >= MIN_VALUE
    if amplifier:
        best = max(free, key=lambda slot: (slot.filled, stay(slot)[0]))
        reason = "она усиливает соседние примочки, а здесь их больше всего"
    elif useful:
        best = max(free, key=lambda slot: (stay(slot)[0], slot.filled))
        reason = stay(best)[1]
    else:
        best = min(free, key=lambda slot: (stay(slot)[0], slot.filled))
        reason = "для сборки она слабая, хорошие ячейки прибереги"
    return f"Вставь примочку {ability} в {best.name or 'отмеченный предмет'}: {reason}", best


class Step:
    """Одно действие: что сделать, почему и где это на экране."""

    def __init__(self, head, note="", box=None, label="", offer=None):
        self.head, self.note, self.box, self.label, self.offer = head, note, box, label, offer


class Goal:
    """На что копить: сколько останется после покупок и сколько нужно."""

    def __init__(self, name, have, price, when, note=""):
        self.name, self.have, self.price, self.when, self.note = name, have, price, when, note


class Advice:
    def __init__(self, text, steps, rated=(), goal=None):
        self.text = text    # весь совет одной строкой
        self.steps = steps  # [Step] по порядку
        self.rated = rated  # оценки из judge
        self.goal = goal
        self.build = None   # название сборки для подписи на билете


def advise(knowledge, hero, build, gold, screen, owned, reroll_price, income=None):
    if screen.slots:
        text, slot = advise_slot(knowledge, hero, build, screen)
        head, _, note = text.partition(": ")
        return Advice(text, [Step(head, note, slot.box if slot else None, "сюда")])
    rated = judge(knowledge, hero, build, screen, owned)

    def single(text, note="", best=None):
        return Advice(text, [Step(text, note, best and best.box, note, best)], rated)

    if not screen.offers:
        return single("Открой лавку или подойди к Помятышу")
    useful = sorted(((value, i) for i, (value, _) in enumerate(rated) if value >= MIN_VALUE),
                    key=lambda pair: (-pair[0], screen.offers[pair[1]].price or 0))
    best = screen.offers[useful[0][1]] if useful else None
    if screen.free:
        if best:
            return single(f"Возьми {best.name}", rated[useful[0][1]][1], best)
        return single("Сильных вариантов для сборки нет, бери любой")
    if gold is None:
        if best:
            return single(f"Лучшее в лавке: {title(best)}. Золото не прочитано", "лучшее", best)
        return single("Полезного нет, подумай о замене товаров")

    income = income or ACT_INCOME.get(screen.act, ACT_INCOME[1])
    plan = make_plan(knowledge, hero, build, gold, screen, owned, reroll_price, income)
    lines, steps, saving = [], [], None
    if plan.steps:
        names = [f"{title(offer)} за {offer.price}{' со скидкой' if offer.discount else ''}" for offer, _ in plan.steps]
        lines.append(f"Купи {names[0]}" + (f", потом {', '.join(names[1:])}" if names[1:] else ""))
        steps = [Step(f"Купи {title(offer)}", f"{offer.price}{' со скидкой' if offer.discount else ''}, {note}",
                      offer.box, note, offer) for offer, note in plan.steps]
    for step in steps:
        offer = step.offer
        if offer.is_trinket and offer.place:
            state, item = offer.place
            what = (f"Примочку {offer.name} вставь в {item}" if state == "now"
                    else f"Примочку {offer.name} придержи: вставишь в деталь для {item}")
            lines.append(what)
            step.note += "; " + (f"вставь в {item}" if state == "now" else f"придержи до детали для {item}")
    free = free_places(knowledge, hero, build, screen)
    if screen.waiting and free:
        lines.insert(0, f"Купленную примочку вставь в {free[0]}")
        steps.insert(0, Step(f"Вставь купленную примочку в {free[0]}", "она лежит справа от инвентаря"))
    if not any(offer.is_trinket for offer, _ in plan.steps):
        for offer in screen.offers:
            if (offer.is_trinket and offer.price and offer.price <= gold and offer.place and offer.place[0] == "none"
                    and knowledge.trinket_value(build, offer.trinket) >= LOOSE_VALUE):
                why = "одна уже ждёт свободной ячейки" if screen.waiting and not free else "ячейку займёт та, что уже куплена" if free else "вставить её некуда"
                lines.append(f"Примочку {offer.name} не бери: {why}")
                steps.append(Step(f"Не бери примочку {offer.name}", why))
    wanted = [offer for offer, _ in plan.steps] + [offer for _, offer in plan.pins] + [c[1] for c in plan.dear[:1]]
    busy = {part for goal in [offer.goal or (offer.name if offer.kind == "craft" else "") for offer in wanted]
            for part in knowledge.all_parts(goal)}  # пригодится для того, что советуем
    spare = [(back, item) for back, item in knowledge.spare(hero, build, owned) if item not in busy]
    slots = [item for item in owned if item not in knowledge.souvenir_prices]
    bought = [offer.price for offer, _ in plan.steps if offer.kind == "offer" and not offer.is_trinket]
    if len(slots) >= INVENTORY_SIZE and bought and not all(knowledge.completes(offer.name, owned) for offer, _ in plan.steps
                                                          if offer.kind == "offer" and not offer.is_trinket):
        cheap = next((item for back, item in spare if back < max(bought)), None)  # дорогое ради детали не продаём
        room = f"продай {cheap}" if cheap else "положи деталь в рюкзак"
        lines.append("Инвентарь полон, " + room)
        steps.insert(0 if cheap else len(steps), Step(room[0].upper() + room[1:], "инвентарь полон"))
    else:
        after = owned + [offer.name for offer, _ in plan.steps]
        useless = [item for _, item in spare if item in knowledge.loose(build, owned)]
        if useless and len(slots) >= CROWDED and not any(knowledge.completes(item, after) for item in useless[:1]):
            lines.append(f"Продай {useless[0]}: сборке больше не нужен")
            steps.append(Step(f"Продай {useless[0]}", "сборке больше не нужен, место пригодится"))
    new = [(pin, offer) for pin, offer in plan.pins if pin not in screen.pinned]
    if new:
        lines.append("Закрепи " + " и ".join(pin_name(pin, offer) for pin, offer in new))
        steps += [Step(f"Закрепи {pin_name(pin, offer)}", "останется в следующей лавке", offer.box, "закрепи", offer)
                  for pin, offer in new]
    extra = useless_pins(knowledge, hero, build, screen, owned + [offer.name for offer, _ in plan.steps])
    if extra:
        lines.append("Открепи " + " и ".join(extra) + ": для сборки там ничего нет")
        steps.append(Step("Открепи " + " и ".join(extra), "для сборки там ничего нет"))
    left = plan.left
    if plan.change:
        lines.append(f"{'Потом замени' if lines else 'Полезного нет, замени'} товары за {reroll_price}")
        steps.append(Step(f"Замени товары за {reroll_price}", "" if steps else "полезного для сборки нет"))
        left -= reroll_price
    if plan.dear and not screen.last_shop:
        target = plan.dear[0][1]
        started = target.kind == "column" and any(offer.goal == target.name for offer, _ in plan.steps)
        name = f"остаток {target.name}" if started else title(target)
        if target.trinket and not target.is_trinket:
            name += f" с примочкой {target.trinket[0]}"
        short = target.price - left
        rounds = -(-short // income)
        if rounds <= SAVE_ROUNDS:
            when = "хватит после следующего раунда" if rounds == 1 else f"хватит примерно через {rounds} раунда"
            lines.append(f"Копи на {name}: не хватает {short}, {when}")
            saving = Goal(name, left, target.price, when)
            enough = next((item for back, item in spare
                           if short <= back <= 2 * short and item not in knowledge.parts), None)
            if enough and rounds > 1:  # ради одного раунда вещь не продаём, собранный предмет тоже
                saving.note = f"Хватит сразу, если продать {enough}, но примочки в нём пропадут"
                lines.append(saving.note)
    if not lines:
        lines.append("Полезного нет, копи золото")
    if not steps:
        steps.append(Step("Пока ничего не покупай" if saving else lines[0]))
    return Advice(". ".join(lines), steps, rated, saving)


def find_purchase(spent, shop, now):
    """Что из прежней лавки куплено на такую сумму. Если вариантов несколько, только то, что есть во всех."""
    if not spent:
        return []
    left = [name for name, _ in now.goals]
    priced = {(o.name, o.goal, o.is_trinket) for o in now.offers if o.price and not o.owned}
    goods = [o for o in shop.offers if o.price and not o.owned and (o.name, o.goal, o.is_trinket) not in priced]
    for name, total in shop.totals.items():
        if total and name not in left:
            whole = Offer(name, None, total, name)
            whole.kind = "column"
            goods.append(whole)
    if shop.life_price and shop.lives is not None and now.lives != shop.lives:
        life = Offer("Жизнь", None, shop.life_price)
        life.kind = "life"
        goods.append(life)
    rerolls = (0, shop.reroll) if shop.reroll and left != [name for name, _ in shop.goals] else (0,)
    for count, extra in itertools.product(range(1, MAX_STEPS + 1), rerolls):
        found = []
        for goods_set in itertools.combinations(goods, count):
            columns = {o.name for o in goods_set if o.kind == "column"}
            if (sum(o.price for o in goods_set) + extra == spent
                    and not any(o.kind != "column" and o.goal in columns for o in goods_set)):
                found.append(goods_set)
        found = [f for f in found if any(o.kind == "column" for o in f)] or found
        if found:
            names = set.intersection(*({(o.kind, o.name, o.is_trinket) for o in f} for f in found))
            sure = [o for o in found[0] if (o.kind, o.name, o.is_trinket) in names]
            if sure:
                return sure
            # Одна деталь закончила сразу две колонки: какой предмет собрался, неясно, но сама деталь известна.
            details = [{o.name for o in shop.offers for c in f if o.goal and o.price and not o.owned
                        and (o is c or c.kind == "column" and o.goal == c.name)} for f in found]
            return [next(o for o in shop.offers if o.name == name and o.goal and o.price)
                    for name in sorted(set.intersection(*details))]
    return []


class GoldCounter:
    """Считает доход и траты. Новое число принимается после двух одинаковых чтений."""

    def __init__(self):
        self.gold = None
        self.earned = 0
        self.spent = 0
        self._candidate = None

    def update(self, value):
        if value is None or value == self.gold:
            self._candidate = None
        elif value != self._candidate:
            self._candidate = value
        else:
            if self.gold is not None:
                change = value - self.gold
                self.earned += max(change, 0)
                self.spent += max(-change, 0)
            self.gold = value
            self._candidate = None
        return self.gold


class Reader:
    """Распознавание, встроенное в Windows: русский модуль читает и русский, и английский текст."""

    def __init__(self):
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        self.engine = OcrEngine.try_create_from_language(Language("ru"))
        if self.engine is None:
            raise RuntimeError("В Windows нет распознавания русского текста: добавь русский язык в параметрах")

    def boxes(self, image, scale=1):
        """Список (текст, x1, y1, x2, y2). Строка с большим пробелом внутри делится на части."""
        import asyncio
        import cv2
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter
        if scale != 1:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        height, width = image.shape[:2]
        writer = DataWriter()
        writer.write_bytes(cv2.cvtColor(image, cv2.COLOR_BGR2BGRA).tobytes())
        bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, width, height)

        async def recognize():
            return await self.engine.recognize_async(bitmap)
        output = []
        for line in asyncio.run(recognize()).lines:
            parts = []
            for word in line.words:
                r = word.bounding_rect
                x1, y1, x2, y2 = (v / scale for v in (r.x, r.y, r.x + r.width, r.y + r.height))
                if parts and x1 - parts[-1][3] < 1.2 * (y2 - y1):
                    text, left, top, right, bottom = parts[-1]
                    parts[-1] = (f"{text} {word.text}", left, min(top, y1), x2, max(bottom, y2))
                else:
                    parts.append((word.text, x1, y1, x2, y2))
            output.extend(parts)
        return output


class GameWindow:
    """Находит окно Dota 2 и снимает его. Читаем, только когда игра впереди."""

    def __init__(self, screen):
        import ctypes
        self.screen, self.user32 = screen, ctypes.windll.user32
        self.user32.FindWindowW.restype = self.user32.GetForegroundWindow.restype = ctypes.c_void_p

    def grab(self):
        """(снимок, (left, top)) или (None, None)."""
        import ctypes
        from ctypes import wintypes
        import numpy
        handle = self.user32.FindWindowW(None, "Dota 2")
        if not handle or self.user32.GetForegroundWindow() != handle:
            return None, None
        rect, corner = wintypes.RECT(), wintypes.POINT(0, 0)
        self.user32.GetClientRect(ctypes.c_void_p(handle), ctypes.byref(rect))
        self.user32.ClientToScreen(ctypes.c_void_p(handle), ctypes.byref(corner))
        if rect.right < 640 or rect.bottom < 360:
            return None, None
        shot = self.screen.grab({"left": corner.x, "top": corner.y, "width": rect.right, "height": rect.bottom})
        return numpy.array(shot)[:, :, :3], (corner.x, corner.y)


def load_config():
    config = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        config.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    return config


def to_standard(image):
    """Снимок высотой 1440 точек: на нём сняты образцы цифр и предметов, а мелкий текст распознаётся хуже."""
    import cv2
    height = image.shape[0]
    if height == STANDARD_HEIGHT:
        return image
    scale = STANDARD_HEIGHT / height
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)


def read_text(reader, image, standard, knowledge):
    """Строки в координатах стандартного снимка. На маленьком экране одни строки читаются с исходного, другие с увеличенного."""
    boxes = reader.boxes(standard)
    if image.shape[0] >= standard.shape[0]:
        return boxes

    def known(text):
        return any(names.find(text) for names in (knowledge.item_names, knowledge.ability_names, knowledge.hero_names))

    scale = standard.shape[0] / image.shape[0]
    for text, *box in reader.boxes(image):
        x1, y1, x2, y2 = (side * scale for side in box)
        same = [b for b in boxes if b[1] < x2 and x1 < b[3] and b[2] < y2 and y1 < b[4]]
        if len(same) == 1 and known(text) and not known(same[0][0]):  # из двух чтений верно то, где вышло название
            boxes.remove(same[0])
            same = []
        if not same:
            boxes.append((text, x1, y1, x2, y2))
    return boxes


def scan_loop(app):
    """Работает в отдельном потоке, чтобы окно не подвисало."""
    import mss
    try:
        reader, digits, icons, souvenirs = Reader(), Digits(), Icons(), SouvenirIcons()
        with mss.MSS() as display:
            game = GameWindow(display)
            while not app.stopped.is_set():
                image, corner = game.grab()
                screen = None
                if image is not None:
                    height, width = image.shape[:2]
                    original, image = image, to_standard(image)
                    screen = read_screen(read_text(reader, original, image, app.knowledge), image, app.knowledge, digits, icons)
                    screen.area = (*corner, width, height)
                    if screen.goals and icons.learn(image, screen):
                        icons.save()
                    if souvenirs.learn(image, screen, app.knowledge.souvenir_prices):
                        souvenirs.save()
                    screen.souvenirs = souvenirs.find(image) if screen.hero else []
                app.results.put(("scan", screen))
                app.stopped.wait(SCAN_INTERVAL if screen and (screen.offers or screen.slots) else IDLE_INTERVAL)
    except Exception as error:  # поток не должен умереть молча: ошибку видно в окне
        app.results.put(("error", f"{type(error).__name__}: {error}"))
        raise


class Look:
    """Цвета и шрифт: дерево, латунь и красный занавес лавки балагана, чтобы помощник смотрелся частью игры."""
    WOOD, BOARD, SEAM = "#1d1524", "#2b2035", "#4d3d5c"
    TEXT, DIM, BRASS, GOOD = "#f3e8d2", "#b3a3c0", "#e5b85c", "#93d47e"
    PAPER, INK, FADED, CURTAIN = "#ecdcb4", "#2a1a22", "#6a4d48", "#8e2231"
    font = "Segoe UI"  # есть в любой Windows, кириллица читается и в мелком размере


def draw_ticket(canvas, x, y, width, advice, unit, hole):
    """Билет: сверху шаги по порядку, под отрывной линией цель, на которую копим. Возвращает нижний край."""
    pad, stamp = 20 * unit, 16 * unit
    numbered = len(advice.steps) > 1
    left = x + pad + (2 * stamp + 12 * unit if numbered else 0)

    def write(x1, y1, text, pixels, color, bold=False, anchor="nw", wrap=0):
        label = canvas.create_text(x1, y1, text=text, fill=color, anchor=anchor, width=wrap,
                                   font=(Look.font, -max(11, round(pixels)), "bold" if bold else "normal"))
        return canvas.bbox(label)[3]

    bottom = y + pad
    first = canvas.create_line(x, y, x, y, fill=Look.PAPER)  # всё, что нарисовано после, ляжет на бумагу
    for number, step in enumerate(advice.steps, 1):
        top = bottom
        if numbered:
            draw_stamp(canvas, x + pad + stamp, top + stamp, stamp, number)
        bottom = write(left, top, step.head, 24 * unit, Look.INK, True, wrap=x + width - pad - left)
        if step.note:
            bottom = write(left, bottom, step.note, 18 * unit, Look.FADED, wrap=x + width - pad - left)
        bottom = max(bottom, top + 2 * stamp) + 14 * unit
    tear = None
    if advice.goal:
        goal, inner = advice.goal, width - 2 * pad
        tear = bottom + 4 * unit
        bottom = write(x + pad, tear + 16 * unit, f"Копи на {goal.name}", 20 * unit, Look.INK, True, wrap=inner)
        bar, share = bottom + 8 * unit, min(1, max(0, goal.have / goal.price))
        canvas.create_rectangle(x + pad, bar, x + width - pad, bar + 12 * unit, fill="", outline=Look.INK)
        canvas.create_rectangle(x + pad, bar, x + pad + inner * share, bar + 12 * unit, fill=Look.INK, outline="")
        bottom = write(x + pad, bar + 18 * unit, f"Останется {goal.have} из {goal.price}", 18 * unit, Look.INK, wrap=inner)
        bottom = write(x + pad, bottom, goal.when, 18 * unit, Look.FADED, wrap=inner)
        if goal.note:
            bottom = write(x + pad, bottom + 6 * unit, goal.note, 18 * unit, Look.FADED, wrap=inner)
        bottom += 14 * unit
    if advice.build and hole == Overlay.CLEAR:  # в окне сборка и так написана сверху
        bottom = write(x + pad, bottom, f"Сборка: {advice.build}", 18 * unit, Look.CURTAIN, True, wrap=width - 2 * pad) + 8 * unit
    bottom += 4 * unit
    canvas.tag_lower(canvas.create_rectangle(x, y, x + width, bottom, fill=Look.PAPER, outline=""), first)
    if tear:
        size = 10 * unit
        canvas.create_line(x + 2 * size, tear, x + width - 2 * size, tear, fill=Look.FADED, dash=(6, 5))
        for side in (x, x + width):
            canvas.create_oval(side - size, tear - size, side + size, tear + size, fill=hole, outline=hole)
    return bottom


def draw_stamp(canvas, x, y, radius, number):
    canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill=Look.CURTAIN, outline="")
    canvas.create_text(x, y, text=number, fill=Look.PAPER, font=(Look.font, -max(11, round(radius * 1.35)), "bold"))


class Overlay:
    """Прозрачный слой над игрой (только Windows). Клики проходят сквозь него, в снимки экрана он не попадает."""
    CLEAR = "#010203"

    def __init__(self, tk, root):
        self.window = tk.Toplevel(root, bg=self.CLEAR)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True, "-transparentcolor", self.CLEAR)
        self.canvas = tk.Canvas(self.window, bg=self.CLEAR, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.window.update()  # окно системы появляется только после показа
        self.hidden_from_capture = self.make_ghost()

    def make_ghost(self):
        """Окно не ловит мышь и не забирает фокус. Возвращает, удалось ли скрыть его от снимков."""
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.handle = user32.GetAncestor(self.window.winfo_id(), 2)  # GA_ROOT
        style = user32.GetWindowLongW(self.handle, -20)  # GWL_EXSTYLE
        # WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        user32.SetWindowLongW(self.handle, -20, style | 0x80000 | 0x20 | 0x8000000 | 0x80)
        return bool(user32.SetWindowDisplayAffinity(self.handle, 0x11))  # WDA_EXCLUDEFROMCAPTURE

    def hide(self):
        # Окно не прячем: при повторном показе Tk пересоздаёт его, и свойства из make_ghost слетают.
        self.canvas.delete("all")
        self.window.geometry("1x1")

    def show(self, screen, advice):
        left, top, width, height = screen.area
        unit = height / STANDARD_HEIGHT  # рамки посчитаны на снимке стандартной высоты
        self.window.geometry(f"{width}x{height}+{left}+{top}")
        self.canvas.delete("all")
        if self.hidden_from_capture:  # иначе помощник прочитал бы собственные подписи
            marked = [step.box for step in advice.steps]
            for offer, (value, note) in zip(screen.offers, advice.rated):
                if offer.box in marked:
                    continue
                if value >= MIN_VALUE:
                    self.frame(self.card(offer, screen), note, Look.GOOD, 2, unit)
                elif offer.is_trinket:  # видно, что примочка прочитана, но не подходит
                    x1, y1, _, _ = self.card(offer, screen)
                    self.plate(x1 * unit, y1 * unit, note, Look.DIM, unit, 240 * unit)
            for number, step in enumerate(advice.steps, 1):
                if step.box:
                    x1, y1, x2, y2 = step.box
                    box = x1 - 28, y1 - 9, x2 + 28, y2 + 9  # табличка с названием колонки
                    if step.offer and step.label != "закрепи":
                        box = self.card(step.offer, screen)
                    self.frame(box, step.label, Look.PAPER, 4, unit, number if len(advice.steps) > 1 else None)
        margin = (width - height * SHOP_WIDTH) / 2 - 40 * unit  # справа от лавки ничего нет
        if margin >= 260 * unit:
            size = min(400 * unit, margin)
            draw_ticket(self.canvas, width - size - 20 * unit, 130 * unit, size, advice, unit, self.CLEAR)
        else:
            draw_ticket(self.canvas, width / 2 - 310 * unit, 100 * unit, 620 * unit, advice, unit, self.CLEAR)

    @staticmethod
    def card(offer, screen):
        """Рамка карточки целиком: распознавание даёт только рамку названия."""
        x1, y1, x2, y2 = offer.box
        if screen.free:
            middle = (x1 + x2) / 2
            return middle - 200, 403, middle + 200, 984
        if offer.kind == "offer" and not offer.is_trinket:
            return x1 - 104, y1 - 14, x1 + 242, y1 + 62
        if offer.is_trinket:
            return x1 - 24, y1 - 23, x1 + 336, y1 + 80
        return x1 - 6, y1 - 6, x2 + 6, y2 + 6

    def frame(self, box, note, color, line, unit, number=None):
        x1, y1, x2, y2 = (value * unit for value in box)
        if color == Look.PAPER:  # красный кант: у самой игры рамки карточек тоже золотистые
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=Look.CURTAIN, width=line + 6)
        self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=line)
        radius = 17 * unit
        shift = radius + 6 * unit if number else 0
        self.plate(x1 + shift, y1, note, color, unit, max(x2 - x1, 240 * unit) - shift)
        if number:
            draw_stamp(self.canvas, x1, y1, radius, number)

    def plate(self, x, y, text, color, unit, limit):
        """Подпись над рамкой. Длинная обрезается, чтобы не лезть на соседнюю колонку; целиком она есть в окне."""
        label = self.canvas.create_text(x + 6 * unit, y - 2, text=text, fill=color, anchor="sw",
                                        font=(Look.font, -max(11, round(17 * unit)), "bold"))
        if self.canvas.bbox(label)[2] > x + limit:
            text = text.split(" + ")[0]
            self.canvas.itemconfig(label, text=text)
        while self.canvas.bbox(label)[2] > x + limit and len(text) > 4:
            text = text[:-2].rstrip(" +,")
            self.canvas.itemconfig(label, text=text + "…")
        x1, y1, x2, y2 = self.canvas.bbox(label)
        self.canvas.tag_lower(self.canvas.create_rectangle(x1 - 6, y1, x2 + 6, y2, fill=Look.WOOD, outline=""), label)


AUTO_BUILD = "Подобрать по тому, что выпало"
LOADING = Step("Загружаю распознавание", "Это несколько секунд")
WAITING = Step("Жду окно Dota 2", "Разверни игру в режиме «В окне без рамки». Советы появятся в лавке и у Помятыша")


class App:
    WIDTH = 420

    def __init__(self, tk, ttk):
        self.tk = tk
        self.knowledge = Knowledge()
        self.config = load_config()
        self.journal = Journal(on=self.config["journal"])
        self.counter = GoldCounter()
        self.owned = []
        self.screen = Screen()
        self.shop, self.last_view, self.places = Screen(), None, {}
        self.sockets = self.sockets_seen = (None, False)  # (пустые ячейки по предметам, ждёт ли примочка)
        self.waiting, self.waits = None, 0
        self.covered_gold = None  # золото на прошлом кадре, закрытом подсказкой
        self.income, self.shop_earned, self.fighting = None, 0, False
        self.act = 1
        self.trinkets, self.slot_gap = [], 0  # вставленные примочки; сколько кадров нет экрана вставки
        self.hero_sure, self.other_hero = False, (None, 0)
        self.status = LOADING
        self.results = queue.Queue()
        self.stopped = threading.Event()

        root = self.root = tk.Tk()
        root.title("Помощник: Балаган безумия")
        root.attributes("-topmost", True)
        root.geometry(f"{self.WIDTH}x800+20+60")
        root.minsize(self.WIDTH, 480)
        root.resizable(False, True)
        root.configure(bg=Look.WOOD)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.style_lists(ttk)

        choice = tk.Frame(root, bg=Look.WOOD)
        choice.pack(fill="x", padx=16, pady=(14, 6))
        choice.columnconfigure(1, weight=1)
        self.hero = tk.StringVar(value=self.config["hero"])
        self.build_name = tk.StringVar()
        heroes = ttk.Combobox(choice, textvariable=self.hero, values=sorted(self.knowledge.heroes), state="readonly",
                              font=(Look.font, 12))
        self.build_box = ttk.Combobox(choice, textvariable=self.build_name, state="readonly", font=(Look.font, 12))
        for row, (text, box, command) in enumerate((("Герой", heroes, self.change_hero),
                                                    ("Сборка", self.build_box, self.change_build))):
            self.text(choice, text, Look.DIM, 11).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
            box.grid(row=row, column=1, sticky="ew", pady=3)
            box.bind("<<ComboboxSelected>>", command)
        self.fill_builds(self.config["build"])

        self.why_label = self.text(choice, "", Look.DIM, 11, wrap=310)
        self.why_label.grid(row=2, column=1, sticky="w")

        money = tk.Frame(root, bg=Look.WOOD)
        money.pack(fill="x", padx=16)
        self.gold_label = self.text(money, "", Look.BRASS, 24, bold=True)
        self.gold_label.pack(side="left")
        self.flow_label = self.text(money, "", Look.DIM, 11)
        self.flow_label.configure(justify="right")
        self.flow_label.pack(side="right")

        self.ticket = tk.Canvas(root, bg=Look.WOOD, highlightthickness=0, width=self.WIDTH, height=80)
        self.ticket.pack(fill="x", pady=(4, 8))

        buttons = tk.Frame(root, bg=Look.WOOD)
        buttons.pack(side="bottom", fill="x", padx=16, pady=(6, 14))
        for text, command in (("Топ сборок", self.show_top), ("Новый забег", self.reset)):
            self.button(buttons, text, command).pack(side="left", expand=True, fill="x",
                                                    padx=(0, 8) if command == self.show_top else 0)
        self.overlay = None
        self.overlay_on = tk.BooleanVar(value=self.config["overlay"])
        if sys.platform == "win32":
            self.overlay = Overlay(tk, root)
            self.check("Подсказки поверх игры", self.overlay_on, self.toggle_overlay)
        self.journal_on = tk.BooleanVar(value=self.config["journal"])
        self.journal_box = self.check("Записывать забег в файл на этом компьютере",
                                      self.journal_on, self.toggle_journal)

        self.list = tk.Canvas(root, bg=Look.WOOD, highlightthickness=0, width=self.WIDTH, height=200)
        scroll = ttk.Scrollbar(root, command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.list.pack(fill="both", expand=True)
        self.body = tk.Frame(self.list, bg=Look.WOOD)
        self.list.create_window(16, 0, window=self.body, anchor="nw", width=self.WIDTH - 46)
        self.body.bind("<Configure>", lambda _: self.list.configure(scrollregion=(0, 0, 0, self.body.winfo_reqheight())))
        root.bind("<MouseWheel>", self.wheel)

        self.render()
        self.scanner = threading.Thread(target=scan_loop, args=(self,), daemon=True)
        self.scanner.start()
        root.after(100, self.poll)

    def check(self, text, variable, command):
        box = self.tk.Checkbutton(self.root, text=text, variable=variable, command=command,
                            bg=Look.WOOD, fg=Look.TEXT, selectcolor=Look.BOARD, activebackground=Look.WOOD,
                            activeforeground=Look.BRASS, highlightthickness=2, highlightbackground=Look.WOOD,
                            highlightcolor=Look.BRASS, font=(Look.font, 11), cursor="hand2",
                            bd=0)
        box.pack(side="bottom", anchor="w", padx=12)
        return box

    def style_lists(self, ttk):
        style = ttk.Style(self.root)
        style.theme_use("clam")  # системная тема не даёт сменить цвет списка
        style.configure("TCombobox", fieldbackground=Look.BOARD, background=Look.BOARD, foreground=Look.TEXT,
                        arrowcolor=Look.BRASS, bordercolor=Look.SEAM, lightcolor=Look.BOARD, darkcolor=Look.BOARD, padding=5)
        style.map("TCombobox", fieldbackground=[("readonly", Look.BOARD)], foreground=[("readonly", Look.TEXT)],
                  selectbackground=[("readonly", Look.BOARD)], selectforeground=[("readonly", Look.TEXT)],
                  bordercolor=[("focus", Look.BRASS), ("active", Look.BRASS)])
        style.configure("Vertical.TScrollbar", background=Look.SEAM, troughcolor=Look.WOOD, bordercolor=Look.WOOD,
                        lightcolor=Look.SEAM, darkcolor=Look.SEAM, arrowcolor=Look.TEXT)
        style.map("Vertical.TScrollbar", background=[("disabled", Look.WOOD), ("active", Look.DIM)],
                  arrowcolor=[("disabled", Look.WOOD)], lightcolor=[("disabled", Look.WOOD)],
                  darkcolor=[("disabled", Look.WOOD)])
        for option, value in (("background", Look.BOARD), ("foreground", Look.TEXT), ("font", (Look.font, 12)),
                              ("selectBackground", Look.CURTAIN), ("selectForeground", Look.PAPER)):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

    def wheel(self, event):
        if self.list.yview() != (0.0, 1.0):
            self.list.yview_scroll(-event.delta // 120, "units")

    def text(self, parent, text, color, size, bold=False, wrap=0):
        return self.tk.Label(parent, text=text, bg=parent["bg"], fg=color, justify="left", anchor="w", wraplength=wrap,
                             font=(Look.font, size, "bold" if bold else "normal"), padx=0, pady=0)

    def button(self, parent, text, command, size=11):
        button = self.tk.Button(parent, text=text, command=command, bg=Look.BOARD, fg=Look.TEXT, relief="flat", bd=0,
                                activebackground=Look.CURTAIN, activeforeground=Look.PAPER, highlightthickness=2,
                                highlightbackground=Look.SEAM, highlightcolor=Look.BRASS, cursor="hand2",
                                font=(Look.font, size), padx=10, pady=3)
        button.bind("<Return>", lambda _: button.invoke())
        button.bind("<Enter>", lambda _: button.configure(bg=Look.SEAM))
        button.bind("<Leave>", lambda _: button.configure(bg=Look.BOARD))
        return button

    def say(self, advice):
        self.ticket.delete("all")
        self.ticket.configure(height=draw_ticket(self.ticket, 16, 4, self.WIDTH - 32, advice, 0.8, Look.WOOD) + 4)

    def poll(self):
        while not self.results.empty():
            kind, value = self.results.get()
            if kind == "error":
                self.say(Advice("", [Step("Распознавание остановилось", f"Перезапусти помощника. {value}")]))
                if self.overlay:
                    self.overlay.hide()
                return
            self.accept(value)
        self.root.after(100, self.poll)

    def accept(self, screen):
        """Принимает разобранный кадр; None значит, что игра не впереди."""
        if screen and screen.covered and not screen.slots:
            if not self.screen.slots:  # подсказка закрыла часть лавки: оставляем прежние советы
                if self.overlay and screen.gold is not None and screen.gold == self.covered_gold != self.counter.gold:
                    self.overlay.hide()  # уже что-то купили, а новой лавки не видно
                self.covered_gold = screen.gold
                return
            screen.offers = []
        before = (self.status, self.counter.gold, self.screen.key, list(self.owned), self.hero.get(), self.build["name"])
        self.status = WAITING if screen is None else None
        screen = screen or Screen()
        self.watch_hero(screen)
        self.act = screen.act or self.act  # перед сайдшоу и боссом главы на экране нет
        spent, shop = self.counter.spent, self.shop
        self.counter.update(screen.gold)
        self.note_purchase(self.counter.spent - spent, shop, screen)
        self.note_trinket(screen)
        if screen.taken and screen.taken not in self.owned and screen.taken in [o.name for o in shop.offers]:
            self.owned.append(screen.taken)
        if screen.hero == self.hero.get():  # у союзника, по которому щёлкнули, свои сувениры
            self.owned += [name for name in screen.souvenirs if name not in self.owned]
        if screen.goals and self.counter.gold == screen.gold:
            if self.fighting and self.counter.earned > self.shop_earned:  # между лавками был раунд
                usual = ACT_INCOME[self.act]
                self.income = round(min(max(self.counter.earned - self.shop_earned, usual / INCOME_SPREAD), usual * INCOME_SPREAD))
            self.shop_earned, self.fighting = self.counter.earned, False
        elif screen.hero and screen.gold is not None and not (screen.goals or screen.slots or screen.free):
            self.fighting = True
        if (screen.offers or screen.slots) and not self.steady(screen):
            if before[1] != self.counter.gold:
                self.render()
            return  # лавка ещё открывается или прочиталась с ошибкой: ждём повторного чтения
        self.sync_owned(screen)
        self.note_sockets(screen)
        self.knowledge.learn_recipes(screen)
        # Лавка меняется раньше, чем подтвердится новое золото, поэтому помним её вместе со старым.
        if screen.offers and (screen.free or self.counter.gold in (None, screen.gold)):
            self.shop = screen
        self.screen = screen
        self.pick_build()
        if before != (self.status, self.counter.gold, screen.key, self.owned, self.hero.get(), self.build["name"]):
            self.render()
        if self.shop is screen:
            self.log(self.journal.shop(screen, self.state(), self.advice.text))
        self.draw_overlay()

    def watch_hero(self, screen):
        """Героя берём с экрана выбора или с портрета. Во время забега портрет бывает чужим: игрок щёлкнул по союзнику."""
        started = self.owned or self.trinkets or self.counter.earned
        if (screen.picking and started) or (screen.entrance and screen.free and screen.gold == 0
                                            and (self.trinkets or self.counter.earned)):
            self.reset()  # начался новый забег
        if screen.picking or (screen.entrance and screen.free):
            self.hero_sure = False
        if not screen.hero:
            return
        if screen.hero == self.hero.get():
            self.hero_sure, self.other_hero = True, (None, 0)
            return
        if screen.goals:
            seen = self.other_hero[1] if self.other_hero[0] == screen.hero else 0
            self.other_hero = screen.hero, seen + 1
        if not self.hero_sure or self.other_hero[1] >= HERO_READS:
            self.hero.set(screen.hero)
            self.change_hero()
            self.reset()
            self.hero_sure, self.other_hero = not screen.picking, (None, 0)

    def note_sockets(self, screen):
        """Пустым ячейкам верим после двух одинаковых чтений. Точки бывают не видны: тогда помним прежние."""
        if screen.hero != self.hero.get():  # щёлкнули по союзнику, и внизу его предметы
            screen.sockets, screen.waiting = None, False
            return
        seen, self.sockets_seen = self.sockets_seen, (screen.sockets, screen.waiting)
        if screen.sockets is not None and seen == self.sockets_seen:
            self.sockets = seen
        names = {name for place, name in screen.cells.items() if place[0] < 2}
        known = self.sockets[0] is not None and set(self.sockets[0]) == names
        screen.sockets, screen.waiting = self.sockets if known else (None, False)

    def note_trinket(self, screen):
        """Запоминает примочку, когда просят выбрать ячейку. Один и тот же экран читается много раз."""
        if not screen.slots:
            self.slot_gap += 1
            return
        if screen.inserting and (self.slot_gap >= 3 or not self.trinkets or self.trinkets[-1][0] != screen.inserting[0]):
            self.trinkets.append(screen.inserting)
        if screen.inserting:
            self.slot_gap = 0

    def pick_build(self):
        if not self.config["auto"]:
            return
        offered = [o.name for o in self.screen.offers if o.name in self.knowledge.souvenir_prices
                   and o.name not in self.owned and not o.is_trinket] if self.screen.free else []
        build = self.knowledge.best_build(self.hero.get(), self.build, self.owned, self.trinkets, offered)
        if build is not self.build:
            self.fill_builds(build["name"])
            self.config["build"] = build["name"]
            self.save_config()

    def steady(self, screen):
        """Новый вид лавки принимается после двух одинаковых чтений, но не позже третьего нового."""
        if screen.look != self.screen.look and screen.look != self.waiting and self.waits < 2:
            self.waiting, self.waits = screen.look, self.waits + 1
            return False
        self.waiting, self.waits = None, 0
        return True

    def note_purchase(self, spent, shop, now):
        """По потраченному узнаёт, что купили. За одно чтение бывает и несколько покупок подряд."""
        found = find_purchase(spent, shop, now)
        if spent > 0:
            self.log(self.journal.write("buy", spent=spent, items=[offer.name for offer in found], **self.state()))
        for offer in found:
            if offer.kind == "life" or offer.is_trinket:
                continue  # примочку запомнит экран вставки
            if offer.kind == "column":
                self.trinkets += [o.trinket for o in shop.offers if o.goal == offer.name and o.trinket and not o.owned]
                self.assemble(offer.name)
                continue
            if offer.trinket:
                self.trinkets.append(offer.trinket)
            if offer.kind == "craft":
                self.assemble(offer.name)
            elif offer.name not in self.owned:
                self.owned.append(offer.name)
                left = [name for name, _ in now.goals]
                for target, parts in self.knowledge.parts.items():
                    if target in shop.totals and target not in left and all(part in self.owned for part in parts):
                        self.assemble(target)
                        break

    def state(self):
        """Что записываем о забеге. Ников и снимков здесь нет."""
        return {"hero": self.hero.get(), "build": self.build["name"], "act": self.act, "gold": self.counter.gold,
                "owned": list(self.owned), "trinkets": list(self.trinkets)}

    def end_journal(self):
        end = {key: value for key, value in self.state().items() if key not in ("hero", "build")}  # герой мог уже смениться
        self.journal.end({**end, "lives": self.shop.lives})

    def log(self, saved):
        if not saved:  # диск полон или файл занят: снимаем галочку, чтобы это было видно
            self.journal_on.set(False)
            self.journal_box.config(text="Не получилось записать в history.jsonl")
            self.toggle_journal()

    def toggle_journal(self):
        self.config["journal"] = self.journal.on = self.journal_on.get()
        self.save_config()

    def assemble(self, target):
        parts = self.knowledge.parts.get(target, [])
        self.owned = [item for item in self.owned if item not in parts and item != target] + [target]

    def sync_owned(self, screen):
        """В лавке у купленных деталей подписано «Есть у вас», у остальных стоит цена. Остальное видно в инвентаре."""
        if screen.unknown is not None:
            view = screen.cells, screen.unknown
            if view == self.last_view:  # два одинаковых чтения подряд
                self.read_cells(screen)
            self.last_view = view
        parts = [offer for offer in screen.offers if offer.goal and not screen.free]
        have = {offer.name for offer in parts if offer.owned}
        missing = {offer.name for offer in parts if offer.price is not None} - have
        if screen.gold is not None and screen.gold != self.counter.gold:
            missing = set()  # покупка ещё не посчитана: сначала узнаем, что купили
        # Детали снова в продаже, а были все: значит, предмет собрался, а не пропал.
        ready = [target for target, needed in self.knowledge.parts.items() if missing.intersection(needed)
                 and target not in screen.totals and all(part in self.owned for part in needed)]
        if ready:
            self.assemble(max(ready, key=lambda target: len(self.knowledge.parts[target])))
        self.owned = [item for item in self.owned if item not in missing]
        self.owned += [name for name in sorted(have) if name not in self.owned]

    def read_cells(self, screen):
        """Сверяет купленное с инвентарём. Предмет на перезарядке затемнён: помним, что лежало на этом месте."""
        for place in screen.unknown:
            name = self.places.get(place)
            if place in screen.backpack:  # в рюкзаке ищем только то, что было куплено и пропало из инвентаря
                scores = {item: score for item, score in screen.backpack[place].items()
                          if item in self.owned and item not in screen.cells.values()}
                name = max(scores, key=scores.get, default=None)
                name = name if name and scores[name] >= BACKPACK_MATCH else None
            if name and name not in screen.cells.values():
                screen.cells = {**screen.cells, place: name}
        self.places = dict(screen.cells)
        seen = list(dict.fromkeys(self.places.values()))
        if not screen.unknown - set(self.places):
            self.owned = [item for item in self.owned if item in seen or item in self.knowledge.souvenir_prices]
        self.owned += [name for name in seen if name not in self.owned]

    def draw_overlay(self):
        if self.overlay is None:
            return
        if self.overlay_on.get() and (self.screen.offers or self.screen.slots):
            self.overlay.show(self.screen, self.advice)
        else:
            self.overlay.hide()

    def toggle_overlay(self):
        self.config["overlay"] = self.overlay_on.get()
        self.save_config()
        self.draw_overlay()

    def render(self):
        counter, hero, build = self.counter, self.hero.get(), self.build
        self.gold_label.config(text="Золото не видно" if counter.gold is None else f"{counter.gold} золота",
                               font=(Look.font, 14 if counter.gold is None else 24, "bold"))
        self.flow_label.config(text=f"получено {counter.earned}\nпотрачено {counter.spent}")

        why = self.knowledge.fit(hero, build, self.owned, self.trinkets)[1][:3]
        if not self.config["auto"]:
            self.why_label.config(text="Выбрана вручную")
        else:
            strongest = build is self.knowledge.builds(hero)[0]
            self.why_label.config(text="Подходит к: " + ", ".join(why) if why
                                  else "Самая сильная по статистике" if strongest else "Лучше подходит к выпавшему")

        reroll = self.screen.reroll or self.config["reroll_price"]
        self.advice = advise(self.knowledge, hero, build, counter.gold, self.screen, self.owned, reroll,
                             self.income or ACT_INCOME[self.act])
        self.advice.build = build["name"]
        self.say(Advice("", [self.status]) if self.status else self.advice)

        self.clear(self.body)
        useful = [(offer, note) for offer, (value, note) in zip(self.screen.offers, self.advice.rated) if value >= MIN_VALUE]
        if useful:
            self.heading("Подходит сборке")
        for offer, note in useful:
            row = self.tk.Frame(self.body, bg=Look.WOOD)
            row.pack(fill="x", pady=(0, 6))
            if offer.kind == "offer" and not offer.is_trinket and not offer.owned:
                self.button(row, "Куплено", lambda n=offer.name: self.add_owned(n), 10).pack(side="right", padx=(8, 0))
            name = title(offer) if offer.kind != "random" else offer.name
            self.text(row, f"{name[0].upper()}{name[1:]}", Look.GOOD, 12, bold=True, wrap=270).pack(anchor="w")
            self.text(row, f"{offer.price}, {note}" if offer.price else note, Look.DIM, 11, wrap=270).pack(anchor="w")

        self.heading("Сборка")
        for items, count in ((build["items"], 6), (build["boots"], 1)):
            for name, share in sorted(items.items(), key=lambda pair: -pair[1])[:count]:
                self.line(name, "есть" if name in self.owned else f"{share:.0f} % забегов", name in self.owned)
        self.heading("Сувениры, от лучшего")
        for name in list(self.knowledge.souvenirs(hero, build))[:4]:
            self.line(name, "есть" if name in self.owned else "", name in self.owned)
        self.heading("Примочки")
        self.text(self.body, build["trinkets"] or "нет данных", Look.TEXT, 12, wrap=self.WIDTH - 50).pack(anchor="w")

        self.heading("У тебя есть")
        if not self.owned:
            self.text(self.body, "Пока пусто. Покупки появятся сами, когда программа увидит инвентарь.", Look.DIM, 11,
                      wrap=self.WIDTH - 50).pack(anchor="w")
        extra = {name: back for back, name in self.knowledge.spare(hero, build, self.owned)}
        for name in self.owned:
            row = self.tk.Frame(self.body, bg=Look.WOOD)
            row.pack(fill="x", pady=(0, 4))
            self.button(row, "Убрать", lambda n=name: self.remove_owned(n), 10).pack(side="right")
            self.text(row, name, Look.TEXT, 12).pack(anchor="w")
            if name in extra:
                self.text(row, f"вне сборки, продажа {extra[name]}", Look.DIM, 11).pack(anchor="w")

    def heading(self, text):
        self.text(self.body, text, Look.BRASS, 13, bold=True).pack(anchor="w", pady=(10, 4))

    def line(self, name, note, done):
        row = self.tk.Frame(self.body, bg=Look.WOOD)
        row.pack(fill="x")
        self.text(row, name, Look.GOOD if done else Look.TEXT, 12).pack(side="left")
        self.text(row, note, Look.GOOD if done else Look.DIM, 11).pack(side="right")

    @staticmethod
    def clear(frame):
        for child in frame.winfo_children():
            child.destroy()

    def add_owned(self, name):
        # Компоненты, из которых собран предмет, из списка уходят.
        self.owned = [item for item in self.owned if item not in self.knowledge.parts.get(name, [])]
        self.owned.append(name)
        self.render()

    def remove_owned(self, name):
        self.owned.remove(name)
        self.render()

    def reset(self):
        self.end_journal()
        self.owned, self.trinkets, self.act = [], [], 1
        self.hero_sure, self.other_hero = False, (None, 0)
        self.shop, self.last_view, self.places = Screen(), None, {}
        self.sockets = self.sockets_seen = (None, False)  # (пустые ячейки по предметам, ждёт ли примочка)
        self.waiting, self.waits = None, 0
        self.income, self.shop_earned, self.fighting = None, 0, False
        self.counter = GoldCounter()
        self.config["auto"] = True
        self.fill_builds()
        self.render()

    def fill_builds(self, wanted=None):
        """Заполняет список сборок. Без явного выбора берётся самая сильная."""
        hero = self.hero.get()
        self.build_titles = {}
        for build in self.knowledge.builds(hero):
            delta = "мало данных" if build["delta"] is None else f"{build['delta']:+.1f} п.п."
            self.build_titles[f"{build['name']}  ({delta}, берут {build['share']} %)"] = build["name"]
        self.build = self.knowledge.build(hero, wanted)
        self.build_box.config(values=[AUTO_BUILD, *self.build_titles])
        self.build_name.set(next(t for t, name in self.build_titles.items() if name == self.build["name"]))

    def change_build(self, _event):
        self.config["auto"] = self.build_name.get() == AUTO_BUILD
        if self.config["auto"]:
            self.fill_builds()
            self.pick_build()
        else:
            self.build = self.knowledge.build(self.hero.get(), self.build_titles[self.build_name.get()])
        self.config["build"] = self.build["name"]
        self.save_config()
        self.render()

    def show_top(self):
        """Самые сильные связки героя и сборки; щелчок выбирает связку."""
        window = self.tk.Toplevel(self.root, bg=Look.WOOD, padx=16, pady=14)
        window.title("Топ сборок")
        window.attributes("-topmost", True)
        window.bind("<Escape>", lambda _: window.destroy())

        def choose(hero, build):
            self.hero.set(hero)
            self.config.update(hero=hero, build=build, auto=False)
            self.fill_builds(build)
            self.save_config()
            self.render()
            window.destroy()

        self.text(window, "Самые сильные сборки", Look.BRASS, 16, bold=True).pack(anchor="w")
        self.text(window, "Насколько чаще с ними проходят режим, примерно. Нажми, чтобы выбрать.", Look.DIM, 11,
                  wrap=380).pack(anchor="w", pady=(0, 10))
        for score, hero, build in self.knowledge.strongest(12):
            row = self.tk.Frame(window, bg=Look.WOOD)
            row.pack(fill="x", pady=2)
            self.text(row, f"{score:+.1f} п.п.", Look.BRASS, 12, bold=True).pack(side="right", padx=(12, 0))
            row.winfo_children()[0].configure(width=10, anchor="e")
            button = self.button(row, f"{hero}: {build}", lambda h=hero, b=build: choose(h, b))
            button.configure(anchor="w")
            button.pack(side="left", fill="x", expand=True)
        window.focus_set()

    def change_hero(self, _event=None):
        self.config["auto"], self.trinkets = True, []
        self.fill_builds()
        self.config.update(hero=self.hero.get(), build=self.build["name"])
        self.save_config()
        self.render()

    def save_config(self):
        CONFIG_FILE.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def close(self):
        self.stopped.set()
        self.end_journal()
        self.root.destroy()
        self.scanner.join(timeout=5)  # дать распознаванию закончить кадр


def check_image(path, hero, build_name, gold, owned):
    import cv2
    import numpy
    image = cv2.imdecode(numpy.fromfile(path, dtype=numpy.uint8), cv2.IMREAD_COLOR)
    if image is None:
        sys.exit(f"Не удалось открыть картинку: {path}")
    original, image = image, to_standard(image)
    knowledge, reader = Knowledge(), Reader()
    started = time.perf_counter()
    screen = read_screen(read_text(reader, original, image, knowledge), image, knowledge, Digits(), Icons())
    knowledge.learn_recipes(screen)
    print(f"Время: {time.perf_counter() - started:.2f} с")
    hero, gold = hero or screen.hero, screen.gold if gold is None else gold
    owned = owned or screen.inventory
    if hero not in knowledge.heroes:
        sys.exit(f"Нет такого героя: {hero}")
    build = knowledge.build(hero, build_name)
    print(f"Герой: {hero}, сборка: {build['name']}, золото: {gold}, переброс: {screen.reroll}, "
          f"бесплатный выбор: {screen.free}, получен сувенир: {screen.taken}")
    print("Цели:", [name for name, _ in screen.goals])
    advice = advise(knowledge, hero, build, gold, screen, owned,
                              screen.reroll or DEFAULT_CONFIG["reroll_price"])
    for offer, (value, note) in zip(screen.offers, advice.rated):
        print(f"  {offer.name}: {offer.price}, для {offer.goal}, примочка {offer.trinket}: {value:.0f}, {note}")
    print("Совет:", advice.text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", help="проверить распознавание на скриншоте лавки")
    parser.add_argument("--hero", help="по умолчанию читается с экрана")
    parser.add_argument("--build", help="по умолчанию самая сильная сборка героя")
    parser.add_argument("--gold", type=int)
    parser.add_argument("--owned", nargs="*", default=[])
    args = parser.parse_args()
    if args.image:
        check_image(args.image, args.hero, args.build, args.gold, args.owned)
        return
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # иначе области съедут при масштабе экрана
    import tkinter
    from tkinter import ttk
    App(tkinter, ttk).root.mainloop()


if __name__ == "__main__":
    main()
