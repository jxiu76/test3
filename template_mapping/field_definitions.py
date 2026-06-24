# Each entry: (field_name, human_label, default_cell_type)
# cell_type must be one of: text, date, currency, table

TEMPLATE_FIELDS = {
    "reimbursement": [
        ("requested_by",         "Requested By",           "text"),
        ("form_date",            "Form Date",               "date"),
        ("purpose",              "Purpose",                 "text"),
        ("project_name",         "Project Name",            "text"),
        ("prepared_by_name",     "Prepared By (Name)",      "text"),
        ("prepared_by_position", "Prepared By (Position)",  "text"),
        ("approved_by_name",     "Approved By",             "text"),
        ("receipt_date",         "Receipt Date",            "date"),
        ("category",             "Category",                "text"),
        ("shop",                 "Shop / Vendor",           "text"),
        ("reference",            "Reference No.",           "text"),
        ("amount",               "Amount",                  "currency"),
        ("budget_acct",          "Budget Account Code",     "text"),
        ("total_amount",         "Total Amount",            "currency"),
    ],
    "attendance": [
        ("employee_name",  "Employee Name",                     "text"),
        ("position",       "Position",                          "text"),
        ("period_start",   "Period Start",                      "date"),
        ("period_end",     "Period End",                        "date"),
        ("month_year",     "Month / Year",                      "text"),
        ("rows_start",     "Attendance Rows (first data cell)", "table"),
    ],
    "purchase_order": [
        ("po_number",     "PO Number",               "text"),
        ("po_date",       "PO Date",                 "date"),
        ("requested_by",  "Requested By",            "text"),
        ("supplier_name", "Supplier Name",           "text"),
        ("approved_by",   "Approved By",             "text"),
        ("rows_start",    "Item Rows (first cell)",  "table"),
    ],
}

CELL_TYPES = ["text", "date", "currency", "table"]
