from .models import *
import json as _json
from django.db import models as _django_models


def coerce_json_field_value(value, field_obj=None, source_format="json"):
    """Normalize a JSONField value coming from JSON/CSV backup imports.

    CSV cells arrive as strings (possibly JSON-encoded, and legacy backups may
    contain double-encoded JSON strings). JSON backups are already typed, but
    legacy double-encoded strings are also unwrapped here.
    """
    field_obj = field_obj or _django_models.JSONField()
    if isinstance(value, str):
        if value.strip() == "":
            if getattr(field_obj, "null", False):
                return None
            if getattr(field_obj, "has_default", lambda: False)():
                return field_obj.get_default()
            return None
        if source_format == "csv":
            try:
                value = _json.loads(value)
            except Exception:
                return value
        # Unwrap legacy double-encoded JSON strings (up to two levels)
        for _ in range(2):
            if not isinstance(value, str):
                break
            text = value.strip()
            if not text or text[0] not in '[{"':
                break
            try:
                value = _json.loads(text)
            except Exception:
                break
    return value

MODEL_REGISTRY = {
    "PartyRole": PartyRole,
    "Parties": Parties,
    "Materials": Materials,
    "Product": Product,
    "PriceCatalog": PriceCatalog,
    "CustomerPriceCatalog": CustomerPriceCatalog,
    "Invoice": Invoice,
    "InvoiceItem": InvoiceItem,
    "Configuration": Configuration,
    "CompanySettings": CompanySettings,
    "Order": Order,
    "OrderSpecification": OrderSpecification,
    "Sales": Sales,
    "Purchase": Purchase,
    "Expense": Expense,
    "PriceListConfiguration": PriceListConfiguration,
    "ProfitLoss": ProfitLoss,
    "TwineInventory": TwineInventory,
    "ExcelSheet": ExcelSheet,
    "PaymentReceipt": PaymentReceipt,
    "PaymentAllocation": PaymentAllocation,
    "OpeningBalance": OpeningBalance,
    "MaterialConversionRatio": MaterialConversionRatio,
    "ProcessingCost": ProcessingCost,
    "MachineOperationalCost": MachineOperationalCost,
    "AdditionalCost": AdditionalCost,
    "ExtraMeshConfig": ExtraMeshConfig,
    "PriceListColourConfiguration": PriceListColourConfiguration,
    "AdHocColourConfiguration": AdHocColourConfiguration,
    "TargetProfitConfiguration": TargetProfitConfiguration,
    "Production": Production,
    "ProductionTracker": ProductionTracker,
    "ProfitAnalytics": ProfitAnalytics,
    "ProfitAnalysis": ProfitAnalysis,
    "PieceWeightAnalyser": PieceWeightAnalyser,
    "SettlementInvoice": SettlementInvoice,
    "ApplicationModule": ApplicationModule,
    "UserCategory": UserCategory,
    "UserProfile": UserProfile,
    "AuditLog": AuditLog,
    "TransportationDetails": TransportationDetails,
    "PartyTransportationDetail": PartyTransportationDetail,
    "EwayBillConfig": EwayBillConfig,
    "EwayBill": EwayBill,
    "EwayBillLog": EwayBillLog,
    "BackupState": BackupState,
    "BackupSettings": BackupSettings,
}

UNIQUE_KEY_MODEL = {
    "PartyRole": "",
    "Parties": "code",
    "Materials": "code",
    "Product": "code",
    "PriceCatalog": "",
    "CustomerPriceCatalog": "",
    "Invoice": "invoice_number",
    "InvoiceItem": "",
    "Configuration": "",
    "CompanySettings": "",
    "Order": "",
    "OrderSpecification": "",
    "Sales": "",
    "Purchase": "",
    "Expense": "",
    "PriceListConfiguration": "",
    "ProfitLoss": "",
    "TwineInventory": "",
    "ExcelSheet": "",
    "PaymentReceipt": "receipt_no",
    "PaymentAllocation": "",
    "OpeningBalance": "",
    "MaterialConversionRatio": "material_code",
    "ProcessingCost": "material_code",
    "MachineOperationalCost": "machine_number",
    "AdditionalCost": "",
    "ExtraMeshConfig": "",
    "PriceListColourConfiguration": "",
    "TargetProfitConfiguration": "",
    "Production": "",
    "ProductionTracker": "",
    "ProfitAnalytics": "",
    "ProfitAnalysis": "",
    "PieceWeightAnalyser": "",
    "SettlementInvoice": "settlement_invoice_number",
    "ApplicationModule": "key",
    "UserCategory": "name",
    "UserProfile": "",
    "AuditLog": "",
    "AdHocColourConfiguration": "",
    "TransportationDetails": "",
    "PartyTransportationDetail": "",
    "EwayBillConfig": "",
    "EwayBill": "",
    "EwayBillLog": "",
    "BackupState": "",
    "BackupSettings": "",
}

