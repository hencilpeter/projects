from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
import shutil
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import User
from attendance.forms import AttendanceForm, AttendancePunchFormSet
from attendance.models import (
    Attendance,
    AttendancePunch,
    calculate_overtime,
    calculate_worked_hours,
)
from bobbins.models import BobbinTransaction
from core.backup import BACKUP_PREFIX, create_backup, list_backups, resolve_backup_file
from core.models import AuditLog
from employees.models import Department, Employee
from machines.forms import MachineOperationForm
from machines.models import Machine, MachineAssignment, MachineOperation
from mending.models import MendingActivity
from reports.services import REPORT_CATALOG, build_report, normalize_dates

PASSWORD = "StrongPass@123"


def make_department(name="Production", code="PROD"):
    return Department.objects.create(name=name, code=code)


def make_employee(employee_id, first_name, last_name, department, designation="Machine Operator", status="ACTIVE"):
    return Employee.objects.create(
        employee_id=employee_id,
        first_name=first_name,
        last_name=last_name,
        email=f"{first_name.lower()}.{last_name.lower()}@example.com",
        phone="+91 98765 43210",
        designation=designation,
        department=department,
        joining_date=timezone.localdate() - timedelta(days=200),
        status=status,
    )


def make_user(username, role, employee=None, superuser=False):
    if superuser:
        return User.objects.create_superuser(
            username=username,
            password=PASSWORD,
            email=f"{username}@example.com",
            first_name=username.title(),
            last_name="User",
            role=User.Role.ADMIN,
            employee=employee,
        )
    return User.objects.create_user(
        username=username,
        password=PASSWORD,
        email=f"{username}@example.com",
        first_name=username.title(),
        last_name="User",
        role=role,
        employee=employee,
    )


def make_attendance(employee, date=None, status="PRESENT", punches=None, remarks=""):
    """Create an attendance day with its punch rows and recalculated totals."""
    date = date or timezone.localdate()
    attendance = Attendance.objects.create(
        employee=employee, date=date, status=status, remarks=remarks
    )
    if punches is None:
        punches = [(time(9, 0), time(18, 0))] if status in {"PRESENT", "LATE", "HALF_DAY"} else []
    for check_in, check_out in punches:
        AttendancePunch.objects.create(
            attendance=attendance, check_in=check_in, check_out=check_out
        )
    attendance.recalculate_hours(commit=True)
    return attendance


def formset_payload(punches, *, status, employee, date=None, remarks=""):
    """Build POST data for the attendance header + punch formset."""
    date = date or timezone.localdate()
    data = {
        "employee": str(employee),
        "date": date.isoformat(),
        "status": status or "PRESENT",
        "remarks": remarks,
        "punches-TOTAL_FORMS": str(len(punches)),
        "punches-INITIAL_FORMS": "0",
        "punches-MIN_NUM_FORMS": "0",
        "punches-MAX_NUM_FORMS": "1000",
    }
    for index, punch in enumerate(punches):
        check_in, check_out = punch
        delete = False
        if isinstance(punch, dict):
            check_in = punch.get("check_in")
            check_out = punch.get("check_out")
            delete = punch.get("DELETE", False)
        data[f"punches-{index}-check_in"] = check_in or ""
        data[f"punches-{index}-check_out"] = check_out or ""
        if delete:
            data[f"punches-{index}-DELETE"] = "on"
    return data


class BaseDataMixin:
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.production = make_department("Production", "PROD")
        cls.mending_dept = make_department("Mending", "MEND")
        cls.ramesh = make_employee("EMP-0001", "Ramesh", "Kumar", cls.production)
        cls.suresh = make_employee("EMP-0002", "Suresh", "Patel", cls.production)
        cls.priya = make_employee("EMP-0003", "Priya", "Verma", cls.mending_dept, "Mending Operator")
        cls.machine1 = Machine.objects.create(
            machine_number="M-001",
            name="Circular Knitter 1",
            machine_type="Circular Knitting Machine",
            capacity_per_hour=Decimal("25.00"),
            status=Machine.Status.OPERATIONAL,
        )
        cls.machine2 = Machine.objects.create(
            machine_number="M-002",
            name="Flat Knitter 1",
            machine_type="Flat Knitting Machine",
            capacity_per_hour=Decimal("15.00"),
            status=Machine.Status.OPERATIONAL,
        )
        cls.assignment = MachineAssignment.objects.create(
            machine=cls.machine1,
            operator=cls.ramesh,
            shift=MachineAssignment.Shift.DAY,
            assigned_date=cls.today - timedelta(days=5),
        )
        cls.admin = make_user("admin", User.Role.ADMIN, superuser=True)
        cls.supervisor = make_user("supervisor", User.Role.SUPERVISOR)
        cls.operator = make_user("operator", User.Role.OPERATOR, cls.ramesh)
        cls.operator2 = make_user("operator2", User.Role.OPERATOR, cls.suresh)
        cls.staff = make_user("staff", User.Role.STAFF, cls.priya)


