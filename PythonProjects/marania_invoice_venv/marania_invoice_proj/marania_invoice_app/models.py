from django.db import models
from datetime import date
from decimal import Decimal

def current_indian_financial_year():
    today = date.today()
    year = today.year
    if today.month >= 4:  # April or later
        start_year = year
        end_year = year + 1
    else:  # January to March
        start_year = year - 1
        end_year = year
    #return f"{start_year}-{end_year}"  # e.g., "2025-2026"
    return f"{str(start_year)[-2:]}-{str(end_year)[-2:]}"


# Create your models here.
  
class PartyRole(models.Model):
    role = models.CharField(max_length=255)

    def __str__(self):
        return self.role


class Parties(models.Model):
    code = models.CharField(max_length=50, unique=True, primary_key=True)
    name = models.CharField(max_length=255)
    gst = models.CharField(max_length=20, blank=True, null=True)
    pincode = models.CharField(max_length=10, blank=True, null=True)
    distance_km = models.IntegerField(blank=True, null=True, help_text='Distance from Marania Filaments in KM')
    phone = models.CharField(max_length=50, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    address_bill_to = models.TextField(blank=True, null=True)
    address_ship_to = models.TextField(blank=True, null=True)
    is_within_state = models.BooleanField(default=True)
    roles = models.ManyToManyField('PartyRole', blank=True, db_constraint=False)
    
    created_at = models.DateTimeField(auto_now_add=True)   # automatically set on creation
    updated_at = models.DateTimeField(auto_now=True)       # automatically set on update

    def __str__(self):
        return f"{self.code}-{self.name}"


class Materials(models.Model):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=255)
    displayname = models.CharField(max_length=255, blank=True, null=True)

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0.00
    )

    gst = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
        help_text="GST percentage (e.g. 9.00)"
    )

    supplier = models.ForeignKey(
                            Parties,
                            to_field='code',
                            on_delete=models.DO_NOTHING,
                            related_name='materials',
                            db_constraint=False,   # ⭐ KEY LINE
                            null=True,
                            blank=True
                        )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.code}-{self.name}"
        

class Product(models.Model):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=200)
    display_name = models.CharField(max_length=200, blank=True, null=True)
    hsn = models.CharField(max_length=20, blank=True, null=True)

    # ✅ Reference Material here
    material = models.ForeignKey(
        Materials,
        to_field='code',
        on_delete=models.DO_NOTHING,
        related_name='products',
        db_constraint=False,   # ⭐ KEY LINE
        null=True, 
        blank=True, 
    )

    cgst = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=5, decimal_places=2, default=0)

    description = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.code}-{self.name}"
    

class PriceCatalog(models.Model):
    product = models.ForeignKey(
        Product,
        to_field="code",
        on_delete=models.DO_NOTHING,
        related_name='pricecatalogs',
        db_constraint=False,   # ⭐ KEY LINE
        null=True, 
        blank=True, 
    )

    sequence_id = models.PositiveIntegerField()
    code = models.CharField(max_length=50)
    customer_group = models.CharField(max_length=100)
    
    mesh_size_start = models.CharField(max_length=5)
    mesh_size_end = models.CharField(max_length=5)
    price = models.DecimalField(max_digits=10, decimal_places=2)

    is_active = models.BooleanField(default=True)
    note = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.code}-{self.customer_group}"
    
    
class CustomerPriceCatalog(models.Model):
    customer = models.ForeignKey(
         Parties,
         to_field='code',
         on_delete=models.DO_NOTHING,
         related_name='customer_items',
         db_constraint=False,
     )

    price_catalog =  models.ForeignKey(
         PriceCatalog,
         #to_field="id",
         on_delete=models.DO_NOTHING,
         related_name='price_catalog_items',
         db_constraint=False,
     )
    price_code  = models.TextField(blank=True, null=True)

    gst_included = models.BooleanField(default=False)
    colour_extra_price = models.FloatField(default=0)
    small_mesh_size_extra_price = models.FloatField(default=0)
    remark = models.TextField(blank=True, null=True)
      
    def __str__(self):
        # return f"{self.customer}-{self.price_catalog}"
        try:
            print(self.price_code)
            price_catalog_object = PriceCatalog.objects.filter(code=self.price_code).first()
            #return f"{self.customer} - {self.price_catalog}"
            return f"{self.customer} - {price_catalog_object.code}-{price_catalog_object.customer_group}"
        except Exception:
            return f"CustomerPriceCatalog(id={self.id})"

class CompanySettings(models.Model):
    # Ensure only one row exists
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)

    # Invoice running number
    current_invoice_number = models.PositiveIntegerField(default=1)
    invoice_prefix = models.CharField(max_length=20, default="INV")

    # GST values
    igst = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=5, decimal_places=2, default=0)

    finance_year = models.CharField(max_length=20, default=current_indian_financial_year)

    # Company information
    company_title = models.CharField(max_length=255)
    company_address = models.TextField()
    company_gst = models.CharField(max_length=50, blank=True, null=True)
    company_pincode = models.CharField(max_length=10, blank=True, null=True)
    company_state = models.CharField(max_length=50, blank=True, null=True)
    company_state_code = models.CharField(max_length=50, blank=True, null=True)


    # Optional: contact info
    company_phone = models.CharField(max_length=50, blank=True, null=True)
    company_email = models.EmailField(blank=True, null=True)

    # bank account
    bank_account_name  = models.CharField(max_length=50, blank=True, null=True)
    bank_name  = models.CharField(max_length=25, blank=True, null=True)
    bank_account_number = models.CharField(max_length=50, blank=True, null=True)
    bank_branch = models.CharField(max_length=50, blank=True, null=True)
    bank_ifsc  = models.CharField(max_length=50, blank=True, null=True)

    # Fishnet settings
    default_bag_weight = models.DecimalField(max_digits=10, decimal_places=2, default=0, blank=True)

    # -------- Login / branding configuration --------
    company_logo = models.ImageField(
        upload_to="company/logo",
        blank=True,
        null=True,
        help_text="Company logo shown on the login screen and branding.",
    )
    login_welcome_message = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        default="Welcome back",
        help_text="Primary welcome text shown on the login screen.",
    )
    login_company_name = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="Application / company name shown on the login screen. Defaults to Company Name.",
    )
    login_instructions = models.TextField(
        blank=True,
        null=True,
        default="Please sign in with your assigned username and password to continue.",
        help_text="Instructional text displayed on the login screen.",
    )
    login_footer_text = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="Optional footer text (e.g. copyright) on the login screen.",
    )

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Company Settings"

    class Meta:
        verbose_name = "Company Setting"
        verbose_name_plural = "Company Settings"

    @property
    def display_logo_url(self):
        """Return the configured logo URL, falling back to the default static logo."""
        if self.company_logo and hasattr(self.company_logo, "url") and self.company_logo.name:
            try:
                return self.company_logo.url
            except Exception:
                return "/static/images/marania_eagle_logo.png"
        return "/static/images/marania_eagle_logo.png"

    @property
    def display_login_company_name(self):
        return self.login_company_name or self.company_title or "Marania"
    

