# Oneling
A Telegram bot that helps you learn a language. It remembers what you want to learn, and tests you when you have time.

> **You:** ik ben hunger
>
> **Oneling:** **honger hebben**<br>
> to be hungry
>
> Ik heb honger.<br>
> I'm hungry.
>
> In het Nederlands "heb" je honger.
>
> **You:** /practice
>
> **Oneling:** **1 of 10**<br>
> Kun je goed nadenken als je honger hebt? Waarom wel of niet?

- **Learn:** send it a word, an expression, a grammar rule or anything else, in your own words.
- **No idea?** `/suggest` gives you five new things at your level.
- **Practice:** `/practice` gives you 10 tasks, new ones each time. The less you remember something, the sooner it comes back.
  If you don't understand a task, tap the hidden text below it for a translation.
- **Delete:** with the button below it, also if you send it again later. You can undo it.

[Claude](https://platform.claude.com) writes the tasks and judges your answers.
[FSRS](https://github.com/open-spaced-repetition/py-fsrs) decides what to practise, based on the forgetting curve.

## Run it
You need Docker.
1. Create a bot with [@BotFather](https://t.me/BotFather), and get your ID from [@userinfobot](https://t.me/userinfobot).
2. Create an API key in the [Claude Console](https://platform.claude.com). You pay for what the bot uses, so set a spending limit there.
3. Write the settings to a file `.env`:
   ```
   TELEGRAM_BOT_TOKEN=...
   TELEGRAM_USERS=...
   ANTHROPIC_API_KEY=...
   LANGUAGE=Dutch
   KNOWN_LANGUAGE=English
   LEVEL=B1
   ```
4. Start it with `make run`.

| Setting | Default | |
|---|---|---|
| `TELEGRAM_USERS` | | IDs of who may use it, such as `123,456`. Everyone else is ignored |
| `LANGUAGE` | `Dutch` | what you learn |
| `KNOWN_LANGUAGE` | `English` | what you already speak |
| `LEVEL` | `B1` | how well you know it |
| `TASKS` | `10` | in one practice |
| `MODEL` | `claude-opus-5-6` | a cheaper one is `claude-haiku-5-5` |

## Files
| `backend/` | For |
|---|---|
| `bot.py` | messages and buttons in Telegram |
| `teacher.py` | what Claude is asked |
| `memory.py` | what you learn, and when to practise it |
| `settings.py` | the settings |

`make test` runs all tests. They need no accounts.

## Versions
Every push to `main` becomes the image `ghcr.io/alexkouzel/oneling-bot:latest`, and a tag such as `1.0.0` that version.