# ---------------------------------------------------------------------------
# Permissions & role scoping
# ---------------------------------------------------------------------------
class PermissionTests(BaseDataMixin, TestCase):
    def test_anonymous_users_are_redirected_to_login(self):
        for url in ["/", "/employees/", "/reports/", "/bobbins/", "/activity/"]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/accounts/login/", response["Location"])

    def test_admin_can_access_every_core_screen(self):
        self.client.force_login(self.admin)
        urls = [
            "/", "/employees/", "/employees/departments/", "/attendance/",
            "/machines/", "/machines/assignments/", "/machines/operations/",
            "/bobbins/", "/bobbins/balances/", "/mending/", "/reports/",
            "/accounts/users/", "/activity/", "/backups/",
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_supervisor_is_blocked_from_administration(self):
        self.client.force_login(self.supervisor)
        for url in ["/accounts/users/", "/activity/", "/backups/"]:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        for url in ["/employees/", "/attendance/", "/machines/", "/bobbins/", "/mending/", "/reports/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_staff_access_is_limited_to_workforce(self):
        self.client.force_login(self.staff)
        allowed = [
            "/", "/employees/", f"/employees/{self.ramesh.pk}/", "/attendance/",
            "/attendance/add/", "/reports/?report=attendance", "/reports/?report=attendance_monthly",
        ]
        denied = [
            "/employees/add/", "/employees/departments/", "/machines/", "/bobbins/",
            "/mending/", "/reports/?report=production_employee", "/reports/?report=bobbin",
            "/accounts/users/", "/activity/", "/backups/",
        ]
        for url in allowed:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for url in denied:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_staff_employee_profile_hides_production_data(self):
        BobbinTransaction.objects.create(
            transaction_type=BobbinTransaction.Type.ISSUE,
            employee=self.priya,
            quantity=5,
            bobbin_type="Cotton 40s",
        )
        self.client.force_login(self.staff)
        response = self.client.get(f"/employees/{self.priya.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Bobbin transactions")
        self.assertNotContains(response, "Machine assignments")

    def test_operator_only_sees_assigned_machines_and_their_operations(self):
        own_op = MachineOperation.objects.create(
            machine=self.machine1, operator=self.ramesh, date=self.today,
            shift="DAY", operating_hours=Decimal("8"), downtime_hours=Decimal("0"),
            production_output=Decimal("100"), output_unit="PIECES",
        )
        other_op = MachineOperation.objects.create(
            machine=self.machine2, operator=self.suresh, date=self.today,
            shift="DAY", operating_hours=Decimal("8"), downtime_hours=Decimal("0"),
            production_output=Decimal("50"), output_unit="PIECES",
        )
        self.client.force_login(self.operator)

        machine_list = self.client.get("/machines/")
        self.assertContains(machine_list, "M-001")
        self.assertNotContains(machine_list, "M-002")
        self.assertEqual(self.client.get(f"/machines/{self.machine1.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/machines/{self.machine2.pk}/").status_code, 404)

        ops = self.client.get("/machines/operations/")
        self.assertContains(ops, "Circular Knitter 1")
        self.assertNotContains(ops, "Flat Knitter 1")
        self.assertEqual(self.client.get(f"/machines/operations/{own_op.pk}/edit/").status_code, 200)
        self.assertEqual(self.client.get(f"/machines/operations/{other_op.pk}/edit/").status_code, 404)

        for url in ["/employees/", "/bobbins/", "/mending/", "/machines/assignments/",
                    "/attendance/add/", "/accounts/users/", "/activity/", "/backups/"]:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_operator_cannot_create_operation_for_unassigned_machine(self):
        self.client.force_login(self.operator)
        payload = {
            "machine": self.machine2.pk,
            "date": self.today.isoformat(),
            "shift": "DAY",
            "operating_hours": "8",
            "downtime_hours": "0",
            "production_output": "100",
            "output_unit": "PIECES",
            "downtime_reason": "",
            "remarks": "",
        }
        response = self.client.post("/machines/operations/add/", payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MachineOperation.objects.filter(machine=self.machine2).exists())
        self.assertFalse(MachineOperation.objects.filter(operator=self.suresh).exists())

    def test_operator_creates_operation_as_themselves(self):
        self.client.force_login(self.operator)
        payload = {
            "machine": self.machine1.pk,
            "date": self.today.isoformat(),
            "shift": "DAY",
            "operating_hours": "8",
            "downtime_hours": "0.5",
            "production_output": "120",
            "output_unit": "PIECES",
            "downtime_reason": "Needle replacement",
            "remarks": "",
        }
        response = self.client.post("/machines/operations/add/", payload)
        self.assertEqual(response.status_code, 302)
        operation = MachineOperation.objects.get(machine=self.machine1)
        self.assertEqual(operation.operator, self.ramesh)
        self.assertEqual(operation.recorded_by, self.operator)

    def test_operator_without_linked_employee_cannot_record_operations(self):
        unlinked = make_user("operator3", User.Role.OPERATOR, employee=None)
        self.client.force_login(unlinked)
        self.assertEqual(self.client.get("/machines/").status_code, 200)
        self.assertEqual(self.client.get("/machines/operations/").status_code, 200)
        self.assertEqual(self.client.get("/machines/operations/add/").status_code, 403)
        self.assertEqual(self.client.get(f"/machines/{self.machine1.pk}/").status_code, 404)

    def test_operator_can_only_see_own_attendance(self):
        make_attendance(self.ramesh, self.today, "PRESENT")
        make_attendance(self.suresh, self.today, "PRESENT")
        self.client.force_login(self.operator)
        response = self.client.get("/attendance/")
        self.assertContains(response, "Ramesh Kumar")
        self.assertNotContains(response, "Suresh Patel")

    def test_supervisor_can_manage_employees_but_not_delete(self):
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get("/employees/add/").status_code, 200)
        self.assertEqual(self.client.get(f"/employees/{self.priya.pk}/delete/").status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(f"/employees/{self.priya.pk}/delete/").status_code, 200)


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------
class AttendanceTests(BaseDataMixin, TestCase):
    def test_worked_hours_deduct_break_only_for_long_intervals(self):
        self.assertEqual(calculate_worked_hours(time(9, 0), time(18, 0)), Decimal("8.00"))
        self.assertEqual(calculate_worked_hours(time(9, 0), time(19, 0)), Decimal("9.00"))
        self.assertEqual(calculate_worked_hours(time(9, 0), time(13, 0)), Decimal("4.00"))
        self.assertEqual(calculate_worked_hours(time(9, 0), time(15, 0)), Decimal("6.00"))
        self.assertEqual(calculate_worked_hours(None, time(18, 0)), Decimal("0.00"))

    def test_overtime_is_only_for_present_and_late(self):
        self.assertEqual(calculate_overtime("PRESENT", Decimal("9.00")), Decimal("1.00"))
        self.assertEqual(calculate_overtime("LATE", Decimal("8.50")), Decimal("0.50"))
        self.assertEqual(calculate_overtime("HALF_DAY", Decimal("9.00")), Decimal("0.00"))
        self.assertEqual(calculate_overtime("PRESENT", Decimal("7.00")), Decimal("0.00"))

    def test_single_interval_calculates_hours_and_overtime(self):
        record = make_attendance(
            self.ramesh, self.today, "PRESENT", [(time(9, 0), time(19, 0))]
        )
        self.assertEqual(record.punch_count, 1)
        self.assertEqual(record.worked_hours, Decimal("9.00"))
        self.assertEqual(record.overtime_hours, Decimal("1.00"))

    def test_multiple_intervals_sum_and_overtime_uses_daily_total(self):
        split_day = make_attendance(
            self.ramesh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(18, 0))],
        )
        self.assertEqual(split_day.punch_count, 2)
        # 4h + 4h: each interval is below the 6h break threshold, and the gap
        # between them is already unpaid.
        self.assertEqual(split_day.worked_hours, Decimal("8.00"))
        self.assertEqual(split_day.overtime_hours, Decimal("0.00"))
        self.assertEqual(split_day.first_check_in, time(9, 0))
        self.assertEqual(split_day.last_check_out, time(18, 0))
        self.assertEqual(split_day.interval_summary, "09:00–13:00 · 14:00–18:00")

        long_split_day = make_attendance(
            self.suresh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(19, 0))],
        )
        # 4h + 5h = 9h, so one hour of overtime is calculated on the daily total.
        self.assertEqual(long_split_day.worked_hours, Decimal("9.00"))
        self.assertEqual(long_split_day.overtime_hours, Decimal("1.00"))

    def test_open_interval_contributes_zero_until_closed(self):
        record = make_attendance(
            self.ramesh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), None)],
        )
        self.assertTrue(record.has_open_punch)
        self.assertEqual(record.worked_hours, Decimal("4.00"))
        self.assertEqual(record.overtime_hours, Decimal("0.00"))
        self.assertEqual(record.interval_summary, "09:00–13:00 · 14:00–open")

        second = record.punches.order_by("check_in").last()
        second.check_out = time(18, 30)
        second.save()
        record.recalculate_hours(commit=True)
        record.refresh_from_db()
        self.assertFalse(record.has_open_punch)
        self.assertEqual(record.worked_hours, Decimal("8.50"))
        self.assertEqual(record.overtime_hours, Decimal("0.50"))

    def test_half_day_does_not_accrue_overtime_with_multiple_intervals(self):
        record = make_attendance(
            self.ramesh, self.today, "HALF_DAY",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(19, 0))],
        )
        self.assertEqual(record.worked_hours, Decimal("9.00"))
        self.assertEqual(record.overtime_hours, Decimal("0.00"))

    def test_punch_times_must_be_in_order(self):
        with self.assertRaises(ValidationError) as ctx:
            AttendancePunch(check_in=time(18, 0), check_out=time(9, 0)).full_clean()
        self.assertIn("check_out", ctx.exception.message_dict)

        with self.assertRaises(ValidationError) as ctx:
            AttendancePunch(check_in=None, check_out=time(9, 0)).full_clean()
        self.assertIn("check_in", ctx.exception.message_dict)

    def test_future_date_is_rejected(self):
        record = Attendance(
            employee=self.ramesh, date=self.today + timedelta(days=1), status="PRESENT"
        )
        with self.assertRaises(ValidationError) as ctx:
            record.full_clean()
        self.assertIn("date", ctx.exception.message_dict)

    def test_unique_employee_per_date(self):
        Attendance.objects.create(employee=self.ramesh, date=self.today, status="ABSENT")
        duplicate = Attendance(employee=self.ramesh, date=self.today, status="ABSENT")
        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_formset_rejects_overlapping_intervals(self):
        instance = Attendance(employee=self.ramesh, date=self.today, status="PRESENT")
        data = formset_payload(
            [("09:00", "14:00"), ("13:00", "18:00")],
            status="PRESENT", employee=self.ramesh.pk,
        )
        formset = AttendancePunchFormSet(data, instance=instance, prefix="punches")
        self.assertFalse(formset.is_valid())
        self.assertIn("check_in", formset.errors[1])

    def test_formset_rejects_multiple_open_or_non_final_open_intervals(self):
        instance = Attendance(employee=self.ramesh, date=self.today, status="PRESENT")
        data = formset_payload(
            [("09:00", ""), ("10:00", "")],
            status="PRESENT", employee=self.ramesh.pk,
        )
        formset = AttendancePunchFormSet(data, instance=instance, prefix="punches")
        self.assertFalse(formset.is_valid())
        self.assertIn("check_out", formset.errors[0])

        data = formset_payload(
            [("09:00", ""), ("10:00", "12:00")],
            status="PRESENT", employee=self.ramesh.pk,
        )
        formset = AttendancePunchFormSet(data, instance=instance, prefix="punches")
        self.assertFalse(formset.is_valid())
        self.assertIn("check_out", formset.errors[0])

    def test_formset_requires_at_least_one_interval_for_working_status(self):
        instance = Attendance(employee=self.ramesh, date=self.today, status="PRESENT")
        data = formset_payload([], status="PRESENT", employee=self.ramesh.pk)
        formset = AttendancePunchFormSet(data, instance=instance, prefix="punches")
        self.assertFalse(formset.is_valid())
        self.assertIn("Add at least one check-in interval", " ".join(formset.non_form_errors()))

    def test_formset_clears_punches_when_marked_on_leave(self):
        self.client.force_login(self.supervisor)
        data = formset_payload(
            [("09:00", "18:00")],
            status="ON_LEAVE", employee=self.ramesh.pk, remarks="Approved leave",
        )
        response = self.client.post("/attendance/add/", data)
        self.assertEqual(response.status_code, 302)
        record = Attendance.objects.get(employee=self.ramesh, date=self.today)
        self.assertEqual(record.punch_count, 0)
        self.assertEqual(record.worked_hours, Decimal("0.00"))

    def test_supervisor_records_split_shift_and_audit_log_is_written(self):
        self.client.force_login(self.supervisor)
        data = formset_payload(
            [("09:00", "13:00"), ("14:00", "18:30")],
            status="PRESENT", employee=self.ramesh.pk, remarks="Split shift",
        )
        response = self.client.post("/attendance/add/", data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Attendance.objects.count(), 1)
        record = Attendance.objects.get(employee=self.ramesh, date=self.today)
        self.assertEqual(record.punch_count, 2)
        self.assertEqual(record.worked_hours, Decimal("8.50"))
        self.assertEqual(record.overtime_hours, Decimal("0.50"))
        log = AuditLog.objects.filter(action=AuditLog.Action.CREATE).latest("id")
        self.assertIn("attendance", log.description.lower())
        self.assertIsNotNone(log.user)
        self.assertEqual(len(log.changes["punches"]["to"]), 2)

    def test_supervisor_edits_day_to_add_interval_and_audit_log_tracks_punches(self):
        record = make_attendance(
            self.ramesh, self.today, "PRESENT", [(time(9, 0), time(18, 0))]
        )
        existing = record.punches.get()
        self.client.force_login(self.supervisor)
        data = {
            "employee": str(self.ramesh.pk),
            "date": self.today.isoformat(),
            "status": "PRESENT",
            "remarks": "",
            "punches-TOTAL_FORMS": "2",
            "punches-INITIAL_FORMS": "1",
            "punches-MIN_NUM_FORMS": "0",
            "punches-MAX_NUM_FORMS": "1000",
            "punches-0-id": str(existing.pk),
            "punches-0-attendance": str(record.pk),
            "punches-0-check_in": "09:00",
            "punches-0-check_out": "13:00",
            "punches-1-check_in": "14:00",
            "punches-1-check_out": "18:30",
        }
        response = self.client.post(f"/attendance/{record.pk}/edit/", data)
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.punch_count, 2)
        self.assertEqual(record.worked_hours, Decimal("8.50"))
        self.assertEqual(record.overtime_hours, Decimal("0.50"))
        log = AuditLog.objects.filter(action="UPDATE", model_name="Attendance").latest("id")
        self.assertIn("punches", log.changes)
        self.assertEqual(len(log.changes["punches"]["from"]), 1)
        self.assertEqual(len(log.changes["punches"]["to"]), 2)

    def test_attendance_list_shows_all_intervals_and_summary(self):
        make_attendance(
            self.ramesh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(19, 0))],
            remarks="Split shift",
        )
        self.client.force_login(self.supervisor)
        response = self.client.get(
            f"/attendance/?filtered=1&q=Ramesh&date_from={self.today}&date_to={self.today}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary"]["records"], 1)
        self.assertEqual(response.context["summary"]["worked"], Decimal("9.00"))
        self.assertEqual(response.context["summary"]["overtime"], Decimal("1.00"))
        self.assertContains(response, "Split shift")
        self.assertContains(response, "2 intervals")
        self.assertContains(response, "09:00")
        self.assertContains(response, "14:00")

    def test_edit_page_shows_working_hours_and_overtime(self):
        record = make_attendance(
            self.ramesh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(19, 0))],
        )
        self.client.force_login(self.supervisor)
        response = self.client.get(f"/attendance/{record.pk}/edit/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-worked-total>9.00<")
        self.assertContains(response, "data-overtime-total>1.00<")
        self.assertContains(response, "data-interval-hours")

    def test_attendance_report_lists_all_intervals(self):
        make_attendance(
            self.ramesh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(18, 0))],
        )
        self.client.force_login(self.supervisor)
        response = self.client.get(
            "/reports/",
            {"report": "attendance", "date_from": self.today.isoformat(),
             "date_to": self.today.isoformat(), "filtered": "1"},
        )
        self.assertEqual(response.status_code, 200)
        rows = response.context["report"].rows
        self.assertEqual(rows[0][5], "09:00–13:00 · 14:00–18:00")
        self.assertEqual(rows[0][6], Decimal("8.00"))


