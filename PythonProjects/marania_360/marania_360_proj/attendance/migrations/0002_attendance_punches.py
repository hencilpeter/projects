from django.db import migrations, models
import django.db.models.deletion


def copy_check_times_to_punches(apps, schema_editor):
    """Move each legacy single check-in/check-out pair into a punch row."""
    Attendance = apps.get_model("attendance", "Attendance")
    AttendancePunch = apps.get_model("attendance", "AttendancePunch")
    records = Attendance.objects.exclude(check_in__isnull=True).iterator()
    for record in records:
        AttendancePunch.objects.create(
            attendance_id=record.pk,
            check_in=record.check_in,
            check_out=record.check_out,
        )


def copy_first_punch_back(apps, schema_editor):
    """Reverse migration: restore the earliest punch into the single pair."""
    Attendance = apps.get_model("attendance", "Attendance")
    AttendancePunch = apps.get_model("attendance", "AttendancePunch")
    for record in Attendance.objects.all().iterator():
        first = (
            AttendancePunch.objects.filter(attendance_id=record.pk)
            .order_by("check_in", "id")
            .first()
        )
        if first:
            record.check_in = first.check_in
            record.check_out = first.check_out
            record.save(update_fields=["check_in", "check_out"])


class Migration(migrations.Migration):

    dependencies = [
        ("attendance", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AttendancePunch",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("check_in", models.TimeField()),
                ("check_out", models.TimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "attendance",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="punches",
                        to="attendance.attendance",
                    ),
                ),
            ],
            options={
                "ordering": ["check_in", "id"],
            },
        ),
        migrations.RunPython(copy_check_times_to_punches, copy_first_punch_back),
        migrations.RemoveField(
            model_name="attendance",
            name="check_in",
        ),
        migrations.RemoveField(
            model_name="attendance",
            name="check_out",
        ),
    ]
