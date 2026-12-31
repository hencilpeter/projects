"""Seed a realistic demo dataset for MARANIA 360.

Usage:
    python manage.py seed_demo            # only seeds an empty database
    python manage.py seed_demo --reset    # wipes operational data and reseeds
"""
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import random

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import User
from attendance.models import Attendance, AttendancePunch
from bobbins.models import BobbinTransaction
from core.audit import log_activity
from core.models import AuditLog
from employees.models import Department, Employee
from machines.models import Machine, MachineAssignment, MachineOperation
from mending.models import MendingActivity


DEPARTMENTS = [
    ("Production", "PROD", "Knitting, winding and machine operations."),
    ("Mending", "MEND", "Mending, linking and finishing activities."),
    ("Quality Control", "QC", "Fabric and output inspection."),
    ("Maintenance", "MAINT", "Machine maintenance and utilities."),
    ("Stores", "STORES", "Yarn, bobbins and spare parts stores."),
    ("Administration", "ADMIN", "HR, finance and administration."),
]

EMPLOYEES = [
    # first, last, designation, dept code, gender, joining days ago, status, type
    ("Ramesh", "Kumar", "Senior Machine Operator", "PROD", "MALE", 1180, "ACTIVE", "FULL_TIME"),
    ("Suresh", "Patel", "Machine Operator", "PROD", "MALE", 860, "ACTIVE", "FULL_TIME"),
    ("Anita", "Sharma", "Mending Supervisor", "MEND", "FEMALE", 1500, "ACTIVE", "FULL_TIME"),
    ("Priya", "Verma", "Linking Operator", "MEND", "FEMALE", 420, "ACTIVE", "FULL_TIME"),
    ("Imran", "Sheikh", "Quality Inspector", "QC", "MALE", 910, "ACTIVE", "FULL_TIME"),
    ("Lakshmi", "Nair", "Production Supervisor", "PROD", "FEMALE", 1840, "ACTIVE", "FULL_TIME"),
    ("Arjun", "Mehta", "Maintenance Technician", "MAINT", "MALE", 1120, "ACTIVE", "FULL_TIME"),
    ("Kavita", "Joshi", "Store Keeper", "STORES", "FEMALE", 730, "ON_LEAVE", "FULL_TIME"),
    ("Deepak", "Yadav", "Winding Operator", "PROD", "MALE", 540, "ACTIVE", "FULL_TIME"),
    ("Sunita", "Devi", "Mending Operator", "MEND", "FEMALE", 210, "ACTIVE", "CONTRACT"),
    ("Mohan", "Lal", "HR & Admin Executive", "ADMIN", "MALE", 1460, "ACTIVE", "FULL_TIME"),
    ("Farhan", "Ali", "Winding Operator", "PROD", "MALE", 95, "ACTIVE", "CONTRACT"),
    ("Neha", "Singh", "Machine Operator", "PROD", "FEMALE", 780, "RESIGNED", "FULL_TIME"),
    ("Vikas", "Rao", "Winding Operator", "PROD", "MALE", 610, "ACTIVE", "FULL_TIME"),
]

MACHINES = [
    # number, name, type, manufacturer, model, location, capacity, status, unit, install days ago
    ("M-001", "Circular Knitter 1", "Circular Knitting Machine", "Terrot", "S296-1", "Production Hall A", 25, "OPERATIONAL", "KILOGRAMS", 1420),
    ("M-002", "Circular Knitter 2", "Circular Knitting Machine", "Terrot", "S296-2", "Production Hall A", 25, "OPERATIONAL", "KILOGRAMS", 1350),
    ("M-003", "Winder 1", "Winding Machine", "SSM", "GW-120", "Production Hall B", 120, "OPERATIONAL", "KILOGRAMS", 1100),
    ("M-004", "Winder 2", "Winding Machine", "SSM", "GW-120", "Production Hall B", 120, "OPERATIONAL", "KILOGRAMS", 980),
    ("M-005", "Flat Knitter 1", "Flat Knitting Machine", "Stoll", "CMS 530", "Production Hall A", 15, "OPERATIONAL", "PIECES", 1260),
    ("M-006", "Flat Knitter 2", "Flat Knitting Machine", "Stoll", "CMS 530", "Production Hall A", 15, "MAINTENANCE", "PIECES", 1180),
    ("M-007", "Linking Machine 1", "Linking Machine", "Scomar", "LK-40", "Finishing Hall C", 40, "OPERATIONAL", "PIECES", 900),
    ("M-008", "Checking Table 1", "Checking Machine", "Kwality", "CT-50", "Quality Control Room", 50, "IDLE", "PIECES", 760),
]