# ---------------------------------------------------------------------------
# Machines
# ---------------------------------------------------------------------------
class MachineTests(BaseDataMixin, TestCase):
    def test_operation_validates_daily_hours(self):
        op = MachineOperation(
            machine=self.machine1, operator=self.ramesh, date=self.today,
            shift="DAY", operating_hours=Decimal("20"), downtime_hours=Decimal("5"),
            production_output=Decimal("10"),
        )
        with self.assertRaises(ValidationError) as ctx:
            op.full_clean()
        self.assertIn("operating_hours", ctx.exception.message_dict)

    def test_one_operation_per_machine_date_shift(self):
        MachineOperation.objects.create(
            machine=self.machine1, operator=self.ramesh, date=self.today,
            shift="DAY", operating_hours=Decimal("8"), downtime_hours=Decimal("0"),
            production_output=Decimal("10"),
        )
        duplicate = MachineOperation(
            machine=self.machine1, operator=self.ramesh, date=self.today,
            shift="DAY", operating_hours=Decimal("7"), downtime_hours=Decimal("0"),
            production_output=Decimal("5"),
        )
        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_assignment_overlap_rules(self):
        # Same machine and shift overlapping -> rejected
        with self.assertRaises(ValidationError):
            MachineAssignment(
                machine=self.machine1, operator=self.suresh,
                shift=MachineAssignment.Shift.DAY, assigned_date=self.today,
            ).full_clean()

        # Same operator on another machine same shift -> rejected
        with self.assertRaises(ValidationError):
            MachineAssignment(
                machine=self.machine2, operator=self.ramesh,
                shift=MachineAssignment.Shift.DAY, assigned_date=self.today,
            ).full_clean()

        # Same operator, other shift -> allowed
        night = MachineAssignment(
            machine=self.machine2, operator=self.ramesh,
            shift=MachineAssignment.Shift.NIGHT, assigned_date=self.today,
        )
        night.full_clean()
        night.save()

    def test_general_shift_conflicts_with_day_and_night(self):
        with self.assertRaises(ValidationError):
            MachineAssignment(
                machine=self.machine1, operator=self.suresh,
                shift=MachineAssignment.Shift.GENERAL, assigned_date=self.today,
            ).full_clean()

    def test_end_date_before_assigned_date_rejected(self):
        assignment = MachineAssignment(
            machine=self.machine2, operator=self.suresh,
            shift=MachineAssignment.Shift.DAY,
            assigned_date=self.today, end_date=self.today - timedelta(days=1),
        )
        with self.assertRaises(ValidationError) as ctx:
            assignment.full_clean()
        self.assertIn("end_date", ctx.exception.message_dict)

    def test_assignment_access_ends_after_end_date(self):
        self.assignment.end_date = self.today - timedelta(days=1)
        self.assignment.save()
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(f"/machines/{self.machine1.pk}/").status_code, 404)
        self.assertNotContains(self.client.get("/machines/"), "M-001")

    def test_supervisor_records_operation(self):
        self.client.force_login(self.supervisor)
        response = self.client.post(
            "/machines/operations/add/",
            {
                "machine": self.machine2.pk,
                "operator": self.suresh.pk,
                "date": self.today.isoformat(),
                "shift": "DAY",
                "start_time": "",
                "end_time": "",
                "operating_hours": "8.5",
                "downtime_hours": "0.5",
                "production_output": "250",
                "output_unit": "PIECES",
                "downtime_reason": "",
                "remarks": "Smooth run",
            },
        )
        self.assertEqual(response.status_code, 302)
        operation = MachineOperation.objects.get(machine=self.machine2)
        self.assertEqual(operation.recorded_by, self.supervisor)
        self.assertEqual(operation.operator, self.suresh)

    def test_operation_form_for_operator_hides_operator_field(self):
        form = MachineOperationForm(user=self.operator)
        self.assertNotIn("operator", form.fields)
        self.assertEqual(list(form.fields["machine"].queryset), [self.machine1])


