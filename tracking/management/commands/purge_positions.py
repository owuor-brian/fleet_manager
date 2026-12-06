from django.core.management.base import BaseCommand

from core.tasks import purge_positions


class Command(BaseCommand):
    help = "Delete location history older than the retention period in Settings."

    def handle(self, *args, **options):
        self.stdout.write(str(purge_positions()))
