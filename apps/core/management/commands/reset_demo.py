"""Start the public demo fresh: DELETES EVERYTHING in the demo database and fills it with the sample company.

    python manage.py reset_demo                now
    python manage.py reset_demo --first-time   only if the database is still empty (used when the server starts)
    python manage.py reset_demo --nightly      keep running, and do it every night at 3 o'clock

It refuses unless DJANGO_DEMO=1 and the database is a demo or still empty."""
import time
from datetime import datetime, timedelta
from datetime import time as clock_time

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from apps.core import demo
from apps.core.clock import company_zone

HOUR = 3


def seconds_until_night(now):
    """From now (with a timezone) to the next 3 o'clock there."""
    day = now.date() if now.hour < HOUR else now.date() + timedelta(days=1)
    return datetime.combine(day, clock_time(HOUR), tzinfo=now.tzinfo).timestamp() - now.timestamp()


class Command(BaseCommand):
    help = "Public demo only: delete everything and start again with the sample company."

    def add_arguments(self, parser):
        when = parser.add_mutually_exclusive_group()
        when.add_argument("--first-time", action="store_true", help="Only when the database is still empty.")
        when.add_argument("--nightly", action="store_true", help="Keep running and reset every night at 3 o'clock.")

    def handle(self, *args, **options):
        if options["first_time"] and not demo.is_empty():
            self.stdout.write("There is data already, so nothing was changed.")
            return
        while options["nightly"]:
            wait = seconds_until_night(timezone.now().astimezone(company_zone()))
            connection.close()  # nothing to keep open all day
            time.sleep(wait)
            try:
                self.reset()
            except CommandError as problem:  # not a demo: say so and ask again tomorrow
                self.stderr.write(str(problem))
        self.reset()

    def reset(self):
        try:
            demo.start_fresh()
        except demo.NotADemo as problem:
            raise CommandError(str(problem))
        self.stdout.write("The demo starts fresh.")
