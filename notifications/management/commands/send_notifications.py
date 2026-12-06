from django.core.management.base import BaseCommand

from core.tasks import send_notifications


class Command(BaseCommand):
    help = "Send queued SMS and push messages (retries and fallbacks)."

    def handle(self, *args, **options):
        self.stdout.write(str(send_notifications()))
