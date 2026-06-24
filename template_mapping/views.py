import json

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from aipo_app.models import Project

from .field_definitions import CELL_TYPES, TEMPLATE_FIELDS
from .models import TemplateMapping
from .sheets import (
    fetch_sheet_preview,
    get_cell_value,
    get_credentials,
    get_sheet_tabs,
    parse_sheet_id,
)


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------

def mapping_list(request, project_id):
    project = get_object_or_404(Project, id=project_id)
    mappings = TemplateMapping.objects.filter(project=project)
    return render(request, "template_mapping/list.html", {
        "project": project,
        "mappings": mappings,
    })


# ---------------------------------------------------------------------------
# Create (two-step: paste URL → pick tab → save)
# ---------------------------------------------------------------------------

def mapping_create(request, project_id):
    project = get_object_or_404(Project, id=project_id)
    tabs = []
    error = None
    form_data = {}

    if request.method == "POST":
        step = request.POST.get("step", "fetch")
        name = request.POST.get("name", "").strip()
        template_type = request.POST.get("template_type", "")
        sheet_url = request.POST.get("sheet_url", "").strip()
        sheet_id = request.POST.get("sheet_id", "").strip()
        sheet_tab_name = request.POST.get("sheet_tab_name", "").strip()

        form_data = {
            "name": name,
            "template_type": template_type,
            "sheet_url": sheet_url,
            "sheet_id": sheet_id,
            "sheet_tab_name": sheet_tab_name,
        }

        if step == "fetch":
            # Step 1: parse sheet ID and fetch available tabs
            try:
                sheet_id = parse_sheet_id(sheet_url)
                form_data["sheet_id"] = sheet_id
                creds = get_credentials(request)
                tabs = get_sheet_tabs(sheet_id, creds)
            except Exception as exc:
                error = str(exc)

        elif step == "save":
            # Step 2: create the TemplateMapping record
            if not name or not template_type or not sheet_id or not sheet_tab_name:
                error = "All fields are required."
            else:
                mapping = TemplateMapping.objects.create(
                    project=project,
                    name=name,
                    template_type=template_type,
                    google_sheet_id=sheet_id,
                    sheet_tab_name=sheet_tab_name,
                    field_mappings={},
                )
                messages.success(request, f"Template '{name}' created. Now map the fields below.")
                return redirect("template_mapping:mapping_fields", mapping_id=mapping.id)

    return render(request, "template_mapping/create.html", {
        "project": project,
        "tabs": tabs,
        "form_data": form_data,
        "error": error,
        "template_types": TemplateMapping.TEMPLATE_TYPE_CHOICES,
    })


# ---------------------------------------------------------------------------
# Field mapping form (cell references)
# ---------------------------------------------------------------------------

def mapping_fields(request, mapping_id):
    mapping = get_object_or_404(TemplateMapping, id=mapping_id)
    fields = TEMPLATE_FIELDS.get(mapping.template_type, [])
    existing = mapping.field_mappings

    if request.method == "POST":
        new_mappings = {}
        for field_name, _label, default_type in fields:
            cell = request.POST.get(f"cell_{field_name}", "").strip().upper()
            ftype = request.POST.get(f"type_{field_name}", default_type)
            if ftype not in CELL_TYPES:
                ftype = default_type
            if cell:
                new_mappings[field_name] = {"cell": cell, "type": ftype}

        mapping.field_mappings = new_mappings
        mapping.save(update_fields=["field_mappings", "updated_at"])
        messages.success(request, "Field mappings saved.")
        return redirect("template_mapping:mapping_list", project_id=mapping.project_id)

    return render(request, "template_mapping/mapping_form.html", {
        "mapping": mapping,
        "fields": fields,
        "existing": existing,
        "existing_json": json.dumps(existing),
        "cell_types": CELL_TYPES,
    })


# ---------------------------------------------------------------------------
# Edit (name / tab metadata, not cell refs)
# ---------------------------------------------------------------------------