# current assignments: (machine number, employee index, shift, days ago, remarks)
ASSIGNMENTS = [
    ("M-001", 0, "DAY", 45, "Primary circular knitter operator"),
    ("M-005", 0, "NIGHT", 30, "Night shift flat knitting"),
    ("M-002", 1, "DAY", 40, "Circular knitter operator"),
    ("M-003", 8, "DAY", 35, "Winding machine operator"),
    ("M-004", 13, "NIGHT", 28, "Night shift winding"),
    ("M-007", 3, "DAY", 25, "Linking machine operator"),
]

BOBBIN_TYPES = [
    "Cotton 40s – White",
    "Cotton 30s – Black",
    "Polyester 30s – Navy",
    "Blended 40s – Grey",
    "Cotton 24s – Cream",
]


def aware_dt(day, hour=10, minute=0):
    return timezone.make_aware(
        datetime.combine(day, time(hour, minute)), timezone.get_current_timezone()
    )


def q2(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Command(BaseCommand):
    help = "Seed demo departments, employees, users, machines, attendance, operations, bobbins and mending data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete existing operational data before seeding.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        reset = options["reset"]

        if Employee.objects.exists() and not reset:
            self.stdout.write(
                self.style.WARNING(
                    "Employee data already exists. Use --reset to wipe operational data and reseed."
                )
            )
            return

        if reset:
            self._wipe_data()
            self.stdout.write("Existing operational data removed.")

        rng = random.Random(3602027)
        today = timezone.localdate()

        # ------------------------------------------------------------------
        # Departments
        # ------------------------------------------------------------------
        departments = {}
        for name, code, description in DEPARTMENTS:
            department, _ = Department.objects.update_or_create(
                code=code, defaults={"name": name, "description": description}
            )
            departments[code] = department

        # ------------------------------------------------------------------
        # Employees
        # ------------------------------------------------------------------
        employees = []
        for index, row in enumerate(EMPLOYEES, start=1):
            first, last, designation, dept_code, gender, joining_days, status, emp_type = row
            joining = today - timedelta(days=joining_days)
            birth_year = 1980 + (index * 3) % 18
            employee = Employee(
                first_name=first,
                last_name=last,
                email=f"{first.lower()}.{last.lower()}@marania.example",
                phone=f"+91 98765 {40000 + index:05d}",
                alternate_phone="",
                date_of_birth=today.replace(year=birth_year, month=((index * 2) % 12) + 1, day=((index * 5) % 26) + 1),
                gender=gender,
                address=f"House {10 + index}, Marania Worker Colony, Industrial Area",
                designation=designation,
                department=departments[dept_code],
                joining_date=joining,
                employment_type=emp_type,
                status=status,
                emergency_contact_name=f"{first} Family Contact",
                emergency_contact_phone=f"+91 90000 {10000 + index:05d}",
                notes="",
            )
            employee.full_clean()
            employee.save()
            employees.append(employee)

        # ------------------------------------------------------------------
        # Users
        # ------------------------------------------------------------------
        admin = User.objects.create_superuser(
            username="admin",
            password="Admin@123",
            email="admin@marania.example",
            first_name="System",
            last_name="Administrator",
            role=User.Role.ADMIN,
            phone="+91 98765 40000",
        )
        supervisor = User.objects.create_user(
            username="supervisor",
            password="Super@123",
            email="supervisor@marania.example",
            first_name="Lakshmi",
            last_name="Nair",
            role=User.Role.SUPERVISOR,
            phone="+91 98765 40006",
        )
        operator = User.objects.create_user(
            username="operator",
            password="Operator@123",
            email="ramesh.kumar@marania.example",
            first_name="Ramesh",
            last_name="Kumar",
            role=User.Role.OPERATOR,
            employee=employees[0],
            phone=employees[0].phone,
        )
        User.objects.create_user(
            username="operator2",
            password="Operator@123",
            email="suresh.patel@marania.example",
            first_name="Suresh",
            last_name="Patel",
            role=User.Role.OPERATOR,
            employee=employees[1],
            phone=employees[1].phone,
        )
        staff = User.objects.create_user(
            username="staff",
            password="Staff@123",
            email="mohan.lal@marania.example",
            first_name="Mohan",
            last_name="Lal",
            role=User.Role.STAFF,
            employee=employees[10],
            phone=employees[10].phone,
        )

        # ------------------------------------------------------------------
        # Machines & current assignments
        # ------------------------------------------------------------------
        machines = {}
        for number, name, mtype, manufacturer, model, location, capacity, status, unit, install_days in MACHINES:
            machine = Machine(
                machine_number=number,
                name=name,
                machine_type=mtype,
                manufacturer=manufacturer,
                model_number=model,
                location=location,
                capacity_per_hour=Decimal(capacity),
                status=status,
                installation_date=today - timedelta(days=install_days),
                notes="",
            )
            machine.full_clean()
            machine.save()
            machines[number] = machine

        machine_units = {row[0]: row[8] for row in MACHINES}
        machine_capacities = {row[0]: Decimal(row[6]) for row in MACHINES}

        for machine_number, employee_index, shift, days_ago, remarks in ASSIGNMENTS:
            assignment = MachineAssignment(
                machine=machines[machine_number],
                operator=employees[employee_index],
                assigned_date=today - timedelta(days=days_ago),
                shift=shift,
                remarks=remarks,
            )
            assignment.full_clean()
            assignment.save()

        # ------------------------------------------------------------------
        # Attendance: last 35 days, Sundays off
        # ------------------------------------------------------------------
        today_pattern = ["PRESENT", "PRESENT", "PRESENT", "LATE", "PRESENT", "PRESENT", "HALF_DAY", "ON_LEAVE", "PRESENT", "PRESENT", "PRESENT", "PRESENT", "ABSENT", "PRESENT"]
        for day_offset in range(34, -1, -1):
            day = today - timedelta(days=day_offset)
            if day.weekday() == 6:  # Sunday weekly off
                continue
            for index, employee in enumerate(employees):
                if day < employee.joining_date:
                    continue
                if employee.status == Employee.Status.RESIGNED and day_offset < 20:
                    continue

                if day == today:
                    status = today_pattern[index % len(today_pattern)]
                elif employee.status == Employee.Status.ON_LEAVE:
                    status = "ON_LEAVE"
                elif employee.status == Employee.Status.RESIGNED:
                    status = "PRESENT" if rng.random() < 0.9 else "ABSENT"
                else:
                    roll = rng.random()
                    if roll < 0.84:
                        status = "PRESENT"
                    elif roll < 0.91:
                        status = "LATE"
                    elif roll < 0.95:
                        status = "HALF_DAY"
                    elif roll < 0.985:
                        status = "ABSENT"
                    else:
                        status = "ON_LEAVE"

                intervals = []
                remarks = ""
                if status in {"PRESENT", "LATE"}:
                    if status == "LATE":
                        check_in = time(9, rng.choice([20, 25, 30, 40, 50]))
                    else:
                        check_in = time(8, rng.choice([52, 55, 58, 59])) if rng.random() < 0.5 else time(9, rng.choice([0, 2, 4]))
                    check_out = rng.choice([time(17, 30), time(18, 0), time(18, 30), time(19, 0)])
                    intervals = [(check_in, check_out)]
                    if status == "LATE":
                        remarks = "Late arrival"

                    # Some working days have a split shift with two check-in/out
                    # intervals. Ramesh and Deepak always show one today so the
                    # multi-interval feature is immediately visible in the demo.
                    split_today = day == today and index in {0, 8}
                    if status == "PRESENT" and (split_today or rng.random() < 0.18):
                        end_of_day = time(19, 0) if rng.random() < 0.3 else time(18, 0)
                        intervals = [
                            (time(9, 0), time(13, 0)),
                            (time(14, 0), end_of_day),
                        ]
                elif status == "HALF_DAY":
                    intervals = [(time(9, 0), time(13, 30))]
                    remarks = "Half day – personal work"
                elif status == "ON_LEAVE":
                    remarks = "Approved leave"
                elif status == "ABSENT":
                    remarks = "Absent without information" if rng.random() < 0.4 else ""

                attendance = Attendance.objects.create(
                    employee=employee,
                    date=day,
                    status=status,
                    remarks=remarks,
                )
                for check_in, check_out in intervals:
                    AttendancePunch.objects.create(
                        attendance=attendance, check_in=check_in, check_out=check_out
                    )
                attendance.recalculate_hours(commit=True)

        # ------------------------------------------------------------------
        # Machine operations: last 21 days, Sundays off
        # ------------------------------------------------------------------
        shift_operator = {
            ("M-001", "DAY"): employees[0],
            ("M-005", "NIGHT"): employees[0],
            ("M-002", "DAY"): employees[1],
            ("M-003", "DAY"): employees[8],
            ("M-004", "NIGHT"): employees[13],
            ("M-007", "DAY"): employees[3],
        }
        downtime_reasons = [
            "Yarn breakage",
            "Needle replacement",
            "Preventive cleaning",
            "Power fluctuation",
            "Material waiting",
            "Needle line adjustment",
        ]
        active_machines = [
            ("M-001", "DAY"),
            ("M-002", "DAY"),
            ("M-003", "DAY"),
            ("M-004", "NIGHT"),
            ("M-005", "NIGHT"),
            ("M-007", "DAY"),
        ]
        for day_offset in range(20, -1, -1):
            day = today - timedelta(days=day_offset)
            if day.weekday() == 6:
                continue
            for machine_number, shift in active_machines:
                if day < (today - timedelta(days=45)):
                    continue
                operating = q2(rng.uniform(7.0, 9.5))
                downtime = Decimal("0.00")
                if rng.random() < 0.35:
                    downtime = q2(rng.uniform(0.25, 1.5))
                elif rng.random() < 0.1:
                    downtime = q2(rng.uniform(1.5, 2.5))
                operating = min(operating, Decimal("24.00") - downtime)
                capacity = machine_capacities[machine_number]
                if operating > 0:
                    output = q2(operating * capacity * Decimal(str(rng.uniform(0.68, 0.9))))
                else:
                    output = Decimal("0.00")
                MachineOperation.objects.create(
                    machine=machines[machine_number],
                    operator=shift_operator[(machine_number, shift)],
                    date=day,
                    shift=shift,
                    operating_hours=operating,
                    downtime_hours=downtime,
                    production_output=output,
                    output_unit=machine_units[machine_number],
                    downtime_reason=rng.choice(downtime_reasons) if downtime > 0 else "",
                    remarks="",
                    recorded_by=supervisor,
                )

        # Maintenance machine: downtime-only entries for the last two days.
        for day_offset in (2, 1, 0):
            day = today - timedelta(days=day_offset)
            MachineOperation.objects.create(
                machine=machines["M-006"],
                operator=employees[6],
                date=day,
                shift="DAY",
                operating_hours=Decimal("0.00"),
                downtime_hours=Decimal("8.00"),
                production_output=Decimal("0.00"),
                output_unit="PIECES",
                downtime_reason="Preventive maintenance – needle bed overhaul",
                remarks="Machine under maintenance",
                recorded_by=supervisor,
            )

        # ------------------------------------------------------------------
        # Bobbin ledger (chronological per employee so balances stay valid)
        # ------------------------------------------------------------------
        ledger_employees = [employees[0], employees[1], employees[3], employees[8], employees[11], employees[13]]
        machine_cycle = ["M-001", "M-002", "M-005", "M-003", "M-004", "M-007"]
        for idx, employee in enumerate(ledger_employees):
            base = 18 + (idx % 4) * 2  # 18, 20, 22, 24 ...
            events = [
                # days ago, type, qty, good, damaged, missing, unused, bobbin type index, machine number
                (base + 12, "ISSUE", 20 + idx, 0, 0, 0, 0, 0, machine_cycle[idx % len(machine_cycle)]),
                (base + 8, "ISSUE", 10 + idx, 0, 0, 0, 0, 1, machine_cycle[(idx + 1) % len(machine_cycle)]),
                (base + 5, "RETURN", 16, 14, 1, 0, 1, 0, machine_cycle[idx % len(machine_cycle)]),
                (base, "ISSUE", 12 + idx, 0, 0, 0, 0, 2, machine_cycle[(idx + 2) % len(machine_cycle)]),
                (max(base - 6, 1), "RETURN", 10, 8, 1, idx % 2, 1 - (idx % 2), 2, machine_cycle[(idx + 2) % len(machine_cycle)]),
            ]
            for days_ago, txn_type, qty, good, damaged, missing, unused, type_idx, machine_number in events:
                txn = BobbinTransaction(
                    transaction_type=txn_type,
                    transaction_date=today - timedelta(days=days_ago),
                    employee=employee,
                    machine=machines[machine_number],
                    bobbin_type=BOBBIN_TYPES[type_idx],
                    quantity=qty,
                    good_quantity=good,
                    damaged_quantity=damaged,
                    missing_quantity=missing,
                    unused_quantity=unused,
                    remarks="Routine issue" if txn_type == "ISSUE" else "Returned after lot completion",
                    recorded_by=supervisor,
                )
                txn.full_clean()
                txn.save()

        # ------------------------------------------------------------------
        # Mending activities
        # ------------------------------------------------------------------
        mending_workers = [employees[3], employees[9], employees[2], employees[3], employees[9], employees[3]]
        mending_rows = [
            # days ago, status, lot, description, worker index in mending_workers, qty assigned, qty completed, hour start, duration hours, notes
            (14, "COMPLETED", "LOT-2026-101", "Close needle line pull in 12 panel bodies; check for laddering.", 0, 12, 12, 10, 2, "All panels inspected and cleared."),
            (12, "COMPLETED", "LOT-2026-104", "Reinforce loose cuff rib on 8 sweaters.", 1, 8, 8, 11, 1, "Cuffs re-linked and pressed."),
            (10, "CANCELLED", "LOT-2026-090", "Repair dye stain on 5 front panels.", 2, 5, 0, 0, 0, "Cancelled – panels rejected by quality and written off."),
            (8, "COMPLETED", "LOT-2026-108", "Mend dropped stitches on 20 flat-knit sleeves.", 0, 20, 20, 9, 3, "Completed in two batches."),
            (6, "COMPLETED", "LOT-2026-110", "Correct collar alignment on 15 cardigans.", 3, 15, 15, 10, 2, "Collar re-attached; passed inspection."),
            (4, "COMPLETED", "LOT-2026-112", "Hole repair on 10 body panels (circular knit lot).", 1, 10, 10, 14, 2, "Blended yarn used for repair; shade matched."),
            (3, "COMPLETED", "LOT-2026-114", "Re-link open side seam on 18 garments.", 4, 18, 18, 10, 3, ""),
            (2, "COMPLETED", "LOT-2026-115", "Fix uneven hem on 6 skirts.", 5, 6, 6, 11, 1, "Hem re-finished."),
            (1, "IN_PROGRESS", "LOT-2026-118", "Mend needle marks on 16 bodices; replace damaged panel if needed.", 0, 16, 9, 10, 0, "9 of 16 completed; remaining panels on the table."),
            (1, "IN_PROGRESS", "LOT-2026-119", "Reinforce shoulder seams on 14 sweaters.", 1, 14, 5, 11, 0, "Progress slower due to matching yarn shade."),
            (0, "PENDING", "LOT-2026-121", "Repair dropped stitch line on 10 full-sleeve panels.", 3, 10, 0, 0, 0, ""),
            (0, "PENDING", "LOT-2026-122", "Unpick and re-sew buttons on 24 cardigans.", 5, 24, 0, 0, 0, "Buttons and thread kept in tray B4."),
            (0, "PENDING", "LOT-2026-123", "Check and repair loose neck rib on 9 sweaters.", 4, 9, 0, 0, 0, ""),
        ]
        for days_ago, status, lot, description, worker_idx, qty_assigned, qty_completed, hour, duration, notes in mending_rows:
            work_date = today - timedelta(days=days_ago)
            started_at = None
            completed_at = None
            if status in {"IN_PROGRESS", "COMPLETED"}:
                started_at = aware_dt(work_date, hour, 0)
            if status == "COMPLETED":
                completed_at = started_at + timedelta(hours=duration)
            activity = MendingActivity(
                work_date=work_date,
                lot_number=lot,
                description=description,
                assigned_to=mending_workers[worker_idx],
                quantity_assigned=qty_assigned,
                quantity_completed=qty_completed,
                status=status,
                started_at=started_at,
                completed_at=completed_at,
                notes=notes,
                created_by=supervisor,
            )
            activity.full_clean()
            activity.save()

        log_activity(
            None,
            AuditLog.Action.OTHER,
            user=supervisor,
            model_name="System",
            object_repr="Demo dataset",
            description="Seeded the MARANIA 360 demo dataset",
        )

        self.stdout.write(self.style.SUCCESS("Demo data seeded successfully."))
        self.stdout.write("")
        self.stdout.write("Demo accounts:")
        self.stdout.write("  Administrator   admin / Admin@123")
        self.stdout.write("  Supervisor      supervisor / Super@123")
        self.stdout.write("  Machine Operator operator / Operator@123  (linked to Ramesh Kumar)")
        self.stdout.write("                  operator2 / Operator@123 (linked to Suresh Patel)")
        self.stdout.write("  Staff           staff / Staff@123        (linked to Mohan Lal)")
        self.stdout.write("")
        self.stdout.write(
            f"Created {len(employees)} employees, {len(machines)} machines, "
            f"{Attendance.objects.count()} attendance records, "
            f"{MachineOperation.objects.count()} operations, "
            f"{BobbinTransaction.objects.count()} bobbin transactions and "
            f"{MendingActivity.objects.count()} mending activities."
        )

    def _wipe_data(self):
        BobbinTransaction.objects.all().delete()
        MendingActivity.objects.all().delete()
        MachineOperation.objects.all().delete()
        MachineAssignment.objects.all().delete()
        Attendance.objects.all().delete()
        AuditLog.objects.all().delete()
        User.objects.all().delete()
        Employee.objects.all().delete()
        Machine.objects.all().delete()
        Department.objects.all().delete()

        # Restart primary-key sequences so a reset database looks like a fresh
        # seed (employee #1, machine #1, ...) on both SQLite and PostgreSQL.
        tables = [
            "accounts_user",
            "core_auditlog",
            "employees_department",
            "employees_employee",
            "attendance_attendance",
            "attendance_attendancepunch",
            "machines_machine",
            "machines_machineassignment",
            "machines_machineoperation",
            "bobbins_bobbintransaction",
            "mending_mendingactivity",
        ]
        with connection.cursor() as cursor:
            if connection.vendor == "sqlite":
                placeholders = ", ".join(["%s"] * len(tables))
                cursor.execute(
                    f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})", tables
                )
            elif connection.vendor == "postgresql":
                for table in tables:
                    cursor.execute(f'ALTER SEQUENCE IF EXISTS "{table}_id_seq" RESTART WITH 1')