class PriceListConfiguration(models.Model):
    price_list_key = models.AutoField(primary_key=True)
    product = models.ForeignKey(
        Product,
        to_field="code",
        on_delete=models.DO_NOTHING,
        related_name='price_list_configs',
        db_constraint=False,
        null=True,
        blank=True,
    )
    product_code = models.CharField(max_length=50, blank=True, null=True)
    twine_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    gst_included = models.BooleanField(default=False)
    colour_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2, default=10)
    additional_cost_starting_depth_md = models.PositiveIntegerField(default=50)
    small_mesh_depth_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2, default=10)
    processing_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    additional_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    machine_number = models.CharField(max_length=50, blank=True, null=True)
    mesh_depth = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    daily_profit_values = models.TextField(default='[]')
    mesh_size_ranges = models.TextField(default='[]')
    price_overrides = models.TextField(default='{}', blank=True)
    mesh_label_overrides = models.TextField(default='{}', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.product_code or 'N/A'} - Config #{self.price_list_key}"


###################################################
 # TODO - List 
 # 1.    CustomerPriceCatalog - price_catalog may need to be removed. 
    

class Configuration(models.Model):
    name = models.CharField(max_length=100, unique=True, null=False, blank=False)
    value = models.CharField(max_length=255, null=True, blank=True)
    category = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name}: {self.value}"
    
    

class Invoice(models.Model):
    invoice_date = models.DateField(null=True, blank=True, default=date.today)
    invoice_number = models.CharField(max_length=50, unique=True, null=True)
    
    customer_code = models.CharField(max_length=50, unique=False, null=True)
    customer_name = models.CharField(max_length=100, null=True)
    customer_gst = models.CharField(max_length=20, null=True, blank=True)
    customer_address = models.TextField(null=True, blank=True)
    customer_contact = models.CharField(max_length=30, null=True, blank=True)
    customer_email = models.EmailField(null=True, blank=True)

    ship_to_customer_code = models.CharField(max_length=50, unique=False, null=True)
    ship_to_customer_name = models.CharField(max_length=100, null=True)
    ship_to_customer_gst = models.CharField(max_length=20, null=True, blank=True)
    ship_to_customer_address = models.TextField(null=True, blank=True)
    ship_to_customer_contact = models.CharField(max_length=30, null=True, blank=True)
    ship_to_customer_email = models.EmailField(null=True, blank=True)

    dispatched_through = models.CharField(max_length=100, null=True, blank=True)
    destination = models.CharField(max_length=200, null=True, blank=True)
    vehicle_name_number = models.CharField(max_length=100, null=True, blank=True)
    transporter_gst = models.CharField(max_length=100, null=True, blank=True)
    company_transportation = models.ForeignKey(
        'TransportationDetails', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', db_constraint=False,
    )
    main_transportation = models.ForeignKey(
        'TransportationDetails', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', db_constraint=False,
    )
    local_transportation = models.ForeignKey(
        'TransportationDetails', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', db_constraint=False,
    )
    from_pincode = models.CharField(max_length=10, null=True, blank=True)
    to_pincode = models.CharField(max_length=10, null=True, blank=True)
    transport_distance_km = models.IntegerField(null=True, blank=True, default=0)
    transport_mode = models.CharField(max_length=2, null=True, blank=True, default='1')
    vehicle_type = models.CharField(max_length=2, null=True, blank=True, default='R')
    
    quantity_total  = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True, default=Decimal('0.00'))
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    cgst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    sgst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    igst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    round_off = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    gross_total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    no_of_bags = models.IntegerField(null=True, blank=True)
    payment_status = models.CharField(max_length=20,
        choices=[
            ('Pending', 'Pending'),
            ('Partial', 'Partial'),
            ('Paid', 'Paid'),
            ('WrittenOff', 'Written Off'),
            ('Cancelled', 'Cancelled'),
        ],
        default='Pending')
    remark = models.CharField(max_length=1024, null=True, blank=True,default="")

    def __str__(self):
        return f"{self.invoice_number}-{self.invoice_date}-{self.customer_name}"

class InvoiceItem(models.Model):
    invoice = models.ForeignKey(
        Invoice,
        related_name='items',      # allows invoice.items.all()
        on_delete=models.CASCADE,  # deletes items if invoice is deleted
        to_field='invoice_number'  # optional: link by invoice_number instead of id
    )
    item_spec = models.CharField(max_length=200, blank=True, null=True)
    item_code = models.CharField(max_length=50, blank=True, null=True)
    item_description = models.CharField(max_length=200, blank=True, null=True)
    item_mesh_size = models.CharField(max_length=20, blank=True, null=True)
    item_mesh_depth = models.CharField(max_length=20, blank=True, null=True)
    item_quantity = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    item_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    item_colour = models.CharField(max_length=100, blank=True, null=True)
    item_hsn_code = models.CharField(max_length=10, blank=True, null=True)

    #derived values
    item_gst_amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    item_total_with_gst = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    
    def __str__(self):
        return f"{self.invoice.invoice_number or ''}({self.invoice.invoice_date})-{self.invoice.customer_name or ''} -{self.item_description or ''} - {self.item_quantity or ''}"
class Order(models.Model):
    QUANTITY_UNIT_CHOICES = [
        ('KG', 'KG'),
        ('Bag', 'Bag'),
    ]

    STATUS_CHOICES = [
        ('Ordered', 'Ordered'),
        ('ProductionQueue', 'P.Queue'),
        ('InProduction', 'In Prod'),
        ('ProductionCompleted', 'P.Completed'),
        ('Completed', 'Completed'),
        ('Cancelled', 'Cancelled'),
        ('OnHold', 'On Hold'),
        ('Rejected', 'Rejected'),
    ]

    order_key = models.AutoField(primary_key=True)
    order_sequence = models.IntegerField(default=0)
    order_number = models.CharField(max_length=100)
    order_date = models.DateField()
    twine = models.CharField(max_length=255, blank=True, null=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    quantity_unit = models.CharField(max_length=10, choices=QUANTITY_UNIT_CHOICES, default='Bag')
    customer = models.CharField(max_length=255)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    is_gst_included = models.BooleanField(default=False)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='Ordered')
    last_status_date = models.DateField(blank=True, null=True)
    order_instructions = models.TextField(blank=True, null=True)
    comments = models.TextField(blank=True, null=True)
    prod_spec = models.CharField(max_length=255, blank=True, null=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    profit_loss = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    twine_price_overrides = models.TextField(blank=True, null=True, help_text="JSON {material_code: price_per_kg_incl_gst} for manual P&L overrides")
    cost_rate_overrides = models.TextField(blank=True, null=True, help_text="JSON {processing,colour,packing,transport} per-kg rates for manual P&L overrides")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.order_number} - {self.customer} - {self.order_date}"

    class Meta:
        ordering = ['-order_date', '-order_sequence']


