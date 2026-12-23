"""Мозг ботов для «Балагана безумия».

Запуск:  python brain.py
Отчёт:   python brain.py --report run.jsonl
Нужен только Python 3.9+, без сторонних библиотек.
"""
import argparse
import json
import math
import time
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

HIDDEN, PASSIVE, NO_TARGET, UNIT_TARGET, POINT, TOGGLE = 1, 2, 4, 8, 16, 512
FRIENDLY = 1

LOW_HEALTH = 0.3
DANGER_RADIUS = 500
NO_TARGET_RADIUS = 400
REGROUP_DISTANCE = 700

# skills: порядок прокачки. buy: внутренние имена предметов по порядку покупки.
# Имена предметов «Балагана» неизвестны до первого лога, поэтому buy пока пуст.
BUILDS = {
    "npc_dota_hero_legion_commander": {
        "skills": [
            "legion_commander_duel",
            "legion_commander_overwhelming_odds",
            "legion_commander_moment_of_courage",
            "legion_commander_press_the_attack",
        ],
        "buy": [],
    },
}
DEFAULT_BUILD = {"skills": [], "buy": []}


class RulePolicy:
    """Решения по правилам. Чтобы сравнить другой ИИ, замените этот класс."""

    def __init__(self):
        self.next_purchase = defaultdict(int)
        self.last_gold = {}

    def decide(self, state):
        build = BUILDS.get(state["name"], DEFAULT_BUILD)
        commands = self.level_up(state, build) + self.purchase(state, build)
        if state["alive"] and not state["busy"]:
            action = self.act(state)
            if action:
                commands.append(action)
        return commands

    def level_up(self, state, build):
        if state["points"] < 1:
            return []
        available = [a["name"] for a in state["abilities"] if a["can_level"]]
        if not available:
            return []
        wanted = [name for name in build["skills"] if name in available]
        return [f"level {(wanted or available)[0]}"]

    def purchase(self, state, build):
        player = state["player"]
        # Золото уменьшилось после заказа, значит покупка прошла.
        ordered_at = self.last_gold.pop(player, None)
        if ordered_at is not None and state["gold"] < ordered_at:
            self.next_purchase[player] += 1
        index = self.next_purchase[player]
        if index >= len(build["buy"]):
            return []
        self.last_gold[player] = state["gold"]
        return [f"buy {build['buy'][index]}"]

    def act(self, state):
        enemies = state["enemies"]
        if not enemies:
            return self.regroup(state)
        nearest = min(enemies, key=lambda e: e["distance"])
        if state["hp"] < state["max_hp"] * LOW_HEALTH and nearest["distance"] < DANGER_RADIUS:
            return self.retreat(state, enemies)
        for kind, slots in (("item", state["items"]), ("ability", state["abilities"])):
            for ability in slots:
                command = self.cast(kind, ability, state)
                if command:
                    return command
        # Добиваем самого слабого из тех, кто примерно так же близко.
        close = [e for e in enemies if e["distance"] <= nearest["distance"] + 200]
        target = min(close, key=lambda e: e["hp"])
        return f"attack {enemies.index(target) + 1}"

    def cast(self, kind, ability, state):
        flags = int(ability["behavior"])
        if not ability["ready"] or flags & (HIDDEN | PASSIVE | TOGGLE):
            return None
        prefix = f"cast {kind} {int(ability['slot'])}"
        enemies = state["enemies"]
        in_range = [e for e in enemies if e["distance"] <= ability["range"]]
        if flags & UNIT_TARGET:
            if ability["target_team"] == FRIENDLY:
                return self.cast_on_friend(prefix, ability, state)
            if in_range:
                target = max(in_range, key=lambda e: e["hp"])
                return f"{prefix} enemy {enemies.index(target) + 1}"
        elif flags & POINT and in_range:
            target = max(in_range, key=lambda e: crowd(e, enemies))
            return f"{prefix} point {target['x']:.0f} {target['y']:.0f}"
        elif flags & NO_TARGET and any(e["distance"] <= NO_TARGET_RADIUS for e in enemies):
            return f"{prefix} none"
        return None

    def cast_on_friend(self, prefix, ability, state):
        allies = [a for a in state["allies"] if a["distance"] <= ability["range"]]
        weakest = min(allies, key=health_share, default=None)
        if weakest and health_share(weakest) < health_share(state):
            return f"{prefix} ally {state['allies'].index(weakest) + 1}"
        return f"{prefix} self"

    def retreat(self, state, enemies):
        center_x = sum(e["x"] for e in enemies) / len(enemies)
        center_y = sum(e["y"] for e in enemies) / len(enemies)
        dx, dy = state["x"] - center_x, state["y"] - center_y
        length = math.hypot(dx, dy) or 1
        return f"move {state['x'] + dx / length * 500:.0f} {state['y'] + dy / length * 500:.0f}"

    def regroup(self, state):
        if not state["allies"]:
            return None
        nearest = min(state["allies"], key=lambda a: a["distance"])
        if nearest["distance"] < REGROUP_DISTANCE:
            return None
        return f"move {nearest['x']:.0f} {nearest['y']:.0f}"


def health_share(unit):
    return unit["hp"] / max(unit["max_hp"], 1)


def crowd(center, enemies):
    return sum(math.hypot(center["x"] - e["x"], center["y"] - e["y"]) <= 350 for e in enemies)


def make_handler(policy, log_file):
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            started = time.perf_counter()
            with lock:
                commands = policy.decide(state)
                record = {
                    "ms": round((time.perf_counter() - started) * 1000, 3),
                    "state": state,
                    "commands": commands,
                }
                log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                log_file.flush()
            body = "\n".join(commands).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass  # каждое решение уже пишется в JSONL

    return Handler


def report(path):
    runs = defaultdict(list)
    with open(path, encoding="utf-8") as file:
        for line in file:
            record = json.loads(line)
            runs[(int(record["state"]["player"]), record["state"]["name"])].append(record)
    for (player, name), records in sorted(runs.items()):
        states = [r["state"] for r in records]
        deaths = sum(a["alive"] and not b["alive"] for a, b in zip(states, states[1:]))
        actions = Counter(c.split()[0] for r in records for c in r["commands"])
        latency = sum(r["ms"] for r in records) / len(records)
        print(f"Игрок {player}, {name}")
        print(f"  время: {states[-1]['time'] - states[0]['time']:.0f} с, решений: {len(records)}")
        print(f"  смертей: {deaths}, максимум золота: {max(s['gold'] for s in states):.0f}")
        print(f"  среднее время решения: {latency:.2f} мс, команды: {dict(actions)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--log", default=time.strftime("run_%Y%m%d_%H%M%S.jsonl"))
    parser.add_argument("--report", metavar="LOG", help="показать статистику по логу и выйти")
    args = parser.parse_args()
    if args.report:
        report(args.report)
        return
    with open(args.log, "a", encoding="utf-8") as log_file:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(RulePolicy(), log_file))
        print(f"Жду ботов на порту {args.port}, лог: {args.log}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Остановлено")


if __name__ == "__main__":
    main()
