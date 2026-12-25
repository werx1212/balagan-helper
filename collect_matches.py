"""Собирает завершённые забеги «Балагана безумия» с OpenDota для оценки предметов.

Запуск: python collect_matches.py matches.jsonl --calls 2500
Повторный запуск дописывает файл. Ники, id аккаунтов и номера матчей не сохраняются.
"""
import argparse
import hashlib
import http.client
import json
import random
import time
import urllib.error
import urllib.request

API = "https://api.opendota.com/api"
EVENT_MODE, EVENT_LOBBY = 19, 12
FINAL_DURATION = 36 * 60   # до этой минуты никто не побеждает: такие забеги не дошли до финала
MINUTE_WAIT = 65           # столько секунд ждём, если кончился минутный лимит
MINUTE_TRIES = 5           # и столько раз подряд, потом останавливаемся
PAUSE = 1.1                # без ключа OpenDota разрешает 60 запросов в минуту
RESERVE = 20               # столько запросов дневного лимита не трогаем
MATCHES_PER_DAY = 2_000_000  # примерно столько номеров матчей Dota 2 раздаёт за сутки


class LimitReached(Exception):
    pass


class Client:
    def __init__(self, calls):
        self.calls, self.next_time, self.waits = calls, 0, 0

    def get(self, path):
        if self.calls <= 0:
            raise LimitReached("закончились запросы этого запуска")
        time.sleep(max(0, self.next_time - time.monotonic()))
        self.next_time = time.monotonic() + PAUSE
        self.calls -= 1
        request = urllib.request.Request(f"{API}/{path}", headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                if int(response.headers.get("x-rate-limit-remaining-day", RESERVE + 1)) <= RESERVE:
                    self.calls = 0
                self.waits = 0
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 429:
                self.waits += 1
                if int(error.headers.get("x-rate-limit-remaining-day") or 0) <= RESERVE or self.waits > MINUTE_TRIES:
                    raise LimitReached("OpenDota ответил, что лимит исчерпан") from error
                print("Минутный лимит, жду", flush=True)
                self.next_time = time.monotonic() + MINUTE_WAIT
                return self.get(path)
            print(f"{path}: ошибка {error.code}, пропускаю", flush=True)
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
            print(f"{path}: {error}, пропускаю", flush=True)
        return None


def match_key(match_id):
    """Метка, чтобы не брать матч дважды."""
    return hashlib.sha256(str(match_id).encode()).hexdigest()[:12]


def shorten(match):
    players = [{
        "hero": player["hero_id"],
        "items": [player[f"item_{i}"] for i in range(6)] + [player[f"backpack_{i}"] for i in range(3)],
        "scepter": player["aghanims_scepter"], "shard": player["aghanims_shard"],
        "level": player["level"], "worth": player["net_worth"], "spent": player["gold_spent"], "deaths": player["deaths"],
        "abilities": player.get("ability_upgrades_arr") or [], "win": player["custom_game"]["winner"],
    } for player in match["players"]]
    return {"key": match_key(match["match_id"]), "start": match["start_time"], "duration": match["duration"], "players": players}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    parser.add_argument("--calls", type=int, default=2500, help="сколько запросов сделать, не больше")
    parser.add_argument("--days", type=float, default=6, help="за сколько последних дней брать матчи")
    args = parser.parse_args()
    try:
        with open(args.output, encoding="utf-8") as file:
            known = {json.loads(line)["key"] for line in file}
    except FileNotFoundError:
        known = set()
    client = Client(args.calls)
    with open(args.output, "a", encoding="utf-8") as file:
        try:
            newest = max(match["match_id"] for match in client.get("publicMatches") or [])
            while True:
                # Самые свежие матчи пропускаем: там пока только те, кто быстро проиграл.
                before = newest - random.randrange(MATCHES_PER_DAY // 8, int(MATCHES_PER_DAY * args.days))
                for row in client.get(f"publicMatches?less_than_match_id={before}") or []:
                    if (row["game_mode"], row["lobby_type"]) != (EVENT_MODE, EVENT_LOBBY) or row["duration"] < FINAL_DURATION:
                        continue
                    if match_key(row["match_id"]) in known:
                        continue
                    match = client.get(f"matches/{row['match_id']}")
                    if match and all(player.get("custom_game") for player in match["players"]):
                        file.write(json.dumps(shorten(match)) + "\n")
                        file.flush()
                        known.add(match_key(row["match_id"]))
        except LimitReached as reason:
            print(f"Стоп: {reason}. Всего матчей: {len(known)}")


if __name__ == "__main__":
    main()
