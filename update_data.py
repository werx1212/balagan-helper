"""Обновляет сувениры, примочки и рецепты реликвий в data.json по открытым страницам battlepass.ru.

Запуск: python update_data.py
"""
import json
import re
import time
import urllib.request
from pathlib import Path

BASE = "https://battlepass.ru/dota2/temnyy-karnaval/balagan-bezumiya/geroi"
DATA_FILE = Path(__file__).resolve().parent / "data.json"
SLUGS = {"Bex & Bogg": "bex-and-bogg"}


def decode(flat):
    """Разворачивает формат SvelteKit: словари и списки хранят номера ячеек."""
    ready = {}

    def cell(index):
        if index < 0:
            return None
        if index not in ready:
            value = flat[index]
            if isinstance(value, dict):
                ready[index] = result = {}
                result.update((key, cell(ref)) for key, ref in value.items())
            elif isinstance(value, list) and value and isinstance(value[0], str):
                ready[index] = cell(value[1]) if len(value) > 1 and isinstance(value[1], int) else None
            elif isinstance(value, list):
                ready[index] = result = []
                result.extend(cell(ref) for ref in value)
            else:
                ready[index] = value
        return ready[index]
    return cell(0)


def load_hero(name):
    slug = SLUGS.get(name, name.lower().replace(" ", "-"))
    request = urllib.request.Request(f"{BASE}/{slug}/__data.json", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        nodes = json.load(response)["nodes"]
    pages = [decode(node["data"]) for node in nodes if node and node.get("data")]
    return next(page for page in pages if "metaView" in page)


def main():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    names, prices, items = set(), {}, set()
    for hero_name, hero in data["heroes"].items():
        page = load_hero(hero_name)
        for souvenir in page["own"] + page["flex"]:
            if not souvenir.get("disabled"):
                names.add(souvenir["nameEn"])
                if souvenir.get("cost"):
                    prices[souvenir["nameEn"]] = souvenir["cost"]
        for key in ("items", "shopUp", "shopBasic", "middle", "relics"):
            items.update(item if isinstance(item, str) else item["nameEn"] for item in page[key] or [])
        for relic in page["relics"] or []:
            options = (relic.get("recipe") or {}).get("options") or []
            if options:
                data["parts"][relic["nameEn"]] = options[0]
            data["prices"][relic["nameEn"]] = relic["cost"]
        hero["abilities"] = sorted({row["n"] for group in page["groups"] for row in group["rows"]})
        hero["souvenirs"] = [s["name"] for s in (page["build"] or {}).get("souv") or []]
        # «A и B» и «Whirling Axes (Melee)» на сайте, «A + B» и «Whirling Axes» у нас.
        builds = {re.sub(r" \(.*\)$", "", build["name"].replace(" и ", " + ")): build
                  for build in page["metaView"]["builds"]}
        for build in hero["builds"]:
            fresh = builds.get(build["name"])
            if fresh is None:
                print(f"{hero_name}: на сайте нет сборки {build['name']}, оставляю прежние данные")
                continue
            build["start"] = {s["name"]: s["pct"] for s in fresh["start"] or []}
            build["souvenirs"] = {s["name"]: s["pct"] for s in fresh["souvenirs"] or []}
            build["trinket_shares"] = [[t["ability"], t["label"], t["pct"]] for key in ("core", "secondary", "generic")
                                       for t in fresh[key] or []]
        time.sleep(0.2)
    data["item_names"] = sorted(items)
    data["souvenir_prices"] = {name: prices.get(name) for name in sorted(names)}
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Сувениров: {len(names)}, без цены: {sorted(names - set(prices))}")


if __name__ == "__main__":
    main()