class OrderSpecification(models.Model):
    order = models.ForeignKey(Order, to_field= "order_key",on_delete=models.CASCADE, related_name='specifications', null=True, blank=True)
    mesh_size = models.IntegerField(blank=True, null=True)
    mesh_depth = models.CharField(max_length=50, blank=True, null=True)
    salvage = models.CharField(max_length=255, blank=True, null=True)
    piece_weight = models.CharField(max_length=50, blank=True, null=True)
    colour = models.CharField(max_length=50, default='White')
    no_of_pcs = models.IntegerField(blank=True, null=True)

    def __str__(self):
        if self.order_id:
            return f"Spec for {self.order.order_number}"
        return f"Spec #{self.pk}"


class Purchase(models.Model):
    UNIT_CHOICES = [
        ('number', 'Number'),
        ('meter', 'Meter'),
        ('KG', 'KG'),
    ]
    PAYMENT_STATUS_CHOICES = [
        ('PENDING', 'PENDING'),
        ('PARTIALLY_PAID', 'PARTIALLY PAID'),
        ('PAID', 'PAID'),
    ]

    purchase_key = models.AutoField(primary_key=True)
    invoice_no = models.CharField(max_length=100, blank=True, null=True)
    delivery_date = models.DateField(blank=True, null=True)
    payment_due_date = models.DateField(blank=True, null=True)
    payment_date = models.DateField(blank=True, null=True)
    vendor = models.CharField(max_length=255)
    is_twine = models.BooleanField(default=True)
    material = models.CharField(max_length=255, blank=True, null=True)
    material_code = models.CharField(max_length=50, blank=True, null=True)
    order_description = models.TextField(blank=True, null=True)
    quantity_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    unit = models.CharField(max_length=10, choices=UNIT_CHOICES, default='KG')
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    gst_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    gst_amount = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='PENDING')
    balance = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    comments = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.invoice_no or 'N/A'} - {self.vendor}"

    class Meta:
        ordering = ['-delivery_date', '-purchase_key']


class ProfitLoss(models.Model):
    pl_key = models.AutoField(primary_key=True)
    month = models.IntegerField(choices=[(i, i) for i in range(1, 13)], null=True, blank=True)
    year = models.IntegerField(null=True, blank=True)
    sales_revenue = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    other_income = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    salary_expense = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    purchase_expense = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    other_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    inhouse_material_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    material_sales_profit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_income = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_expenses = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    profit_loss_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    profit_loss_status = models.CharField(max_length=20, default='NO PROFIT / NO LOSS')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        # In-House Material Value is informational only and is not used in totals/profit
        self.total_income = self.sales_revenue + self.other_income
        self.total_expenses = (
            self.salary_expense
            + self.purchase_expense
            + self.other_expenses
        )
        self.profit_loss_amount = self.total_income - self.total_expenses
        if self.profit_loss_amount > 0:
            self.profit_loss_status = 'PROFIT'
        elif self.profit_loss_amount < 0:
            self.profit_loss_status = 'LOSS'
        else:
            self.profit_loss_status = 'NO PROFIT / NO LOSS'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Profit/Loss - {self.month}/{self.year}"

    @property
    def month_year(self):
        return f"{self.year}-{self.month:02d}" if (self.year and self.month) else ""

    class Meta:
        ordering = ['-year', '-month', '-pl_key']
        unique_together = [('month', 'year')]


class TwineInventory(models.Model):
    ti_key = models.AutoField(primary_key=True)
    month = models.IntegerField(choices=[(i, i) for i in range(1, 13)], null=True, blank=True)
    year = models.IntegerField(null=True, blank=True)
    twine = models.CharField(max_length=255, null=True, blank=True)
    opening_stock = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    stock_in = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sales_out = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    waste_used = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    daily_usage = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    usage_basis = models.CharField(max_length=50, default='Average')
    days_left = models.IntegerField(null=True, blank=True)
    est_stock_out_date = models.DateField(null=True, blank=True)
    remark = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        # Calculate balance: Opening Stock + Stock In - Sales Out - Waste Used
        self.balance = self.opening_stock + self.stock_in - self.sales_out - self.waste_used
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Twine Inventory - {self.twine} ({self.month}/{self.year})"

    @property
    def month_year(self):
        return f"{self.year}-{self.month:02d}" if (self.year and self.month) else ""

    class Meta:
        ordering = ['-year', '-month', '-ti_key']


class ExcelSheet(models.Model):
    name = models.CharField(max_length=100)
    data = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Sales(models.Model):
    PAYMENT_STATUS_CHOICES = [
        ('PAID', 'PAID'),
        ('PARTIALLY_PAID', 'PARTIALLY PAID'),
        ('PENDING', 'PENDING'),
        ('NO_PAYMENT', 'NO PAYMENT'),
        ('ON_HOLD_STOCK', 'ON HOLD(Item On Stock)'),
        ('ON_HOLD_PROCESSING', 'ON HOLD(PROCESSING)'),
    ]

    sales_key = models.AutoField(primary_key=True)
    sales_sequence = models.IntegerField(default=0)
    order_no = models.CharField(max_length=100)
    invoice_no = models.CharField(max_length=100, blank=True, null=True)
    sales_entry_date = models.DateField(default=date.today)
    customer = models.CharField(max_length=255)
    twine = models.CharField(max_length=255, blank=True, null=True)
    speification = models.CharField(max_length=255, blank=True, null=True)
    prod_spec = models.CharField(max_length=255, blank=True, null=True)
    colour = models.CharField(max_length=50, default='White')
    piece_weight = models.CharField(max_length=50, blank=True, null=True)
    piece_count = models.IntegerField(blank=True, null=True)
    initial_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    processed_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    delivery_date = models.DateField(blank=True, null=True)
    status = models.CharField(max_length=30, choices=PAYMENT_STATUS_CHOICES, default='PENDING')
    payment_date = models.DateField(blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    profit_loss = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    twine_price_overrides = models.TextField(blank=True, null=True, help_text="JSON {material_code: price_per_kg_incl_gst} for manual P&L overrides")
    cost_rate_overrides = models.TextField(blank=True, null=True, help_text="JSON {processing,colour,packing,transport} per-kg rates for manual P&L overrides")
    raw_material_weight_mode = models.CharField(max_length=10, default='init', blank=True, null=True, help_text="Weight basis for Actual Raw Material Cost: init or proc")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.order_no} - {self.customer} - {self.sales_entry_date}"

    class Meta:
        ordering = ['-sales_entry_date', '-sales_sequence']


