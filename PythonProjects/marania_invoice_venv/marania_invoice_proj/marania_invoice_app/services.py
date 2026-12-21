import csv, json,io
from django.http import HttpResponse
from django.db import transaction
from .serializers import MODEL_REGISTRY
from django.db.models import F
from .config import REPORT_CONFIG

@transaction.atomic
def export_data(model_name, file_type):
    model = MODEL_REGISTRY[model_name]
    queryset = model.objects.all()
    fields = [f.name for f in model._meta.fields]

    # For ForeignKey fields, determine what value to export
    # For OrderSpecification.order, export order_key (PK) instead of order_number
    fk_export_map = {
        'OrderSpecification': {'order': 'order_key'},
        # Add other FK mappings here if needed
    }

    if file_type == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{model_name}.csv"'

        writer = csv.writer(response)
        writer.writerow(fields)

        fk_export_fields = fk_export_map.get(model_name, {})

        for obj in queryset:
            row = []
            for f in fields:
                value = getattr(obj, f)
                # For ForeignKey fields with export mapping, get the related field value
                if f in fk_export_fields and value is not None:
                    related_field = fk_export_fields[f]
                    value = getattr(value, related_field, '')
                row.append(value if value is not None else '')
            writer.writerow(row)

        return response

    if file_type == "json":
        data = []
        fk_export_fields = fk_export_map.get(model_name, {})

        for obj in queryset:
            record = {}
            for f in fields:
                value = getattr(obj, f)
                # For ForeignKey fields with export mapping, get the related field value
                if f in fk_export_fields and value is not None:
                    related_field = fk_export_fields[f]
                    value = getattr(value, related_field, '')
                record[f] = value if value is not None else ''
            data.append(record)

        response = HttpResponse(
            json.dumps(data, indent=2, default=str),
            content_type="application/json"
        )
        response["Content-Disposition"] = f'attachment; filename="{model_name}.json"'
        return response


@transaction.atomic
def import_data(model_name, file, file_type):
    model = MODEL_REGISTRY[model_name]
    fields = [f.name for f in model._meta.fields]

    if file_type == "csv":
        decoded = file.read().decode("utf-8")
        reader = csv.DictReader(io.StringIO(decoded))

        for row in reader:
            clean = {k: v if v != "" else None for k, v in row.items()}
            model.objects.update_or_create(**clean)

    elif file_type == "json":
        records = json.load(file)
        for record in records:
            model.objects.update_or_create(**record)



# report functions 


def get_report_queryset(report_key, start_date, end_date):
    if report_key not in REPORT_CONFIG:
        report_key = "invoice"
    config = REPORT_CONFIG[report_key]
    model = config["model"]
    date_field = config["date_field"]

    qs = model.objects.all()

    if start_date and end_date:
        qs = qs.filter(**{
            f"{date_field}__range": [start_date, end_date]
        })

    return qs


def serialize_report_data(report_key, queryset):
    config = REPORT_CONFIG[report_key]
    rows = []

    for obj in queryset:
        row = {}
        for field, label in config["columns"]:
            value = obj
            for part in field.split("__"):
                value = getattr(value, part, "")
            row[label] = value if value is not None else "" # value
        rows.append(row)

    return rows
