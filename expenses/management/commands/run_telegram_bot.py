# expenses/management/commands/run_telegram_bot.py
from django.core.management.base import BaseCommand
from expenses.bot import run

class Command(BaseCommand):
    help = "Run Telegram expense bot (polling)"

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("Starting Telegram bot..."))
        run()