# Import order for Backup Import All - respects FK dependencies
# Models must be imported in this order to avoid foreign key violations
IMPORT_ORDER = [
    # Level 0: No FK dependencies
    "PartyRole",
    "Configuration",
    "CompanySettings",
    "AdditionalCost",
    "ExtraMeshConfig",
    "MaterialConversionRatio",
    "ProcessingCost",
    "MachineOperationalCost",
    "ExcelSheet",
    "ApplicationModule",
    "EwayBillConfig",
    # Level 1: Depends on PartyRole
    "Parties",    # Level 2: Depends on Parties
    "TransportationDetails",
    "PartyTransportationDetail",
    "Materials",
    "UserCategory",

    # Level 3: Depends on Materials, Parties
    "Product",

    # Level 4: Depends on Product, Parties
    "PriceCatalog",
    "PriceListConfiguration",
    "PriceListColourConfiguration",
    "AdHocColourConfiguration",
    "TargetProfitConfiguration",

    # Level 5: Depends on PriceCatalog, Parties
    "CustomerPriceCatalog",

    # Level 6: Depends on Parties (no direct FK but references)
    "Order",

    # Level 7: Depends on Order
    "OrderSpecification",
    "Production",
    "ProductionTracker",

    # Level 8: Depends on Production
    "ProfitAnalytics",

    # Level 8b: Depends on ProductionTracker
    "ProfitAnalysis",

    # Level 9: Depends on Parties (string references)
    "Invoice",

    # Level 10: Depends on Invoice
    "InvoiceItem",
    "EwayBill",
    "EwayBillLog",

    # Level 11: Depends on Parties, Order, Invoice (string references)
    "Sales",
    "Purchase",
    "Expense",
    "OpeningBalance",
    "SettlementInvoice",

    # Level 12: Depends on Invoice, Expense, OpeningBalance, SettlementInvoice
    "PaymentReceipt",

    # Level 13: Depends on PaymentReceipt, Invoice, Expense, OpeningBalance, SettlementInvoice
    "PaymentAllocation",

    # Level 14: Standalone financial data
    "ProfitLoss",
    "TwineInventory",
    "PieceWeightAnalyser",

    # Level 15: User management (depends on ApplicationModule)
    "UserProfile",

    # Level 16: Audit log (depends on auth.User - imported last)
    "AuditLog",
    "BackupState",
    "BackupSettings",
]

def fk_lookup_field(fk):
    """Field on the related model used to represent/resolve a ForeignKey in backups.

    If the FK targets the related model's ``id`` and that model has a natural
    unique field (e.g. auth.User.username, UserCategory.name), use that field;
    otherwise use the FK target field (primary key id or explicit to_field).
    Both export and import must use this same rule.
    """
    rel_model = fk.remote_field.model
    rel_field = fk.target_field.name
    if rel_field == "id":
        for rel_f in rel_model._meta.fields:
            if getattr(rel_f, "unique", False) and rel_f.name != "id":
                return rel_f.name
    return rel_field


def m2m_export_values(obj, m2m_field):
    """Return list of related primary-key values for a ManyToMany field."""
    rel_pk_attname = m2m_field.remote_field.model._meta.pk.attname
    return [getattr(rel_obj, rel_pk_attname) for rel_obj in getattr(obj, m2m_field.name).all()]
