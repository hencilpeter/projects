"""Create a consistent database backup (suitable for cron / Task Scheduler)."""
from django.core.management.base import BaseCommand, CommandError

from core.backup import create_backup


class Command(BaseCommand):
    help = (
        "Create a timestamped database backup in BACKUP_DIR and prune backups "
        "older than BACKUP_RETENTION_DAYS. Supports PostgreSQL and SQLite."
    )

    def handle(self, *args, **options):
        try:
            path = create_backup()
        except Exception as exc:  # noqa: BLE001 - surface the real reason to operators
            raise CommandError(f"Backup failed: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Backup created: {path}"))