def mapping_edit(request, mapping_id):
    mapping = get_object_or_404(TemplateMapping, id=mapping_id)
    tabs = []
    error = None

    if request.method == "POST":
        step = request.POST.get("step", "fetch")
        name = request.POST.get("name", "").strip()
        sheet_tab_name = request.POST.get("sheet_tab_name", "").strip()
        is_active = request.POST.get("is_active") == "on"

        if step == "fetch_tabs":
            try:
                creds = get_credentials(request)
                tabs = get_sheet_tabs(mapping.google_sheet_id, creds)
            except Exception as exc:
                error = str(exc)
        else:
            mapping.name = name or mapping.name
            mapping.sheet_tab_name = sheet_tab_name or mapping.sheet_tab_name
            mapping.is_active = is_active
            mapping.save(update_fields=["name", "sheet_tab_name", "is_active", "updated_at"])
            messages.success(request, "Template updated.")
            return redirect("template_mapping:mapping_list", project_id=mapping.project_id)

    return render(request, "template_mapping/edit.html", {
        "mapping": mapping,
        "tabs": tabs,
        "error": error,
    })


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------

def mapping_delete(request, mapping_id):
    mapping = get_object_or_404(TemplateMapping, id=mapping_id)
    project_id = mapping.project_id
    if request.method == "POST":
        mapping.delete()
        messages.success(request, "Template deleted.")
    return redirect("template_mapping:mapping_list", project_id=project_id)


# ---------------------------------------------------------------------------
# JSON API — called by the form-filling generator
# ---------------------------------------------------------------------------

def mapping_json(request, mapping_id):
    mapping = get_object_or_404(TemplateMapping, id=mapping_id, is_active=True)
    return JsonResponse({
        "id": mapping.id,
        "name": mapping.name,
        "template_type": mapping.template_type,
        "google_sheet_id": mapping.google_sheet_id,
        "sheet_tab_name": mapping.sheet_tab_name,
        "field_mappings": mapping.field_mappings,
    })


# ---------------------------------------------------------------------------
# AJAX helpers
# ---------------------------------------------------------------------------

def fetch_tabs_ajax(request):
    """Return tab names for a Google Sheet URL (GET)."""
    sheet_url = request.GET.get("sheet_url", "").strip()
    if not sheet_url:
        return JsonResponse({"error": "sheet_url is required."}, status=400)
    try:
        sheet_id = parse_sheet_id(sheet_url)
        creds = get_credentials(request)
        tabs = get_sheet_tabs(sheet_id, creds)
        return JsonResponse({"tabs": tabs, "sheet_id": sheet_id})
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=400)


def verify_cell_ajax(request):
    """Return the current value of a cell (GET) — used by the Verify button."""
    sheet_id = request.GET.get("sheet_id", "").strip()
    tab_name = request.GET.get("tab_name", "").strip()
    cell_ref = request.GET.get("cell_ref", "").strip().upper()

    if not sheet_id or not tab_name or not cell_ref:
        return JsonResponse({"error": "sheet_id, tab_name and cell_ref are required."}, status=400)

    try:
        creds = get_credentials(request)
        value = get_cell_value(sheet_id, tab_name, cell_ref, creds)
        return JsonResponse({"value": value, "cell": cell_ref})
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=400)


# ---------------------------------------------------------------------------
# Interactive mapper — visual click-to-assign interface
# ---------------------------------------------------------------------------

import re as _re


def _detect_cell_type(value: str) -> str:
    """Heuristically guess text | date | currency from a cell display value."""
    v = value.strip()
    if _re.match(r"^\d{1,4}[-/]\d{1,2}[-/]\d{2,4}$", v):
        return "date"
    if v and _re.match(r"^[₱$€£¥]?\s*[\d,]+(\.\d{1,4})?$", v):
        return "currency"
    return "text"