# ---------------------------------------------------------------------------
# Bobbins
# ---------------------------------------------------------------------------
class BobbinTests(BaseDataMixin, TestCase):
    def _issue(self, quantity=10, employee=None):
        return BobbinTransaction.objects.create(
            transaction_type=BobbinTransaction.Type.ISSUE,
            employee=employee or self.ramesh,
            quantity=quantity,
            bobbin_type="Cotton 40s",
        )

    def _return(self, quantity, good=0, damaged=0, missing=0, unused=0, employee=None):
        txn = BobbinTransaction(
            transaction_type=BobbinTransaction.Type.RETURN,
            employee=employee or self.ramesh,
            quantity=quantity,
            good_quantity=good,
            damaged_quantity=damaged,
            missing_quantity=missing,
            unused_quantity=unused,
            bobbin_type="Cotton 40s",
        )
        txn.full_clean()
        txn.save()
        return txn

    def test_issue_and_return_update_outstanding_balance(self):
        self._issue(10)
        self.assertEqual(BobbinTransaction.outstanding_for(self.ramesh.pk), 10)
        self._return(6, good=4, damaged=1, missing=1)
        self.assertEqual(BobbinTransaction.outstanding_for(self.ramesh.pk), 4)

    def test_return_breakdown_must_equal_quantity(self):
        self._issue(10)
        with self.assertRaises(ValidationError) as ctx:
            self._return(5, good=3, damaged=1)
        self.assertIn("quantity", ctx.exception.message_dict)

    def test_cannot_return_more_than_outstanding(self):
        self._issue(5)
        with self.assertRaises(ValidationError) as ctx:
            self._return(6, good=6)
        self.assertIn("quantity", ctx.exception.message_dict)

    def test_cannot_reduce_issue_below_dependent_returns(self):
        issue = self._issue(10)
        self._return(8, good=8)
        issue.quantity = 5
        with self.assertRaises(ValidationError) as ctx:
            issue.full_clean()
        self.assertIn("quantity", ctx.exception.message_dict)

    def test_issue_with_breakdown_is_invalid(self):
        txn = BobbinTransaction(
            transaction_type=BobbinTransaction.Type.ISSUE,
            employee=self.ramesh, quantity=5, good_quantity=2, bobbin_type="Cotton 40s",
        )
        with self.assertRaises(ValidationError):
            txn.full_clean()

    def test_delete_guard_for_issue_with_returns(self):
        issue = self._issue(10)
        returned = self._return(10, good=9, missing=1)
        self.assertNotEqual(issue.removal_error, "")
        self.assertEqual(returned.removal_error, "")

        self.client.force_login(self.supervisor)
        response = self.client.post(f"/bobbins/{issue.pk}/delete/", follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(BobbinTransaction.objects.filter(pk=issue.pk).exists())

        # Removing the dependent return first allows the issue to be deleted.
        self.client.post(f"/bobbins/{returned.pk}/delete/")
        issue.refresh_from_db()
        self.assertEqual(issue.removal_error, "")
        self.client.post(f"/bobbins/{issue.pk}/delete/")
        self.assertFalse(BobbinTransaction.objects.filter(pk=issue.pk).exists())

    def test_supervisor_records_return_and_audit_log_created(self):
        self._issue(10)
        self.client.force_login(self.supervisor)
        response = self.client.post(
            "/bobbins/add/",
            {
                "transaction_type": "RETURN",
                "transaction_date": self.today.isoformat(),
                "employee": self.ramesh.pk,
                "machine": "",
                "bobbin_type": "Cotton 40s",
                "quantity": "8",
                "good_quantity": "6",
                "damaged_quantity": "1",
                "missing_quantity": "1",
                "unused_quantity": "0",
                "remarks": "End of lot",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(BobbinTransaction.outstanding_for(self.ramesh.pk), 2)
        returned = BobbinTransaction.objects.get(transaction_type="RETURN")
        self.assertEqual(returned.recorded_by, self.supervisor)
        self.assertTrue(AuditLog.objects.filter(action="CREATE", description__icontains="bobbin").exists())

    def test_invalid_return_post_shows_errors(self):
        self._issue(3)
        self.client.force_login(self.supervisor)
        response = self.client.post(
            "/bobbins/add/",
            {
                "transaction_type": "RETURN", "transaction_date": self.today.isoformat(),
                "employee": self.ramesh.pk, "machine": "", "bobbin_type": "Cotton 40s",
                "quantity": "5", "good_quantity": "5", "damaged_quantity": "0",
                "missing_quantity": "0", "unused_quantity": "0", "remarks": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BobbinTransaction.objects.filter(transaction_type="RETURN").count(), 0)
        self.assertContains(response, "Available to return: 3")


# ---------------------------------------------------------------------------
# Mending
# ---------------------------------------------------------------------------
class MendingTests(BaseDataMixin, TestCase):
    def _activity(self, status="PENDING", **overrides):
        defaults = {
            "work_date": self.today,
            "lot_number": "LOT-001",
            "description": "Repair dropped stitches",
            "assigned_to": self.priya,
            "quantity_assigned": 10,
            "quantity_completed": 0,
            "status": status,
            "created_by": self.supervisor,
        }
        defaults.update(overrides)
        return MendingActivity.objects.create(**defaults)

    def test_start_and_complete_actions(self):
        activity = self._activity()
        self.client.force_login(self.supervisor)
        response = self.client.post(f"/mending/{activity.pk}/start/")
        self.assertEqual(response.status_code, 302)
        activity.refresh_from_db()
        self.assertEqual(activity.status, MendingActivity.Status.IN_PROGRESS)
        self.assertIsNotNone(activity.started_at)
        started_at = activity.started_at

        response = self.client.post(f"/mending/{activity.pk}/complete/")
        self.assertEqual(response.status_code, 302)
        activity.refresh_from_db()
        self.assertEqual(activity.status, MendingActivity.Status.COMPLETED)
        self.assertEqual(activity.quantity_completed, 10)
        self.assertIsNotNone(activity.completed_at)
        self.assertGreaterEqual(activity.completed_at, started_at)
        self.assertGreaterEqual(
            AuditLog.objects.filter(description__icontains="mending", action="UPDATE").count(), 2
        )

    def test_complete_cancelled_is_blocked(self):
        activity = self._activity(status="CANCELLED", lot_number="LOT-C")
        self.client.force_login(self.supervisor)
        response = self.client.post(f"/mending/{activity.pk}/complete/", follow=True)
        activity.refresh_from_db()
        self.assertEqual(activity.status, MendingActivity.Status.CANCELLED)
        self.assertContains(response, "Cancelled mending work cannot be completed")

    def test_form_pending_clears_fields_and_completed_fills_defaults(self):
        from mending.forms import MendingActivityForm

        pending_form = MendingActivityForm(
            data={
                "work_date": self.today.isoformat(),
                "lot_number": "LOT-2",
                "description": "Test job",
                "assigned_to": self.priya.pk,
                "quantity_assigned": "5",
                "quantity_completed": "4",
                "status": "PENDING",
                "started_at": "2027-01-01T10:00",
                "completed_at": "2027-01-01T11:00",
                "notes": "",
            }
        )
        self.assertTrue(pending_form.is_valid(), pending_form.errors)
        obj = pending_form.save()
        self.assertEqual(obj.quantity_completed, 0)
        self.assertIsNone(obj.started_at)
        self.assertIsNone(obj.completed_at)

        completed_form = MendingActivityForm(
            data={
                "work_date": self.today.isoformat(),
                "lot_number": "LOT-3",
                "description": "Completed job",
                "assigned_to": self.priya.pk,
                "quantity_assigned": "7",
                "quantity_completed": "0",
                "status": "COMPLETED",
                "started_at": "",
                "completed_at": "",
                "notes": "Done",
            }
        )
        self.assertTrue(completed_form.is_valid(), completed_form.errors)
        done = completed_form.save()
        self.assertEqual(done.quantity_completed, 7)
        self.assertIsNotNone(done.started_at)
        self.assertIsNotNone(done.completed_at)

    def test_completed_requires_full_quantity_and_times(self):
        activity = MendingActivity(
            work_date=self.today, description="X", assigned_to=self.priya,
            quantity_assigned=10, quantity_completed=5, status="COMPLETED",
            started_at=timezone.now(), completed_at=timezone.now(),
        )
        with self.assertRaises(ValidationError) as ctx:
            activity.full_clean()
        self.assertIn("quantity_completed", ctx.exception.message_dict)

        activity.quantity_completed = 10
        activity.completed_at = activity.started_at - timedelta(hours=1)
        with self.assertRaises(ValidationError) as ctx:
            activity.full_clean()
        self.assertIn("completed_at", ctx.exception.message_dict)

    def test_mending_requires_supervisor(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get("/mending/").status_code, 403)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get("/mending/").status_code, 403)


# ---------------------------------------------------------------------------
# Reports & exports
# ---------------------------------------------------------------------------
class ReportTests(BaseDataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        today = cls.today
        make_attendance(
            cls.ramesh, today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(19, 0))],
        )
        make_attendance(cls.suresh, today, "ABSENT")
        make_attendance(cls.priya, today, "ON_LEAVE")
        MachineOperation.objects.create(
            machine=cls.machine1, operator=cls.ramesh, date=today, shift="DAY",
            operating_hours=Decimal("8.00"), downtime_hours=Decimal("1.00"),
            production_output=Decimal("200.00"), output_unit="KILOGRAMS",
        )
        MachineOperation.objects.create(
            machine=cls.machine2, operator=cls.suresh, date=today, shift="DAY",
            operating_hours=Decimal("6.00"), downtime_hours=Decimal("0.50"),
            production_output=Decimal("90.00"), output_unit="PIECES",
        )
        BobbinTransaction.objects.create(
            transaction_type="ISSUE", transaction_date=today, employee=cls.ramesh,
            quantity=20, bobbin_type="Cotton 40s",
        )
        BobbinTransaction.objects.create(
            transaction_type="RETURN", transaction_date=today, employee=cls.ramesh,
            quantity=15, good_quantity=13, damaged_quantity=1, missing_quantity=1,
            bobbin_type="Cotton 40s",
        )
        completed_at = timezone.now()
        started = completed_at - timedelta(hours=2)
        MendingActivity.objects.create(
            work_date=today, lot_number="LOT-1", description="Repair", assigned_to=cls.priya,
            quantity_assigned=5, quantity_completed=5, status="COMPLETED",
            started_at=started, completed_at=completed_at,
        )
        MendingActivity.objects.create(
            work_date=today, lot_number="LOT-2", description="Pending job", assigned_to=cls.priya,
            quantity_assigned=4, status="PENDING",
        )
        cls.date_params = {
            "date_from": today.isoformat(),
            "date_to": today.isoformat(),
            "filtered": "1",
        }

    def test_all_reports_render_for_admin(self):
        self.client.force_login(self.admin)
        for item in REPORT_CATALOG:
            response = self.client.get(
                "/reports/", {"report": item["key"], **self.date_params}
            )
            self.assertEqual(response.status_code, 200, item["key"])
            self.assertEqual(response.context["report"].key, item["key"])
            self.assertContains(response, item["title"], html=True)

    def test_attendance_report_values(self):
        self.client.force_login(self.supervisor)
        response = self.client.get("/reports/", {"report": "attendance", **self.date_params})
        summary = response.context["report"].summary_dict
        self.assertEqual(summary["Records"], 3)
        self.assertEqual(summary["Present"], 1)
        self.assertEqual(summary["Absent"], 1)
        self.assertEqual(summary["On Leave"], 1)
        self.assertEqual(summary["Total Worked Hours"], Decimal("9.00"))
        self.assertEqual(summary["Total Overtime Hours"], Decimal("1.00"))

    def test_monthly_attendance_summary(self):
        self.client.force_login(self.supervisor)
        response = self.client.get("/reports/", {"report": "attendance_monthly", **self.date_params})
        report = response.context["report"]
        self.assertEqual(len(report.rows), 3)
        ramesh_row = next(row for row in report.rows if row[0] == "EMP-0001")
        self.assertEqual(ramesh_row[3], 1)   # days recorded
        self.assertEqual(ramesh_row[9], Decimal("9.00"))  # worked
        self.assertEqual(ramesh_row[11], 100.0)  # attendance %

    def test_production_and_utilisation_reports(self):
        self.client.force_login(self.supervisor)
        response = self.client.get("/reports/", {"report": "production_employee", **self.date_params})
        report = response.context["report"]
        self.assertEqual({row[0] for row in report.rows}, {"EMP-0001", "EMP-0002"})
        self.assertEqual(report.summary_dict["Operations"], 2)

        response = self.client.get("/reports/", {"report": "machine_utilisation", **self.date_params})
        report = response.context["report"]
        self.assertEqual(len(report.rows), 2)
        self.assertEqual(report.rows[0][4], Decimal("24.00"))  # available hours for 1 day
        self.assertEqual(report.rows[0][7], 33.3)  # 8 / 24

    def test_bobbin_and_mending_reports(self):
        self.client.force_login(self.supervisor)
        response = self.client.get("/reports/", {"report": "bobbin", **self.date_params})
        summary = response.context["report"].summary_dict
        self.assertEqual(summary["Issued Quantity"], 20)
        self.assertEqual(summary["Returned / Accounted Quantity"], 15)
        self.assertEqual(summary["Damaged"], 1)
        self.assertEqual(summary["Missing"], 1)
        self.assertEqual(summary["Current Outstanding Balance"], 5)

        response = self.client.get("/reports/", {"report": "mending", **self.date_params})
        summary = response.context["report"].summary_dict
        self.assertEqual(summary["Total Jobs"], 2)
        self.assertEqual(summary["Completed"], 1)
        self.assertEqual(summary["Pending"], 1)
        self.assertEqual(summary["Completion Rate %"], 50.0)

    def test_operations_summary_granularity(self):
        self.client.force_login(self.supervisor)
        for granularity in ["daily", "weekly", "monthly"]:
            response = self.client.get(
                "/reports/",
                {"report": "operations_summary", "granularity": granularity, **self.date_params},
            )
            report = response.context["report"]
            self.assertEqual(report.key, "operations_summary")
            self.assertEqual(len(report.rows), 1)
            self.assertEqual(report.rows[0][1], 3)  # attendance records
            self.assertEqual(report.rows[0][9], 1)  # mending completed
            self.assertEqual(report.rows[0][10], 20)  # bobbins issued
            self.assertEqual(report.rows[0][11], 15)  # bobbins returned
            self.assertEqual(report.summary_dict["Machine Operations"], 2)

    def test_excel_export_all_reports(self):
        self.client.force_login(self.admin)
        for item in REPORT_CATALOG:
            response = self.client.get(
                "/reports/export/xlsx/", {"report": item["key"], **self.date_params}
            )
            self.assertEqual(response.status_code, 200, item["key"])
            self.assertEqual(
                response["Content-Type"],
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            self.assertIn("attachment;", response["Content-Disposition"])
            workbook = load_workbook(BytesIO(response.content))
            sheet = workbook.active
            self.assertIn(item["title"], sheet["A1"].value)
            self.assertGreaterEqual(sheet.max_row, 6)
        self.assertTrue(
            AuditLog.objects.filter(action=AuditLog.Action.EXPORT).count() >= len(REPORT_CATALOG)
        )

    def test_pdf_export_all_reports(self):
        self.client.force_login(self.admin)
        for item in REPORT_CATALOG:
            response = self.client.get(
                "/reports/export/pdf/", {"report": item["key"], **self.date_params}
            )
            self.assertEqual(response.status_code, 200, item["key"])
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertTrue(response.content.startswith(b"%PDF"), item["key"])
            self.assertGreater(len(response.content), 1500, item["key"])

    def test_operator_report_scoping(self):
        self.client.force_login(self.operator)
        # Employee report only contains own operations.
        response = self.client.get(
            "/reports/", {"report": "production_employee", "employee": self.suresh.pk, **self.date_params}
        )
        self.assertEqual(response.status_code, 200)
        report = response.context["report"]
        self.assertEqual(len(report.rows), 1)
        self.assertEqual(report.rows[0][0], "EMP-0001")
        self.assertEqual(report.rows[0][7], Decimal("200.00"))

        # Machine reports only contain assigned machines.
        response = self.client.get("/reports/", {"report": "machine_utilisation", **self.date_params})
        report = response.context["report"]
        self.assertEqual([row[0] for row in report.rows], ["M-001"])

        # Explicitly requesting an unassigned machine is forbidden.
        response = self.client.get(
            "/reports/",
            {"report": "production_machine", "machine": self.machine2.pk, **self.date_params},
        )
        self.assertEqual(response.status_code, 403)

        # Exports follow the same scoping rules.
        response = self.client.get(
            "/reports/export/xlsx/", {"report": "machine_utilisation", **self.date_params}
        )
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(response.content))
        values = [cell.value for row in workbook.active.iter_rows() for cell in row if cell.value]
        self.assertIn("M-001", values)
        self.assertNotIn("M-002", values)

    def test_staff_report_access(self):
        self.client.force_login(self.staff)
        response = self.client.get("/reports/", {"report": "attendance", **self.date_params})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["catalog"]), 2)
        for key in ["production_employee", "production_machine", "machine_utilisation", "bobbin", "mending", "operations_summary"]:
            self.assertEqual(self.client.get("/reports/", {"report": key}).status_code, 403, key)
        self.assertEqual(self.client.get("/reports/export/pdf/?report=production_employee").status_code, 403)
        response = self.client.get("/reports/export/pdf/", {"report": "attendance", **self.date_params})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_unknown_report_returns_403(self):
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get("/reports/", {"report": "does-not-exist"}).status_code, 403)

    def test_build_report_swaps_reversed_dates(self):
        result = build_report(
            "attendance", self.admin,
            {"date_from": self.today, "date_to": self.today - timedelta(days=2),
             "employee_id": None, "machine_id": None, "department_id": None},
        )
        self.assertEqual(result.key, "attendance")
        self.assertEqual(result.period_label, f"{self.today - timedelta(days=2):%d %b %Y} – {self.today:%d %b %Y}")

    def test_normalize_dates_defaults_to_current_month(self):
        start, end = normalize_dates(None, None)
        self.assertEqual(start, self.today.replace(day=1))
        self.assertEqual(end, self.today)


