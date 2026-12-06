from django.core.management.base import BaseCommand, CommandError

from core import demo


class Command(BaseCommand):
    help = (
        "OPTIONAL SAMPLE DATA FOR TESTING ONLY. Never run against production.\n"
        "  demo_data seed --confirm               sample vehicles (all Available) and sample clients\n"
        "  demo_data seed --confirm --with-hires  ...plus sample hires, payments and GPS history\n"
        "  demo_data remove --confirm             delete every sample record again\n"
        "Refused unless the environment sets ALLOW_DEMO_DATA=true."
    )

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["seed", "remove"])
        parser.add_argument("--confirm", action="store_true", help="Required: confirms you mean to write sample data.")
        parser.add_argument("--with-hires", action="store_true", help="Also create sample hires, payments and GPS points.")

    def handle(self, *args, action, confirm, with_hires, **options):
        try:
            demo.check_allowed(confirm)
        except demo.DemoRefused as exc:
            raise CommandError(str(exc)) from exc

        if action == "remove":
            counts = demo.remove()
            self.stdout.write(self.style.SUCCESS("Sample data removed: " + ", ".join(f"{k} {v}" for k, v in counts.items())))
            return

        result = demo.seed(with_hires=with_hires)
        self.stdout.write(self.style.WARNING("SAMPLE DATA FOR TESTING ONLY."))
        self.stdout.write(f"Sample vehicles: {result.vehicles}, sample clients: {result.clients}, sample hires: {result.hires}")
        for role, email, password in result.accounts:
            self.stdout.write(f"Sample {role} account: {email}  password: {password}")
        if not result.accounts:
            self.stdout.write("The sample accounts already existed; their passwords were not changed.")
        self.stdout.write("Remove it all with: python manage.py demo_data remove --confirm")