class PaymentReceipt(models.Model):
    PAYMENT_MODE_CHOICES = [
        ('Cash', 'Cash'), ('Bank', 'Bank'),
        ('Cheque', 'Cheque'), ('UPI', 'UPI'),
    ]
    ALLOCATION_STATUS_CHOICES = [
        ('Unallocated', 'Unallocated'),
        ('Partially Allocated', 'Partially Allocated'),
        ('Fully Allocated', 'Fully Allocated'),
    ]
    payment_id = models.AutoField(primary_key=True)
    receipt_no = models.CharField(max_length=50, unique=True)
    customer = models.ForeignKey(
        Parties, to_field='code', on_delete=models.DO_NOTHING,
        related_name='payment_receipts', db_constraint=False)
    payment_date = models.DateField()
    total_received = models.DecimalField(max_digits=18, decimal_places=2)
    payment_mode = models.CharField(max_length=20, choices=PAYMENT_MODE_CHOICES)
    reference_no = models.CharField(max_length=100, blank=True, null=True)
    transaction_type = models.CharField(max_length=20,
        choices=[
            ('Payment', 'Payment'),
            ('Adjustment(Cr)', 'Adjustment(Cr)'),
            ('Adjustment(Dr)', 'Adjustment(Dr)'),
        ],
        default='Payment')
    allocation_status = models.CharField(
        max_length=20, choices=ALLOCATION_STATUS_CHOICES, default='Unallocated')
    remarks = models.TextField(blank=True, null=True)
    display_comment = models.CharField(max_length=500, blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.receipt_no} - {self.customer} - {self.payment_date}"

    class Meta:
        ordering = ['-payment_date']


class PaymentAllocation(models.Model):
    allocation_id = models.AutoField(primary_key=True)
    payment = models.ForeignKey(
        PaymentReceipt, on_delete=models.CASCADE,
        related_name='allocations', db_constraint=False)
    invoice = models.ForeignKey(
        Invoice, on_delete=models.DO_NOTHING,
        related_name='payment_allocations', db_constraint=False,
        to_field='invoice_number', null=True, blank=True)
    expense = models.ForeignKey(
        'Expense', on_delete=models.DO_NOTHING,
        related_name='payment_allocations', db_constraint=False,
        null=True, blank=True)
    opening_balance = models.ForeignKey(
        'OpeningBalance', on_delete=models.DO_NOTHING,
        related_name='payment_allocations', db_constraint=False,
        null=True, blank=True)
    settlement_invoice = models.ForeignKey(
        'SettlementInvoice', on_delete=models.DO_NOTHING,
        related_name='payment_allocations', db_constraint=False,
        null=True, blank=True)
    allocated_amount = models.DecimalField(max_digits=18, decimal_places=2)
    allocation_date = models.DateField()
    remarks = models.TextField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        if self.invoice:
            target = self.invoice.invoice_number
        elif self.expense:
            target = f"EXP-{self.expense.expense_id}"
        elif self.opening_balance:
            target = self.opening_balance.ob_number or f"OBAL-{self.opening_balance.opening_balance_id}"
        else:
            target = "?"
        return f"Alloc {self.allocation_id} - {self.payment.receipt_no} - {target}"

    class Meta:
        ordering = ['-allocation_date']


class OpeningBalance(models.Model):
    STATUS_CHOICES = [
        ('Draft', 'Draft'), ('Posted', 'Posted'), ('Cancelled', 'Cancelled'),
    ]
    BALANCE_TYPE_CHOICES = [
        ('Debit', 'Debit'),
        ('Credit', 'Credit'),
    ]
    opening_balance_id = models.AutoField(primary_key=True)
    ob_number = models.CharField(max_length=50, blank=True, null=True)
    opening_date = models.DateField()
    customer = models.ForeignKey(
        Parties, to_field='code', on_delete=models.DO_NOTHING,
        related_name='opening_balances', db_constraint=False,
        null=True, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    balance_type = models.CharField(max_length=10, choices=BALANCE_TYPE_CHOICES, default='Debit')
    reference_no = models.CharField(max_length=100, blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    display_comment = models.CharField(max_length=500, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Draft')
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.ob_number or f"OB-{self.opening_balance_id}"

    class Meta:
        ordering = ['-opening_date']


class Expense(models.Model):
    CATEGORY_CHOICES = [
        ('Employee Salary', 'Employee Salary'),
        ('Mechanic Salary', 'Mechanic Salary'),
        ('Miscellaneous', 'Miscellaneous'),
        ('Electricity', 'Electricity'),
        ('Spare Parts', 'Spare Parts'),
        ('Transportation', 'Transportation'),
        ('Net Processing', 'Net Processing'),
    ]
    PAYMENT_METHOD_CHOICES = [
        ('Cash', 'Cash'),
        ('Bank Transfer', 'Bank Transfer'),
        ('Other', 'Other'),
    ]
    PAYMENT_STATUS_CHOICES = [
        ('Paid', 'Paid'),
        ('Pending', 'Pending'),
        ('Partially Paid', 'Partially Paid'),
    ]
    BILL_TO_CHOICES = [
        ('Customer', 'Customer'),
        ('Company', 'Company'),
    ]

    expense_id = models.AutoField(primary_key=True)
    expense_date = models.DateField()
    expense_category = models.CharField(max_length=50, choices=CATEGORY_CHOICES)
    expense_amount = models.DecimalField(max_digits=18, decimal_places=2)
    description = models.TextField(blank=True, null=True)
    display_comment = models.CharField(max_length=500, blank=True, null=True)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='Cash')
    vendor = models.CharField(max_length=200, blank=True, null=True)
    amount_paid = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    balance_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='Pending')
    bill_to = models.CharField(max_length=20, choices=BILL_TO_CHOICES, default='Company')
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.expense_date} - {self.expense_category} - {self.expense_amount}"

    class Meta:
        ordering = ['-expense_date']