# ---------------------------------------------------------------------------
# Users, audit & backups
# ---------------------------------------------------------------------------
class UserManagementTests(BaseDataMixin, TestCase):
    def test_admin_creates_operator_account(self):
        unlinked_employee = make_employee("EMP-0004", "Anita", "Sharma", self.production)
        self.client.force_login(self.admin)
        response = self.client.post(
            "/accounts/users/add/",
            {
                "username": "newoperator",
                "first_name": "New",
                "last_name": "Operator",
                "email": "new.operator@example.com",
                "phone": "+91 90000 00001",
                "role": "OPERATOR",
                "employee": unlinked_employee.pk,
                "is_active": "on",
                "password1": "VeryStrong@123",
                "password2": "VeryStrong@123",
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="newoperator")
        self.assertEqual(user.role, User.Role.OPERATOR)
        self.assertEqual(user.employee, unlinked_employee)
        self.assertTrue(user.check_password("VeryStrong@123"))
        self.assertTrue(AuditLog.objects.filter(action="CREATE", description__icontains="newoperator").exists())

    def test_operator_account_requires_linked_employee(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/accounts/users/add/",
            {
                "username": "unlinkedop",
                "first_name": "Unlinked",
                "last_name": "Operator",
                "email": "unlinked@example.com",
                "phone": "",
                "role": "OPERATOR",
                "employee": "",
                "is_active": "on",
                "password1": "VeryStrong@123",
                "password2": "VeryStrong@123",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="unlinkedop").exists())
        self.assertContains(response, "Link an employee record")

    def test_admin_cannot_deactivate_self_or_superuser(self):
        self.client.force_login(self.admin)
        response = self.client.post(f"/accounts/users/{self.admin.pk}/toggle-active/", follow=True)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertContains(response, "cannot deactivate your own account")

        self.client.post(f"/accounts/users/{self.supervisor.pk}/toggle-active/")
        self.supervisor.refresh_from_db()
        self.assertFalse(self.supervisor.is_active)

    def test_update_user_password(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            f"/accounts/users/{self.supervisor.pk}/edit/",
            {
                "username": "supervisor",
                "first_name": "Lakshmi",
                "last_name": "Nair",
                "email": "supervisor@example.com",
                "phone": "+91 90000 00002",
                "role": "SUPERVISOR",
                "employee": "",
                "is_active": "on",
                "password1": "BrandNew@123",
                "password2": "BrandNew@123",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.supervisor.refresh_from_db()
        self.assertTrue(self.supervisor.check_password("BrandNew@123"))
        update_log = AuditLog.objects.filter(action="UPDATE", description__icontains="Updated user account").latest("id")
        self.assertIn("first_name", update_log.changes)


class AuditAndBackupTests(BaseDataMixin, TestCase):
    def test_login_and_logout_are_logged(self):
        response = self.client.post(
            "/accounts/login/", {"username": "supervisor", "password": PASSWORD}, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            AuditLog.objects.filter(action=AuditLog.Action.LOGIN, user=self.supervisor).exists()
        )
        self.client.post("/accounts/logout/")
        self.assertTrue(
            AuditLog.objects.filter(action=AuditLog.Action.LOGOUT, user=self.supervisor).exists()
        )

    def test_failed_login_is_not_logged_as_success(self):
        response = self.client.post("/accounts/login/", {"username": "supervisor", "password": "wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AuditLog.objects.filter(action=AuditLog.Action.LOGIN).exists())

    def test_update_view_records_changed_fields(self):
        record = make_attendance(self.ramesh, self.today, "ABSENT")
        self.client.force_login(self.supervisor)
        data = formset_payload(
            [("09:00", "18:00")], status="PRESENT", employee=self.ramesh.pk,
            date=self.today, remarks="Updated",
        )
        response = self.client.post(f"/attendance/{record.pk}/edit/", data)
        self.assertEqual(response.status_code, 302)
        log = AuditLog.objects.filter(action="UPDATE", model_name="Attendance").latest("id")
        self.assertIn("status", log.changes)
        self.assertIn("punches", log.changes)
        self.assertNotIn("employee", log.changes)
        self.assertEqual(log.changes["status"]["from"], "ABSENT")
        self.assertEqual(log.changes["status"]["to"], "PRESENT")
        self.assertEqual(len(log.changes["punches"]["from"]), 0)
        self.assertEqual(len(log.changes["punches"]["to"]), 1)

    def test_protected_employee_delete_is_blocked_gracefully(self):
        Attendance.objects.create(employee=self.ramesh, date=self.today, status="ABSENT")
        self.client.force_login(self.admin)
        response = self.client.post(f"/employees/{self.ramesh.pk}/delete/", follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Employee.objects.filter(pk=self.ramesh.pk).exists())
        self.assertContains(response, "cannot be deleted")

    def test_audit_log_view_filters(self):
        AuditLog.objects.create(user=self.admin, action="CREATE", description="Created something", model_name="Machine")
        AuditLog.objects.create(user=self.supervisor, action="UPDATE", description="Updated something", model_name="Employee")
        self.client.force_login(self.admin)
        response = self.client.get("/activity/?filtered=1&action=UPDATE")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_logs"], 1)
        self.assertContains(response, "Updated something")
        self.assertNotContains(response, "Created something")

    def test_create_backup_and_download(self):
        from django.db import connection

        vendor = connection.vendor
        backend_name = "_backup_postgresql" if vendor == "postgresql" else "_backup_sqlite"
        expected_prefix = BACKUP_PREFIX + ("postgresql_" if vendor == "postgresql" else "sqlite_")
        expected_ext = ".dump" if vendor == "postgresql" else ".sqlite3"

        temp_dir = tempfile.mkdtemp(prefix="marania360_backup_test_")
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        with override_settings(BACKUP_DIR=temp_dir, BACKUP_RETENTION_DAYS=30):
            def fake_backend(target):
                target.write_bytes(b"MARANIA360-FAKE-BACKUP" + b"0" * 100)

            with patch(f"core.backup.{backend_name}", side_effect=fake_backend):
                path = create_backup()
            self.assertTrue(path.exists())
            self.assertTrue(path.name.startswith(expected_prefix))
            self.assertTrue(path.name.endswith(expected_ext))
            self.assertEqual(len(list_backups()), 1)
            self.assertIsNone(resolve_backup_file("../" + path.name))
            self.assertIsNone(resolve_backup_file("not-a-backup.txt"))

            self.client.force_login(self.admin)
            response = self.client.get("/backups/")
            self.assertContains(response, path.name)
            download = self.client.get(f"/backups/{path.name}/download/")
            self.assertEqual(download.status_code, 200)
            self.assertTrue(b"".join(download.streaming_content).startswith(b"MARANIA360-FAKE-BACKUP"))

            with patch(f"core.backup.{backend_name}", side_effect=fake_backend):
                call_command("backup_db", verbosity=0)
            self.assertEqual(len(list_backups()), 2)

    def test_backup_create_view_logs_and_reports_failure(self):
        temp_dir = tempfile.mkdtemp(prefix="marania360_backup_test_")
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        with override_settings(BACKUP_DIR=temp_dir):
            self.client.force_login(self.admin)
            with patch("core.views.create_backup", side_effect=RuntimeError("pg_dump not found")):
                response = self.client.post("/backups/create/", follow=True)
            self.assertContains(response, "Backup failed: pg_dump not found")

            fake_path = __import__("pathlib").Path(temp_dir) / f"{BACKUP_PREFIX}sqlite_20270101_120000.sqlite3"
            fake_path.write_bytes(b"backup")
            with patch("core.views.create_backup", return_value=fake_path):
                response = self.client.post("/backups/create/", follow=True)
            self.assertContains(response, "Backup created")
            self.assertTrue(AuditLog.objects.filter(action="BACKUP").exists())

    def test_backup_views_require_admin(self):
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get("/backups/").status_code, 403)
        self.assertEqual(self.client.post("/backups/create/").status_code, 403)


class TimeEntryTests(BaseDataMixin, TestCase):
    def test_typed_times_are_parsed(self):
        from core.forms import parse_flexible_time

        cases = {
            "9": time(9, 0), "930": time(9, 30), "0930": time(9, 30), "9:30": time(9, 30),
            "9.30": time(9, 30), "9h30": time(9, 30), "2pm": time(14, 0), "2.30pm": time(14, 30),
            "12am": time(0, 0), "12pm": time(12, 0), "1430": time(14, 30), "18:00": time(18, 0),
            " 6 : 05 ": time(6, 5),
        }
        for raw, expected in cases.items():
            self.assertEqual(parse_flexible_time(raw), expected, raw)

    def test_invalid_typed_times_are_rejected(self):
        from core.forms import parse_flexible_time

        for raw in ["25:00", "9:75", "13pm", "0pm", "abc", "", "12345"]:
            with self.assertRaises(ValidationError, msg=raw):
                parse_flexible_time(raw)

    def test_formset_accepts_quick_typed_times(self):
        instance = Attendance(employee=self.ramesh, date=self.today, status="PRESENT")
        data = formset_payload(
            [("930", "1pm"), ("2pm", "530pm")], status="PRESENT", employee=self.ramesh.pk
        )
        formset = AttendancePunchFormSet(data, instance=instance, prefix="punches")
        self.assertTrue(formset.is_valid(), formset.errors)
        self.assertEqual(formset.cleaned_data[0]["check_in"], time(9, 30))
        self.assertEqual(formset.cleaned_data[1]["check_out"], time(17, 30))

    def test_lookup_reports_existing_record(self):
        self.client.force_login(self.supervisor)
        none = self.client.get(
            "/attendance/lookup/",
            {"employee": self.ramesh.pk, "date": self.today.isoformat()},
        ).json()
        self.assertFalse(none["exists"])

        record = make_attendance(self.ramesh, self.today, "PRESENT")
        found = self.client.get(
            "/attendance/lookup/",
            {"employee": self.ramesh.pk, "date": self.today.isoformat()},
        ).json()
        self.assertTrue(found["exists"])
        self.assertIn(f"/attendance/{record.pk}/edit/", found["url"])

    def test_create_page_opens_existing_record_for_employee_and_date(self):
        record = make_attendance(self.ramesh, self.today, "PRESENT")
        self.client.force_login(self.supervisor)
        response = self.client.get(
            "/attendance/add/",
            {"employee": self.ramesh.pk, "date": self.today.isoformat()},
        )
        self.assertRedirects(
            response, f"/attendance/{record.pk}/edit/?existing=1", fetch_redirect_response=False
        )
        followed = self.client.get(response["Location"])
        self.assertContains(followed, "already exists")
        self.assertEqual(followed.context["form"].instance.pk, record.pk)

    def test_create_page_prefills_employee_and_date_when_no_record(self):
        self.client.force_login(self.supervisor)
        response = self.client.get(
            "/attendance/add/",
            {"employee": self.suresh.pk, "date": (self.today - timedelta(days=1)).isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(form.initial["employee"], self.suresh.pk)
        self.assertEqual(form.initial["date"], self.today - timedelta(days=1))
        self.assertContains(response, 'data-lookup-url="/attendance/lookup/"')

    def test_posting_an_existing_employee_and_date_never_duplicates(self):
        record = make_attendance(self.ramesh, self.today, "ABSENT")
        self.client.force_login(self.supervisor)
        data = formset_payload(
            [("09:00", "18:00")], status="PRESENT", employee=self.ramesh.pk, date=self.today
        )
        response = self.client.post("/attendance/add/", data)
        self.assertRedirects(
            response, f"/attendance/{record.pk}/edit/?existing=1", fetch_redirect_response=False
        )
        self.assertEqual(Attendance.objects.filter(employee=self.ramesh, date=self.today).count(), 1)
        record.refresh_from_db()
        self.assertEqual(record.status, "ABSENT")


BULK_SAMPLE = """01-12-2026/07:00 AM/06:30 PM
02-12-2026/07:10 AM/06:35 PM
03-12-2026/07:10 AM/06:35 PM
04-12-2026/07:08 AM/06:42 PM
05-12-2026/07:10 AM/06:35 PM
06-12-2026/07:10 AM/06:35 PM
07-12-2026/07:10 AM/06:40 PM
08-12-2026/07:15 AM/06:35 PM
09-12-2026/07:05 AM/06:35 PM
10-12-2026/07:15 AM/06:37 PM
11-12-2026/07:10 AM/07:01 PM
12-12-2026/07:05 AM/06:35 PM
13-12-2026/07:10 AM/06:45 PM
13-12-2026/06:45 PM/09:45 PM
"""


class BulkAttendanceTests(BaseDataMixin, TestCase):
    december = (date(2026, 12, 1), date(2026, 12, 31))

    def _parse(self, text):
        from attendance.bulk import parse_bulk_text

        return parse_bulk_text(text, *self.december)

    def test_sample_groups_multiple_intervals_per_date(self):
        days, errors = self._parse(BULK_SAMPLE)
        self.assertEqual(errors, [])
        self.assertEqual(len(days), 13)
        self.assertEqual(len(days[date(2026, 12, 13)]), 2)
        self.assertEqual(days[date(2026, 12, 13)][1].check_in, time(18, 45))

    def test_invalid_lines_are_reported_with_line_numbers(self):
        text = "\n".join([
            "31-02-2026/07:00 AM/06:00 PM",
            "01-11-2026/07:00 AM/06:00 PM",
            "03-12-2026/06:00 PM/07:00 AM",
            "04-12-2026/07:00 AM/08:00 AM",
            "04-12-2026/07:30 AM/09:00 AM",
            "05-12-2026/25:00/06:00 PM",
            "this is not a line",
        ])
        _, errors = self._parse(text)
        joined = "\n".join(errors)
        self.assertIn("Line 1: 31-02-2026 is not a valid date", joined)
        self.assertIn("Line 2: 01-11-2026 is outside the selected month", joined)
        self.assertIn("Line 3: check-out must be later than check-in", joined)
        self.assertIn("Line 5: 04-12-2026 07:30 overlaps the interval on line 4", joined)
        self.assertIn("Line 6: Enter a valid time", joined)
        self.assertIn("Line 7: Use DD-MM-YYYY", joined)

    def test_round_up_hours_helper(self):
        from attendance.bulk import round_up_hours

        self.assertEqual(round_up_hours(Decimal("8.00"), 0), Decimal("8.00"))
        self.assertEqual(round_up_hours(Decimal("8.01"), 0), Decimal("9.00"))
        self.assertEqual(round_up_hours(Decimal("8.17"), 15), Decimal("8.00"))
        self.assertEqual(round_up_hours(Decimal("8.33"), 15), Decimal("9.00"))
        self.assertEqual(round_up_hours(Decimal("10.75"), 15), Decimal("11.00"))
        self.assertEqual(round_up_hours(Decimal("0"), 0), Decimal("0.00"))

    def test_month_page_lists_only_the_selected_month(self):
        make_attendance(self.ramesh, date(2026, 12, 2), "PRESENT")
        make_attendance(self.ramesh, date(2026, 11, 28), "PRESENT")
        self.client.force_login(self.supervisor)
        response = self.client.get(
            "/attendance/bulk/", {"employee": self.ramesh.pk, "month": "2026-12"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["records"]), 1)
        self.assertEqual(response.context["records"][0].date, date(2026, 12, 2))
        self.assertEqual(response.context["month_label"], "December 2026")

    def test_preview_shows_days_and_blocks_save_on_errors(self):
        self.client.force_login(self.supervisor)
        response = self.client.post(
            "/attendance/bulk/preview/",
            {"employee": self.ramesh.pk, "month": "2026-12", "replace": "1",
             "text": BULK_SAMPLE + "02-12-2026/07:00 AM/06:00 PM\n"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["has_errors"])
        self.assertContains(response, "Nothing will be saved")
        self.assertContains(response, "disabled")

        clean = self.client.post(
            "/attendance/bulk/preview/",
            {"employee": self.ramesh.pk, "month": "2026-12", "replace": "1", "text": BULK_SAMPLE},
        )
        self.assertFalse(clean.context["has_errors"])
        self.assertEqual(clean.context["total_days"], 13)
        self.assertEqual(Attendance.objects.count(), 0)

    def test_import_creates_days_with_correct_hours(self):
        self.client.force_login(self.supervisor)
        response = self.client.post(
            "/attendance/bulk/import/",
            {"employee": self.ramesh.pk, "month": "2026-12", "replace": "1", "text": BULK_SAMPLE},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Attendance.objects.filter(employee=self.ramesh).count(), 13)
        day13 = Attendance.objects.get(employee=self.ramesh, date=date(2026, 12, 13))
        self.assertEqual(day13.punch_count, 2)
        # 07:10–18:45 = 10.58 after the break, 18:45–21:45 = 3.00 (no break)
        self.assertEqual(day13.worked_hours, Decimal("13.58"))
        self.assertEqual(day13.overtime_hours, Decimal("5.58"))
        self.assertEqual(day13.status, "PRESENT")
        self.assertTrue(AuditLog.objects.filter(action="CREATE", description__icontains="Bulk attendance").exists())

    def test_import_with_replace_off_skips_existing_days(self):
        make_attendance(self.ramesh, date(2026, 12, 1), "ABSENT")
        self.client.force_login(self.supervisor)
        self.client.post(
            "/attendance/bulk/import/",
            {"employee": self.ramesh.pk, "month": "2026-12", "replace": "", "text": BULK_SAMPLE},
        )
        self.assertEqual(Attendance.objects.filter(employee=self.ramesh).count(), 13)
        self.assertEqual(
            Attendance.objects.get(employee=self.ramesh, date=date(2026, 12, 1)).status, "ABSENT"
        )

        self.client.post(
            "/attendance/bulk/import/",
            {"employee": self.ramesh.pk, "month": "2026-12", "replace": "1", "text": BULK_SAMPLE},
        )
        self.assertEqual(
            Attendance.objects.get(employee=self.ramesh, date=date(2026, 12, 1)).status, "PRESENT"
        )
        self.assertEqual(Attendance.objects.filter(employee=self.ramesh).count(), 13)

    def test_import_with_errors_saves_nothing(self):
        self.client.force_login(self.supervisor)
        self.client.post(
            "/attendance/bulk/import/",
            {"employee": self.ramesh.pk, "month": "2026-12", "replace": "1",
             "text": BULK_SAMPLE + "bad line\n"},
        )
        self.assertEqual(Attendance.objects.count(), 0)

    def test_clear_selected_removes_only_chosen_records(self):
        first = make_attendance(self.ramesh, date(2026, 12, 2), "PRESENT")
        second = make_attendance(self.ramesh, date(2026, 12, 3), "PRESENT")
        keep = make_attendance(self.ramesh, date(2026, 12, 4), "PRESENT")
        november = make_attendance(self.ramesh, date(2026, 11, 30), "PRESENT")
        self.client.force_login(self.supervisor)
        self.client.post(
            "/attendance/bulk/clear/",
            {"employee": self.ramesh.pk, "month": "2026-12", "ids": [first.pk, second.pk]},
        )
        remaining = set(Attendance.objects.values_list("pk", flat=True))
        self.assertEqual(remaining, {keep.pk, november.pk})
        self.assertEqual(AttendancePunch.objects.filter(attendance_id=first.pk).count(), 0)

    def test_clear_all_removes_month_only(self):
        make_attendance(self.ramesh, date(2026, 12, 2), "PRESENT")
        make_attendance(self.ramesh, date(2026, 12, 3), "PRESENT")
        november = make_attendance(self.ramesh, date(2026, 11, 30), "PRESENT")
        self.client.force_login(self.supervisor)
        self.client.post(
            "/attendance/bulk/clear/",
            {"employee": self.ramesh.pk, "month": "2026-12", "scope": "all"},
        )
        self.assertEqual(list(Attendance.objects.values_list("pk", flat=True)), [november.pk])
        self.assertTrue(AuditLog.objects.filter(action="DELETE", description__icontains="Cleared").exists())

    def test_clear_requires_a_selection_and_supervisor_role(self):
        record = make_attendance(self.ramesh, date(2026, 12, 2), "PRESENT")
        self.client.force_login(self.supervisor)
        self.client.post("/attendance/bulk/clear/", {"employee": self.ramesh.pk, "month": "2026-12"})
        self.assertEqual(Attendance.objects.count(), 1)

        self.client.force_login(self.staff)
        response = self.client.post(
            "/attendance/bulk/clear/",
            {"employee": self.ramesh.pk, "month": "2026-12", "ids": [record.pk]},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Attendance.objects.count(), 1)

    def test_bulk_page_shows_rounded_hours_column(self):
        make_attendance(self.ramesh, date(2026, 12, 2), "PRESENT")  # 09:00-18:00 => 8.00 worked
        # make a short day to see rounding effect
        att = Attendance.objects.create(employee=self.ramesh, date=date(2026, 12, 3), status="PRESENT")
        AttendancePunch.objects.create(attendance=att, check_in=time(9, 0), check_out=time(17, 10))
        att.recalculate_hours(commit=True)  # 8h10m minus 1h break = 7.17h
        self.client.force_login(self.supervisor)
        response = self.client.get(
            "/attendance/bulk/",
            {"employee": self.ramesh.pk, "month": "2026-12", "round": "15"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Rounded Hrs")
        self.assertContains(response, "Rounding grace (min)")
        records = list(response.context["records"])
        by_date = {r.date: r for r in records}
        self.assertEqual(by_date[date(2026, 12, 2)].rounded_hours, Decimal("8.00"))
        self.assertEqual(by_date[date(2026, 12, 3)].rounded_hours, Decimal("7.00"))  # 7h10m, grace 15 => 7
        self.assertEqual(response.context["round_minutes"], 15)

    def test_staff_can_upload_but_operators_cannot_open_bulk_page(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get("/attendance/bulk/").status_code, 200)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get("/attendance/bulk/").status_code, 403)


class DashboardTests(BaseDataMixin, TestCase):
    def test_dashboards_render_for_every_role(self):
        make_attendance(
            self.ramesh, self.today, "PRESENT",
            [(time(9, 0), time(13, 0)), (time(14, 0), time(18, 0))],
        )
        MachineOperation.objects.create(
            machine=self.machine1, operator=self.ramesh, date=self.today, shift="DAY",
            operating_hours=Decimal("8"), downtime_hours=Decimal("1"),
            production_output=Decimal("150"), output_unit="KILOGRAMS",
        )
        MendingActivity.objects.create(
            work_date=self.today, description="Pending", assigned_to=self.priya,
            quantity_assigned=3, status="PENDING",
        )
        BobbinTransaction.objects.create(
            transaction_type="ISSUE", employee=self.ramesh, quantity=12, bobbin_type="Cotton 40s",
        )
        for user, scope in [
            (self.admin, "org"), (self.supervisor, "org"),
            (self.staff, "staff"), (self.operator, "operator"), (self.operator2, "operator"),
        ]:
            self.client.force_login(user)
            response = self.client.get("/")
            self.assertEqual(response.status_code, 200, user.username)
            self.assertEqual(response.context["dashboard_scope"], scope)
            self.assertContains(response, "Dashboard")

    def test_staff_dashboard_has_no_employee_creation_link(self):
        self.client.force_login(self.staff)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'href="/employees/add/"')

    def test_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
