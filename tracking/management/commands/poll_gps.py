from django.core.management.base import BaseCommand

from core.tasks import poll_gps


class Command(BaseCommand):
    help = "Poll Protrack once for every Protrack vehicle and ingest the positions."

    def handle(self, *args, **options):
        self.stdout.write(str(poll_gps()))