class MaterialConversionRatio(models.Model):
    material_code = models.CharField(max_length=50, unique=True)
    base_conversion_ratio = models.DecimalField(max_digits=20, decimal_places=10, default=0)
    multiplier = models.DecimalField(max_digits=20, decimal_places=10, default=1)
    conversion_ratio = models.DecimalField(max_digits=20, decimal_places=10)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.conversion_ratio = self.base_conversion_ratio * self.multiplier
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.material_code} - {self.conversion_ratio}"

    class Meta:
        ordering = ['material_code']


class ProcessingCost(models.Model):
    material_code = models.CharField(max_length=50, unique=True)
    processing_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    color_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    small_depth_size_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    small_depth_starting_depth = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.material_code}"

    class Meta:
        ordering = ['material_code']


class MachineOperationalCost(models.Model):
    machine_number = models.CharField(max_length=50, unique=True)
    number_of_shuttles = models.IntegerField()
    running_product_code = models.CharField(max_length=50, blank=True, null=True)
    operator_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    bobbin_winder_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    mending_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    mechanic_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    electricity_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    maintenance_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    miscellaneous_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2)
    knots_capacity_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Machine {self.machine_number}"

    class Meta:
        ordering = ['machine_number']


class AdditionalCost(models.Model):
    id = models.AutoField(primary_key=True)
    transportation_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    packing_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2)
    waste_percentage = models.DecimalField(max_digits=10, decimal_places=2, default=2)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Additional Cost - {self.id}"

    class Meta:
        verbose_name = "Additional Cost"
        verbose_name_plural = "Additional Costs"


class ExtraMeshConfig(models.Model):
    mm_max = models.DecimalField(max_digits=10, decimal_places=2, unique=True, help_text="Upper bound of MM range")
    extra_mesh = models.DecimalField(max_digits=10, decimal_places=2, help_text="Extra Mesh value for this range")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"MM ≤ {self.mm_max} → Extra Mesh = {self.extra_mesh}"

    class Meta:
        ordering = ['mm_max']
        verbose_name = "Extra Mesh Configuration"
        verbose_name_plural = "Extra Mesh Configurations"


class PriceListColourConfiguration(models.Model):
    product = models.OneToOneField(
        Product,
        to_field='code',
        on_delete=models.CASCADE,
        related_name='price_list_colours',
        db_constraint=False,
    )
    base_colour = models.CharField(
        max_length=50,
        help_text="Base colour name, e.g. Green, Blue, Orange"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Price List Colour Configuration"
        verbose_name_plural = "Price List Colour Configurations"

    def __str__(self):
        return f"{self.product.code} -> {self.base_colour}"


class AdHocColourConfiguration(models.Model):
    adhoc_key = models.AutoField(primary_key=True)
    base_colour = models.CharField(
        max_length=50,
        help_text="Base colour name, e.g. Green, Blue, Orange"
    )
    label = models.CharField(max_length=100, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Ad-hoc Colour Configuration"
        verbose_name_plural = "Ad-hoc Colour Configurations"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.base_colour} - {self.label}"


class TargetProfitConfiguration(models.Model):
    product = models.ForeignKey(
        Product,
        to_field='code',
        on_delete=models.CASCADE,
        related_name='target_profits',
        db_constraint=False,
    )
    profit_mapping_label = models.CharField(
        max_length=50,
        help_text="Free-form label for the target level, e.g. Minimum, Standard, Premium"
    )
    profit_per_day = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        help_text="Target profit per day for this product and label"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('product', 'profit_mapping_label')
        ordering = ['product__code', 'profit_mapping_label']
        verbose_name = "Target Profit Configuration"
        verbose_name_plural = "Target Profit Configurations"

    def __str__(self):
        return f"{self.product.code} - {self.profit_mapping_label}: {self.profit_per_day}"


class Production(models.Model):
    production_key = models.AutoField(primary_key=True)
    production_date = models.DateField(default='today')
    order = models.ForeignKey(Order, to_field='order_key', on_delete=models.SET_NULL, null=True, blank=True, related_name='productions')
    customer = models.CharField(max_length=255)
    specification = models.CharField(max_length=255, blank=True, null=True)
    reference = models.CharField(max_length=100, blank=True, null=True)
    extra_mesh = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    mm = models.CharField(max_length=50, blank=True, null=True)
    md = models.CharField(max_length=50, blank=True, null=True)
    product = models.CharField(max_length=100, blank=True, null=True)
    sel = models.CharField(max_length=50, blank=True, null=True)
    pw = models.CharField(max_length=50, blank=True, null=True)
    required_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    est_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    quantity_unit = models.CharField(max_length=20, default='KG')
    machine = models.CharField(max_length=50, blank=True, null=True)
    knots_capacity_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_meshes = models.IntegerField(blank=True, null=True)
    addl_net_twine = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_twine = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_daily_output = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    required_days = models.DecimalField(max_digits=10, decimal_places=3, blank=True, null=True)
    conversion_factor = models.DecimalField(max_digits=20, decimal_places=10, blank=True, null=True)
    calculated_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    calculated_cost = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Production #{self.production_key} - {self.customer}"

    class Meta:
        ordering = ['-production_date', '-production_key']


class ProductionTracker(models.Model):
    pt_key = models.AutoField(primary_key=True)
    entry_date = models.DateField(default='today')
    product = models.CharField(max_length=100, blank=True, null=True)
    system_spec = models.CharField(max_length=255, blank=True, null=True)
    mm = models.CharField(max_length=50, blank=True, null=True)
    machine = models.CharField(max_length=50, blank=True, null=True)
    knots_capacity_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_meshes = models.IntegerField(blank=True, null=True)
    addl_net_twine = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_twine = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    quantity_unit = models.CharField(max_length=20, default='KG')
    daily_output = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    required_days = models.DecimalField(max_digits=10, decimal_places=3, blank=True, null=True)
    twine_detail = models.TextField(blank=True, null=True)   # JSON e.g. {"16Fida": "600", "N6": "10"}
    twine_weight = models.TextField(blank=True, null=True)   # JSON e.g. {"16Fida": "50", "N6": "5"}
    twine_rows = models.TextField(blank=True, null=True)     # raw NET/SEL twine rows (JSON) for reload
    start_size = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    increment_by = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    size_count = models.IntegerField(blank=True, null=True)
    user_spec = models.CharField(max_length=100, blank=True, null=True)
    extra_mesh = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.product}-{self.mm}-PT #{self.pt_key}"

    class Meta:
        ordering = ['-entry_date', '-pt_key']