def interactive_mapper_view(request, template_id=None):
    """
    Visual mapper: staff click cells to assign fields instead of typing references.

    GET  → initial form (URL + template_type)
    POST step=fetch  → fetch sheet preview, render interactive table
    POST step=save   → persist field_mappings to TemplateMapping
    """
    mapping = get_object_or_404(TemplateMapping, id=template_id) if template_id else None

    project_id = request.GET.get("project_id") or request.POST.get("project_id")
    project = None
    if project_id:
        project = get_object_or_404(Project, id=int(project_id))
    elif mapping:
        project = mapping.project

    # ── GET ──────────────────────────────────────────────────────────────────
    if request.method == "GET":
        return render(request, "template_mapping/interactive_mapper.html", {
            "mapping": mapping,
            "project": project,
            "template_types": TemplateMapping.TEMPLATE_TYPE_CHOICES,
            "step": "form",
            "form_data": {
                "sheet_url": mapping.sheet_url if mapping else "",
                "template_type": mapping.template_type if mapping else "",
                "tab_name": mapping.sheet_tab_name if mapping else "",
                "name": mapping.name if mapping else "",
            },
        })

    # ── POST ─────────────────────────────────────────────────────────────────
    step = request.POST.get("step", "fetch")

    if step == "fetch":
        sheet_url = request.POST.get("sheet_url", "").strip()
        template_type = request.POST.get("template_type", "").strip()
        tab_name = request.POST.get("tab_name", "").strip()
        name = request.POST.get("name", "").strip()

        try:
            sheet_id = parse_sheet_id(sheet_url)
            creds = get_credentials(request)
            tabs = get_sheet_tabs(sheet_id, creds)
            if not tab_name:
                tab_name = tabs[0] if tabs else ""
            preview_rows = fetch_sheet_preview(sheet_id, tab_name, creds) if tab_name else []
        except Exception as exc:
            msg = str(exc)
            if any(kw in msg.lower() for kw in ("token", "credentials", "no such file", "pickle")):
                msg = (
                    "Your Google account is not linked or the token has expired. "
                    "Please reconnect your Google account in account settings."
                )
            return render(request, "template_mapping/interactive_mapper.html", {
                "mapping": mapping,
                "project": project,
                "template_types": TemplateMapping.TEMPLATE_TYPE_CHOICES,
                "step": "form",
                "error": msg,
                "form_data": {
                    "sheet_url": sheet_url,
                    "template_type": template_type,
                    "tab_name": tab_name,
                    "name": name,
                },
            })

        fields = TEMPLATE_FIELDS.get(template_type, [])
        existing_mappings = mapping.field_mappings if mapping else {}

        return render(request, "template_mapping/interactive_mapper.html", {
            "mapping": mapping,
            "project": project,
            "template_types": TemplateMapping.TEMPLATE_TYPE_CHOICES,
            "step": "preview",
            "sheet_url": sheet_url,
            "sheet_id": sheet_id,
            "template_type": template_type,
            "tabs": tabs,
            "tab_name": tab_name,
            "name": name,
            "preview_rows": preview_rows,
            "fields": fields,
            "fields_json": json.dumps([
                {"name": f[0], "label": f[1], "default_type": f[2]} for f in fields
            ]),
            "preview_json": json.dumps(preview_rows),
            "existing_json": json.dumps(existing_mappings),
        })

    if step == "save":
        raw = request.POST.get("field_mappings", "{}")
        try:
            field_mappings = json.loads(raw)
        except json.JSONDecodeError:
            field_mappings = {}

        sheet_id = request.POST.get("sheet_id", "").strip()
        tab_name = request.POST.get("tab_name", "").strip()
        template_type = request.POST.get("template_type", "").strip()
        name = request.POST.get("name", "").strip() or (
            template_type.replace("_", " ").title() + " Template"
        )

        if mapping:
            mapping.field_mappings = field_mappings
            mapping.save(update_fields=["field_mappings", "updated_at"])
            messages.success(request, "Field mappings updated.")
            return redirect("template_mapping:mapping_list", project_id=mapping.project_id)

        if project:
            TemplateMapping.objects.create(
                project=project,
                name=name,
                template_type=template_type,
                google_sheet_id=sheet_id,
                sheet_tab_name=tab_name,
                field_mappings=field_mappings,
            )
            messages.success(request, f"Template \"{name}\" saved.")
            return redirect("template_mapping:mapping_list", project_id=project.id)

        messages.error(request, "Could not save: no project found.")

    return render(request, "template_mapping/interactive_mapper.html", {
        "mapping": mapping,
        "project": project,
        "template_types": TemplateMapping.TEMPLATE_TYPE_CHOICES,
        "step": "form",
    })
