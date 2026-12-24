"""Запись забегов в файл, чтобы потом улучшать советы. Только текст и только на этом компьютере."""
import json
import time
from pathlib import Path

JOURNAL_FILE = Path(__file__).resolve().parent / "history.jsonl"


class Journal:
    """Каждая строка файла: одно событие (shop, buy, end) с общим номером забега run."""

    def __init__(self, path=JOURNAL_FILE, on=False):
        self.path, self.on = path, on
        self.new_run()

    def new_run(self):
        self.run, self.last = None, None

    def write(self, event, **data):
        """Возвращает False, если записать не получилось."""
        if not self.on:
            return True
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.run = self.run or now
        line = json.dumps({"run": self.run, "time": now, "event": event, **data}, ensure_ascii=False)
        try:
            with open(self.path, "a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError:
            self.on = False
        return self.on

    def shop(self, screen, state, advice):
        """Лавка или бесплатный выбор вместе с советом. Одинаковые подряд не повторяет."""
        if not self.on or not screen.offers:
            return True
        offers = [{"name": offer.name, "price": offer.price, "goal": offer.goal, "kind": offer.kind,
                   "owned": offer.owned, "discount": bool(offer.discount), "trinket": offer.trinket}
                  for offer in screen.offers]
        data = {**state, "free": bool(screen.free), "reroll": screen.reroll, "lives": screen.lives,
                "life_price": screen.life_price, "totals": screen.totals, "pinned": sorted(screen.pinned),
                "sockets": screen.sockets, "waiting": screen.waiting, "offers": offers, "advice": advice}
        if data == self.last:
            return True
        self.last = data
        return self.write("shop", **data)

    def end(self, state):
        """Чем закончился забег: пишется при новом забеге и при закрытии программы."""
        saved = self.write("end", **state) if self.run else True
        self.new_run()
        return saved