class ProfitAnalytics(models.Model):
    profit_key = models.AutoField(primary_key=True)
    production = models.ForeignKey(Production, to_field='production_key', on_delete=models.SET_NULL, null=True, blank=True, related_name='profit_analytics')
    profit_date = models.DateField(default='today')
    customer = models.CharField(max_length=255, blank=True, null=True)
    specification = models.CharField(max_length=255, blank=True, null=True)
    product = models.CharField(max_length=100, blank=True, null=True)
    machine = models.CharField(max_length=50, blank=True, null=True)
    est_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_daily_output = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    required_days = models.DecimalField(max_digits=10, decimal_places=3, blank=True, null=True)

    # Cost components
    machine_operational_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    machine_operational_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    processing_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    processing_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    color_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    color_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    small_depth_size_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    small_size_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    additional_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    additional_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    raw_material_cost = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    raw_twine_data = models.TextField(blank=True, null=True)
    total_cost = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)

    # Revenue & Profit
    sale_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_revenue = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_profit = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    profit_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    profit_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    profit_margin_pct = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)

    remarks = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Profit #{self.profit_key} - {self.customer} - {self.product}"

    class Meta:
        ordering = ['-profit_date', '-profit_key']


class ProfitAnalysis(models.Model):
    """Enhanced Profit Analytics - analysis driven by a Production Tracker entry,
    starting from a collapsible twine material price sheet (editable prices that
    feed the raw material / profit calculation below)."""
    analysis_key = models.AutoField(primary_key=True)
    tracker = models.ForeignKey(ProductionTracker, to_field='pt_key', on_delete=models.SET_NULL, null=True, blank=True, related_name='profit_analyses')
    analysis_date = models.DateField(default='today')

    # Section 1 - Twine material prices used for the analysis
    # JSON map: {"<material code>": "<price per kg>"} (amended prices, fall back to configured latest)
    twine_prices = models.TextField(blank=True, null=True)

    # Section 2 - Product tracker detail
    user_spec = models.CharField(max_length=100, blank=True, null=True)
    product = models.CharField(max_length=100, blank=True, null=True)
    mm = models.CharField(max_length=50, blank=True, null=True)
    system_spec = models.CharField(max_length=255, blank=True, null=True)
    machine = models.CharField(max_length=50, blank=True, null=True)
    est_weight = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_daily_output = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    required_days = models.DecimalField(max_digits=10, decimal_places=3, blank=True, null=True)

    # Section 3 - Raw material
    raw_material_cost = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    raw_twine_data = models.TextField(blank=True, null=True)

    # Target Profit tiers (configured + amended) for the selected product
    # JSON list: [{"label": "...", "profit_per_day": "...", "selling_price": "...", "profit_per_kg": "..."}]
    target_profit_data = models.TextField(blank=True, null=True)

    # Cost components
    machine_operational_cost_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    machine_operational_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    processing_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    processing_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    color_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    color_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    small_depth_size_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    small_size_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    additional_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    additional_total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_cost = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)

    # Revenue & Profit
    sale_price_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    total_revenue = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    total_profit = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    profit_per_kg = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    profit_per_day = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    profit_margin_pct = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)

    remarks = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Analysis #{self.analysis_key} - {self.user_spec} - {self.product}"

    class Meta:
        ordering = ['-analysis_date', '-analysis_key']


class PieceWeightAnalyser(models.Model):
    pwa_key = models.AutoField(primary_key=True)
    product = models.CharField(max_length=100, blank=True, null=True)
    customer = models.CharField(max_length=255, blank=True, null=True)
    specification = models.CharField(max_length=255, blank=True, null=True)
    mm = models.CharField(max_length=50, blank=True, null=True)
    md = models.CharField(max_length=50, blank=True, null=True)
    sel = models.CharField(max_length=50, blank=True, null=True)
    pw = models.CharField(max_length=50, blank=True, null=True)
    quantity = models.CharField(max_length=50, blank=True, null=True)
    unit = models.CharField(max_length=20, default='KG')
    addl_mesh_size = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    groups_data = models.TextField(blank=True, null=True)
    exp_piece_weight = models.DecimalField(max_digits=10, decimal_places=4, blank=True, null=True)
    multiplier = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    knot_count = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True)
    total_pcs = models.IntegerField(blank=True, null=True)
    all_pcs_weight = models.DecimalField(max_digits=15, decimal_places=4, blank=True, null=True)
    all_specs = models.JSONField(blank=True, null=True)
    order_date = models.CharField(max_length=50, blank=True, null=True)
    order_number = models.CharField(max_length=100, blank=True, null=True)
    order_key = models.IntegerField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"PWA #{self.pwa_key} - {self.customer} - {self.product}"

    class Meta:
        ordering = ['-created_at', '-pwa_key']


class SettlementInvoice(models.Model):
    STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Paid', 'Paid'),
        ('Partially Paid', 'Partially Paid'),
        ('Cancelled', 'Cancelled'),
    ]

    settlement_id = models.AutoField(primary_key=True)
    settlement_invoice_number = models.CharField(max_length=50, unique=True)
    settlement_date = models.DateField()
    customer = models.ForeignKey(
        'Parties', to_field='code', on_delete=models.DO_NOTHING,
        related_name='settlement_invoices', db_constraint=False,
        null=True, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    description = models.TextField(blank=True, null=True)
    display_comment = models.CharField(max_length=255, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Pending')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.settlement_invoice_number} - {self.customer} - {self.amount}"

    class Meta:
        ordering = ['-settlement_date', '-settlement_id']


###############################################################
# == Login & User Management Module ==
###############################################################


class ApplicationModule(models.Model):
    """A discrete application module that can be permitted to users/categories.

    This is the extensible registry for module-level access control. New modules
    can be added here (or seeded) without schema/major architectural changes.
    """

    key = models.CharField(
        max_length=100, unique=True,
        help_text="Unique identifier, e.g. 'transaction_orders'.",
    )
    label = models.CharField(max_length=100, help_text="Human-readable name, e.g. 'Orders'.")
    url_prefix = models.CharField(
        max_length=200, blank=True, null=True,
        help_text="URL prefix (e.g. '/orders') that gates access to this module.",
    )
    icon_name = models.CharField(max_length=50, blank=True, null=True, help_text="Feather icon name.")
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.label

    class Meta:
        ordering = ["sort_order", "label"]


class UserCategory(models.Model):
    """A configurable user role/category with predefined module access."""

    name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True, null=True)
    modules = models.ManyToManyField(
        ApplicationModule,
        blank=True,
        related_name="categories",
        help_text="Modules this category can access by default.",
    )
    is_all_modules = models.BooleanField(
        default=False,
        help_text="Grant access to all current and future modules.",
    )
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]


