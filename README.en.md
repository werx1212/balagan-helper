[Русский](README.md) | English

# Midway of Madness helper for Dota 2

This program tells you what to do in the shop and which build to go for while you play Midway of Madness («Балаган безумия» in Russian). It looks at the screen like a friend sitting behind you and draws its advice on top of the game.

It currently works only with the Russian version of Dota 2, and its advice is in Russian too. Item and ability names stay in English.

![Hints in the shop: what to buy, what to pin and what to save for](docs/overlay.jpg)

The picture shows advice for Mars: buy the discounted Staff of Wizardry, pin Aghanim's Scepter and a trinket, then save up. The numbers on the ticket to the right match the numbers on the goods.

Some in-game terms on this page are our own translations, so the English version of the game may call them something else. A trinket («примочка») is an upgrade you put into an item, and a souvenir («сувенир») is a bonus you pick from a character called Помятыш.

## What it does

- In the shop, it says what to buy, pin, unpin or sell, what to save for, and whether to reroll the goods.
- When Помятыш offers you a choice, it shows which souvenir or reward to take.
- Watches the free trinket sockets in your items and tells you whether to insert a trinket now, keep it for a later item, or skip it.
- It recognizes your hero and picks a build that fits what you already have. You can also choose the hero and build yourself.
- It tracks your gold: how much you have, earned and spent.

It knows 31 heroes and 117 builds.

## What you need

- A computer with Windows 10 or 11. The program does not work on Mac or Linux.
- The Russian language added to Windows. The program reads the screen with the text recognition built into Windows, and it needs the Russian part of it.
- Dota 2 in Russian, with the display mode in the video settings set to borderless window.

You don't need to know how to program.

## How to start it

1. [Download the program](https://github.com/werx1212/dota2-midway-of-madness-helper/archive/refs/heads/main.zip).
2. Unpack it: right-click the file and choose "Extract All". The program will not start from inside the archive.
3. Open the unpacked folder and double-click `start.bat` (Windows may show it as just `start`).

You need the internet the first time: the file downloads everything it needs, which takes a few minutes. If your computer doesn't have Python (the language the program is written in), a question in Russian will ask whether to install it. Press Y for yes. After that the program opens right away.

Windows may warn you that the file came from the internet and its publisher is unknown. The program has no paid digital signature, so this is expected. To continue, click "More info" and then "Run anyway". All the code is open, and you can read it on this page.

## How to use it

Start the program, then the game. There is nothing else to set up: advice appears when you open the shop or talk to Помятыш.

The helper has its own window next to the game. It shows your gold, the current build and the items you have bought. The buttons and checkboxes in it are in Russian:

- «Топ сборок» lists the strongest builds across all heroes.
- «Новый забег» starts over for a new run.
- «Подсказки поверх игры» turns the hints on top of the game on and off. With them off, the advice stays in the window.

The checkbox «Записывать забег в файл на этом компьютере» (record the run to a file on this computer) is off at first. If you turn it on, the program adds what the shop offered, what you bought and what it advised to `history.jsonl` in its own folder. These records can be used later to improve the advice. It is plain text with no screenshots or nicknames, and the program never sends it anywhere. You can delete the file at any time.

## If something doesn't work

The program says «Жду окно Dota 2» (waiting for the Dota 2 window). The game has to be open and in front of other windows, and the display mode has to be borderless window.

The program says «В Windows нет распознавания русского текста» (Windows has no Russian text recognition). Open Settings, then "Time & language", then "Language & region", add Russian and start the program again.

The libraries didn't install («Библиотеки не установились»). Check your internet connection and open `start.bat` again.

The advice looks odd or something is missing. Write in [Issues](https://github.com/werx1212/dota2-midway-of-madness-helper/issues) and attach a screenshot of the shop. It's a good idea to cover your nickname first.

## Is this a cheat?

The program doesn't play for you. It doesn't press buttons, move the mouse, read the game's memory or change its files. It takes pictures of the game window and draws hints in a separate window of its own. The pictures are not saved or sent anywhere.

Still, the program is unofficial. Valve has not reviewed or approved it, so using it is your decision.

## How far to trust it

The statistics come from [battlepass.ru](https://battlepass.ru) (in Russian) and were collected on December 21–23, 2026. Item ratings are adjusted using 5,387 runs from [OpenDota](https://www.opendota.com) that reached the final fight: items that win more often rank higher. New patches may make them outdated. Some values, such as how much an extra life is worth, are our own guesses, so treat the advice as a hint and not as the only right move.

The program was tested in runs as Gyrocopter and Mars on a 2560x1440 screen. For 1920x1080 and 4K, only resized pictures were tried, and at 1600x900 some goods and prices are missed.

## For people who read code

You need Python 3.10 or newer.

```
pip install -r requirements.txt
python advisor.py
```

To check recognition on a saved picture, without the game:

```
python advisor.py --image tests/shop_real.jpg
```

- `advisor.py`: the window, screen reading and advice.
- `digits.py`, `slots.py`: recognition of prices and item pictures.
- `journal.py`: records runs to a file when that is turned on.
- `data.json`: heroes, builds, recipes and prices. `update_data.py` updates part of this data.
- `collect_matches.py`, `train_items.py`: collect runs from OpenDota and work out the win-based item adjustments. `opendota_ids.json` maps hero and item ids to names.
- `tests`: pictures from the game for checking.
- `experiments/lua-bridge`: a separate unfinished experiment with bots in a local lobby, using the official Dota 2 bot API. The helper doesn't use it.

The program is not affiliated with Valve. Dota 2 and the images from the game belong to Valve.
