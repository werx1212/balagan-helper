"""Считает по забегам с OpenDota, какие предметы чаще приводят к победе, и записывает поправки в data.json.

Запуск: python train_items.py matches.jsonl           посчитать и записать
        python train_items.py matches.jsonl --check   только проверить на отложенных забегах

Забеги собирает collect_matches.py. Победа не доказывает, что помог именно предмет, поэтому
поправка лишь уточняет популярность с battlepass.ru: см. Knowledge.targets в advisor.py.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from advisor import Knowledge

FOLDER = Path(__file__).resolve().parent
DATA_FILE = FOLDER / "data.json"
MIN_COUNT = 30     # предмет, который встретился реже, не оцениваем
PENALTY = 10       # сила сглаживания: чем больше, тем ближе поправки к нулю
WIN_POINTS = 100   # во сколько очков переводим единицу влияния на логарифм шансов
FOLDS = 5


def fit(features, wins, penalty):
    """Логистическая регрессия со сглаживанием. Последний коэффициент свободный."""
    x = np.hstack([features, np.ones((len(features), 1))])
    ridge = np.full(x.shape[1], float(penalty))
    ridge[-1] = 1e-6
    weights = np.zeros(x.shape[1])
    for _ in range(25):
        chance = 1 / (1 + np.exp(-x @ weights))
        step = np.linalg.solve(x.T @ (x * (chance * (1 - chance))[:, None]) + np.diag(ridge),
                               x.T @ (wins - chance) - ridge * weights)
        weights += step
        if abs(step).max() < 1e-6:
            break
    return weights


def scale(features, rows):
    spread = features[rows].std(0)
    return (features - features[rows].mean(0)) / np.where(spread > 0, spread, 1)


class Runs:
    """Забеги в виде таблиц: строка на забег, столбцы на героев, предметы и золото команды."""

    def __init__(self, path, knowledge):
        ids = json.loads((FOLDER / "opendota_ids.json").read_text(encoding="utf-8"))
        with open(path, encoding="utf-8") as file:
            matches = [match for match in map(json.loads, file) if len(match["players"]) == 4]
        self.teams = [[(ids["heroes"].get(str(player["hero"])),
                        {ids["items"][str(item)] for item in player["items"][:6] if str(item) in ids["items"]})
                       for player in match["players"]] for match in matches]
        self.wins = np.array([match["players"][0]["win"] for match in matches], dtype=float)
        self.wealth = np.array([[sum(player["spent"] for player in match["players"]),
                                 sum(1 for player in match["players"] for item in player["items"][:6] if item)]
                                for match in matches], dtype=float)
        counts = {}
        for team in self.teams:
            for _, items in team:
                for item in items:
                    counts[item] = counts.get(item, 0) + 1
        self.items = sorted(item for item, count in counts.items() if count >= MIN_COUNT)
        self.heroes = sorted(knowledge.heroes)
        self.hero_table = np.array([[sum(hero == name for hero, _ in team) for name in self.heroes] for team in self.teams], dtype=float)
        self.item_table = np.array([[sum(name in items for _, items in team) for name in self.items] for team in self.teams], dtype=float)

    def effects(self, knowledge, rows):
        """Поправки к очкам предметов. Герои и золото учтены отдельно, чтобы не хвалить предмет за них."""
        features = np.hstack([self.item_table, self.hero_table, scale(self.wealth, rows)])[rows]
        weights = fit(features, self.wins[rows], PENALTY)[:len(self.items)] * WIN_POINTS
        parts = {part for components in knowledge.parts.values() for part in components}
        advised = {item for hero in knowledge.heroes.values() for source in (hero, *hero["builds"])
                   for item in (*source["items"], *source["boots"])}
        points = {item: value for item, value in zip(self.items, weights) if item in advised}
        counts = {item: self.item_table[rows, self.items.index(item)].sum() for item in points if item not in parts}

        def usual(boots):
            """Обычная оценка готового предмета. Обувь нужна каждому и одна, поэтому её сравниваем только с обувью."""
            same = {item: count for item, count in counts.items() if (item in knowledge.boots) == boots}
            return sum(points[item] * count for item, count in same.items()) / sum(same.values())
        averages = {boots: usual(boots) for boots in (True, False)}
        result = {item: round(value - averages[item in knowledge.boots]) for item, value in points.items()}
        # Деталь в финале значит, что предмет не успели собрать. Это не повод считать её плохой.
        return {item: value for item, value in result.items() if value and not (value < 0 and item in parts)}

    def build_scores(self, knowledge):
        """Сколько очков дают советы предметам команды и сколько там нужных предметов.

        Число предметов нужно отдельно: иначе любая прибавка кажется полезной только потому,
        что команда с собранными предметами побеждает чаще команды с деталями."""
        result = []
        for team in self.teams:
            total = finished = 0
            for hero, items in team:
                if hero in knowledge.heroes:
                    found = [[value for item, value in knowledge.targets(hero, build, ()).items() if item in items]
                             for build in knowledge.heroes[hero]["builds"]]
                    total += max(map(sum, found))
                    finished += max(map(len, found))
            result.append((total, finished))
        return np.array(result, dtype=float)

    def losses(self, knowledge, train, test):
        """Ошибка предсказания победы на забегах test по очкам советов, героям и золоту."""
        strength = np.array([[sum(knowledge.heroes[hero]["delta"] for hero, _ in team if hero in knowledge.heroes)] for team in self.teams])
        features = scale(np.hstack([self.build_scores(knowledge), strength, self.wealth]), train)
        weights = fit(features[train], self.wins[train], 1)
        chance = 1 / (1 + np.exp(-(features[test] @ weights[:-1] + weights[-1])))
        return -np.log(np.where(self.wins[test] == 1, chance, 1 - chance))


def check(runs, knowledge):
    """Сравнивает советы с поправками и без них на забегах, по которым поправки не считались."""
    order = np.random.default_rng(0).permutation(len(runs.wins))
    before, after = [], []
    for fold in range(FOLDS):
        test = order[fold::FOLDS]
        train = np.setdiff1d(order, test)
        knowledge.item_wins = {}
        before.append(runs.losses(knowledge, train, test))
        knowledge.item_wins = runs.effects(knowledge, train)
        after.append(runs.losses(knowledge, train, test))
    before, after = np.concatenate(before), np.concatenate(after)
    gain = before - after
    print(f"Ошибка без поправок {before.mean():.4f}, с поправками {after.mean():.4f}, "
          f"выигрыш {gain.mean():.4f} ± {gain.std() / len(gain) ** 0.5:.4f}")
    return gain.mean() > 2 * gain.std() / len(gain) ** 0.5


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matches")
    parser.add_argument("--check", action="store_true", help="только проверить, data.json не менять")
    args = parser.parse_args()
    knowledge = Knowledge()
    runs = Runs(args.matches, knowledge)
    print(f"Забегов: {len(runs.wins)}, побед {runs.wins.mean():.0%}, предметов: {len(runs.items)}")
    better = check(runs, knowledge)
    if args.check:
        return
    if not better:
        print("Выигрыш в пределах погрешности, data.json не меняю.")
        return
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    data["item_wins"] = dict(sorted(runs.effects(knowledge, np.arange(len(runs.wins))).items(), key=lambda pair: -pair[1]))
    data["item_wins_source"] = f"OpenDota, {len(runs.wins)} забегов, дошедших до финала"
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