class UserProfile(models.Model):
    """Profile linked 1-to-1 with Django's auth.User for user-management features."""

    STATUS_CHOICES = [
        ("Active", "Active"),
        ("Inactive", "Inactive"),
    ]

    user = models.OneToOneField(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="user_profile",
    )
    category = models.ForeignKey(
        UserCategory,
        on_delete=models.SET_NULL,
        related_name="profiles",
        null=True,
        blank=True,
    )
    modules = models.ManyToManyField(
        ApplicationModule,
        blank=True,
        related_name="profiles",
        help_text="Additional modules granted to this user (may supplement the category).",
    )
    # Decorative label; authoritative active flag lives on auth.User.is_active.
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="Active")
    full_name = models.CharField(max_length=255, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=50, blank=True, null=True)
    last_password_change = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.username

    def permitted_module_keys(self):
        """Union of category modules, explicit modules and the all-modules flag."""
        keys = set(self.modules.values_list("key", flat=True))
        if self.category:
            if self.category.is_all_modules:
                keys.update(ApplicationModule.objects.filter(is_active=True).values_list("key", flat=True))
            else:
                keys.update(self.category.modules.values_list("key", flat=True))
        return keys

    class Meta:
        ordering = ["user__username"]


class AuditLog(models.Model):
    """Audit trail for administrative and user-management actions."""

    ACTION_CHOICES = [
        ("CREATE", "Create"),
        ("UPDATE", "Update"),
        ("DELETE", "Delete"),
        ("DEACTIVATE", "Deactivate"),
        ("ACTIVATE", "Activate"),
        ("PASSWORD_RESET", "Password Reset"),
        ("PASSWORD_CHANGE", "Password Change"),
        ("LOGIN_FAIL", "Login Failed"),
        ("LOGIN", "Login"),
        ("LOGOUT", "Logout"),
        ("PERMISSION", "Permission Change"),
        ("OTHER", "Other"),
    ]

    performed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        related_name="audit_logs",
        null=True,
        blank=True,
    )
    action = models.CharField(max_length=30, choices=ACTION_CHOICES, default="OTHER")
    entity_type = models.CharField(max_length=100, blank=True, null=True)
    entity_id = models.CharField(max_length=100, blank=True, null=True)
    entity_label = models.CharField(max_length=255, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    detail = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} - {self.action} - {self.entity_label or self.entity_type}"

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Audit Log"
        verbose_name_plural = "Audit Logs"



# ============================================================
# E-Way Bill Module (gstinapi.in integration)
# ============================================================

class EwayBillConfig(models.Model):
    """Separate configuration/credentials for the E-Way Bill module.

    Secrets are stored encrypted (see ewaybill/crypto.py). The API key may
    alternatively come from the GSTINAPI_API_KEY environment variable.
    """
    MODE_CHOICES = [
        ('1', 'Road'), ('2', 'Rail'), ('3', 'Air'), ('4', 'Ship'),
        ('5', 'In Transit'), ('6', 'Metro Rail'),
    ]
    VEHICLE_TYPE_CHOICES = [('R', 'Regular'), ('O', 'Over Dimensional Cargo')]

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    enabled = models.BooleanField(default=False)
    test_mode = models.BooleanField(default=True)

    # Provider / API configuration (all endpoints configurable from Settings)
    provider = models.CharField(max_length=50, default='gstinapi')
    api_base_url = models.CharField(max_length=255, default='https://www.gstinapi.in')
    api_key_header = models.CharField(max_length=50, default='x-api-key')
    endpoint_credentials_test = models.CharField(max_length=200, default='/v1/ewaybill/credentials/test')
    endpoint_validate = models.CharField(max_length=200, default='/v1/ewaybill/validate')
    endpoint_generate = models.CharField(max_length=200, default='/v1/ewaybill')
    endpoint_lookup = models.CharField(max_length=200, default='/v1/ewaybill/lookup')
    endpoint_details = models.CharField(max_length=200, default='/v1/ewaybill/details')
    endpoint_pdf = models.CharField(max_length=200, default='/v1/ewaybill/pdf')
    endpoint_update_vehicle = models.CharField(max_length=200, default='/v1/ewaybill/update-vehicle')
    endpoint_cancel = models.CharField(max_length=200, default='/v1/ewaybill/cancel')
    endpoint_close = models.CharField(max_length=200, default='/v1/ewaybill/close')
    endpoint_extend_validity = models.CharField(max_length=200, default='/v1/ewaybill/extend-validity')

    # Credentials
    gstin = models.CharField(max_length=15, blank=True, null=True)
    portal_username_enc = models.TextField(blank=True, null=True)
    portal_password_enc = models.TextField(blank=True, null=True)
    api_key_enc = models.TextField(blank=True, null=True)

    # Payload / transport defaults (overridable on each Generate page)
    supply_type = models.CharField(max_length=2, default='O', help_text='NIC supplyType, e.g. O = Outward')
    sub_supply_type = models.IntegerField(default=1, help_text='NIC subSupplyType, e.g. 1 = Supply')
    doc_type = models.CharField(max_length=10, default='INV', help_text='NIC docType, e.g. INV = Tax Invoice')
    transaction_type = models.IntegerField(default=1, help_text='NIC transactionType, e.g. 1 = Regular')
    default_item_name = models.CharField(max_length=100, default='Goods', help_text='Product name sent when individual item list is skipped')
    default_include_item_list = models.BooleanField(default=False, help_text='Default state of Include individual item list checkbox')
    default_from_place = models.CharField(max_length=100, blank=True, null=True)
    default_to_place = models.CharField(max_length=100, blank=True, null=True)
    default_distance_km = models.IntegerField(default=0)
    default_vehicle_no = models.CharField(max_length=30, blank=True, null=True)
    default_transporter_id = models.CharField(max_length=20, blank=True, null=True)
    default_transporter_name = models.CharField(max_length=150, blank=True, null=True)
    default_transport_mode = models.CharField(max_length=2, choices=MODE_CHOICES, default='1')
    default_vehicle_type = models.CharField(max_length=2, choices=VEHICLE_TYPE_CHOICES, default='R')
    default_qty_unit = models.CharField(max_length=10, default='KGS')
    default_pdf_print_type = models.CharField(max_length=10, default='detailed')
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.CharField(max_length=150, blank=True, null=True)

    def __str__(self):
        return f"E-Way Bill Config ({self.gstin or 'not configured'})"


