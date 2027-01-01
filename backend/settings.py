import os

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_USERS = [int(user) for user in os.environ["TELEGRAM_USERS"].split(",")]
LANGUAGE = os.environ.get("LANGUAGE", "Dutch")
KNOWN_LANGUAGE = os.environ.get("KNOWN_LANGUAGE", "English")
LEVEL = os.environ.get("LEVEL", "between A2 and B1")
TASKS = int(os.environ.get("TASKS", "10"))
MODEL = os.environ.get("MODEL", "claude-opus-5-6")