class EwayBill(models.Model):
    STATUS_CHOICES = [
        ('Generated', 'Generated'),
        ('Cancelled', 'Cancelled'),
        ('Closed', 'Closed'),
        ('Expired', 'Expired'),
        ('Failed', 'Failed'),
    ]
    invoice_number = models.CharField(max_length=50, db_index=True)
    ewaybill_no = models.CharField(max_length=20, unique=True, null=True, blank=True)
    ewaybill_date = models.CharField(max_length=50, blank=True, null=True)
    valid_upto = models.CharField(max_length=50, blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Generated')
    is_test_mode = models.BooleanField(default=True)
    doc_type = models.CharField(max_length=10, default='INV')
    doc_no = models.CharField(max_length=50, blank=True, null=True)
    doc_date = models.CharField(max_length=20, blank=True, null=True)
    gstin = models.CharField(max_length=15, blank=True, null=True)
    from_pincode = models.CharField(max_length=10, blank=True, null=True)
    to_pincode = models.CharField(max_length=10, blank=True, null=True)
    distance_km = models.IntegerField(null=True, blank=True)
    trans_mode = models.CharField(max_length=2, blank=True, null=True)
    vehicle_no = models.CharField(max_length=30, blank=True, null=True)
    vehicle_type = models.CharField(max_length=2, blank=True, null=True)
    transporter_id = models.CharField(max_length=20, blank=True, null=True)
    transporter_name = models.CharField(max_length=150, blank=True, null=True)
    qty_unit = models.CharField(max_length=10, blank=True, null=True)
    include_item_list = models.BooleanField(default=False)
    payload_json = models.TextField(blank=True, null=True)
    response_json = models.TextField(blank=True, null=True)
    last_error_code = models.CharField(max_length=100, blank=True, null=True)
    last_error_message = models.TextField(blank=True, null=True)
    created_by = models.CharField(max_length=150, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.invoice_number} - {self.ewaybill_no or self.status}"


class EwayBillLog(models.Model):
    action = models.CharField(max_length=40)
    invoice_number = models.CharField(max_length=50, blank=True, null=True)
    ewaybill_no = models.CharField(max_length=20, blank=True, null=True)
    success = models.BooleanField(default=False)
    status_code = models.IntegerField(null=True, blank=True)
    error_code = models.CharField(max_length=100, blank=True, null=True)
    message = models.TextField(blank=True, null=True)
    credits_remaining = models.IntegerField(null=True, blank=True)
    request_json = models.TextField(blank=True, null=True)
    response_json = models.TextField(blank=True, null=True)
    user = models.CharField(max_length=150, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.action} - {self.success} - {self.created_at:%Y-%m-%d %H:%M}"



class TransportationDetails(models.Model):
    """Independent master for transportation details (add/edit/view/delete)."""

    TRANSPORTATION_TYPE_CHOICES = [
        ('COMPANY', 'Company to Transporter'),
        ('MAIN', 'Main Transportation'),
        ('LOCAL', 'Transporter to Customer'),
    ]
    id = models.AutoField(primary_key=True)
    transportation_type = models.CharField(
        max_length=10,
        choices=TRANSPORTATION_TYPE_CHOICES,
        help_text='Transportation Type (mandatory)',
    )
    transporter_name = models.CharField(max_length=150, default='')
    transporter_gst = models.CharField(max_length=15, blank=True, null=True)
    delivery_place = models.CharField(max_length=255, blank=True, null=True)
    vehicle_type = models.CharField(max_length=50, blank=True, null=True)
    vehicle_number = models.CharField(max_length=20, blank=True, null=True)

    class Meta:
        ordering = ['id']

    def clean(self):
        from django.core.exceptions import ValidationError
        import re
        super().clean()
        if not self.transportation_type or self.transportation_type not in dict(self.TRANSPORTATION_TYPE_CHOICES):
            raise ValidationError({'transportation_type': 'Transportation Type is required.'})
        if not (self.transporter_name or '').strip():
            raise ValidationError({'transporter_name': 'Transporter Name is required.'})
        # if self.transporter_gst:
        #     gst = self.transporter_gst.strip().upper()
        #     self.transporter_gst = gst
        #     if gst and not re.match(r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$', gst):
        #         raise ValidationError({'transporter_gst': 'Invalid GSTIN format. Must be 15 characters (e.g. 22AAAAA0000A1Z5).'})

    def __str__(self):
        return f"{self.transporter_name} - {self.transportation_type} - {self.delivery_place or ''}"



class PartyTransportationDetail(models.Model):
    """Links a customer/party to one or more saved TransportationDetails records."""

    party = models.ForeignKey(
        Parties,
        to_field='code',
        on_delete=models.CASCADE,
        related_name='party_transportation_details',
        db_constraint=True,
    )
    transportation_detail = models.ForeignKey(
        TransportationDetails,
        on_delete=models.CASCADE,
        related_name='party_links',
    )
    is_default_transport = models.BooleanField(default=False)

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['party', 'transportation_detail'],
                name='uniq_party_transportation_detail',
            ),
        ]

    def __str__(self):
        return f"{self.party_id} - {self.transportation_detail} - default={self.is_default_transport}"


class BackupState(models.Model):
    """Tracks pending data changes and backup metadata for automatic backups."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    pending_changes = models.PositiveBigIntegerField(default=0)
    last_backup_at = models.DateTimeField(null=True, blank=True)
    last_backup_filename = models.CharField(max_length=500, blank=True, null=True)
    last_backup_by = models.CharField(max_length=150, blank=True, null=True)
    last_backup_type = models.CharField(max_length=20, default="manual")
    last_auto_backup_date = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"BackupState (pending={self.pending_changes})"


class BackupSettings(models.Model):
    """Configurable destination and filename formats for backups."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    backup_location = models.CharField(
        max_length=500,
        default="uploads",
        help_text="Absolute folder path, or a path relative to the project folder (e.g. uploads).",
    )
    json_filename_format = models.CharField(
        max_length=200,
        default="marania_backup_json_{timestamp}",
        help_text="Tokens: {timestamp}, {date}, {time}, {format}, {type}",
    )
    csv_filename_format = models.CharField(
        max_length=200,
        default="marania_backup_csv_{timestamp}",
        help_text="Tokens: {timestamp}, {date}, {time}, {format}, {type}",
    )
    timestamp_format = models.CharField(
        max_length=100,
        default="%Y%m%d_%H%M%S",
        help_text="Python strftime format used for {timestamp}.",
    )
    auto_backup_enabled = models.BooleanField(default=True)
    logout_prompt_enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.CharField(max_length=150, blank=True, null=True)

    def __str__(self):
        return f"BackupSettings ({self.backup_location})"
