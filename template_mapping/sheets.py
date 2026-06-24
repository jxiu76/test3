import os
import pickle
import re
import warnings

from django.conf import settings
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def get_credentials(request=None):
    """
    Build Google API credentials for the logged-in user.

    Tries allauth SocialToken first so the user's own OAuth session is used.
    Falls back to the shared credentials/token.pickle used elsewhere in the app.

    For the allauth path to work the Google provider must be configured to
    request these scopes:
        https://www.googleapis.com/auth/spreadsheets
        https://www.googleapis.com/auth/drive
    Add them to SOCIALACCOUNT_PROVIDERS in settings.py:

        SOCIALACCOUNT_PROVIDERS = {
            "google": {
                "SCOPE": [
                    "profile", "email",
                    "https://www.googleapis.com/auth/spreadsheets",
                    "https://www.googleapis.com/auth/drive",
                ],
                "AUTH_PARAMS": {"access_type": "offline"},
            }
        }
    """
    # ── Path 1: allauth OAuth token (user-specific) ───────────────────────────
    if request is None:
        warnings.warn(
            "get_credentials() called without a request object — cannot use "
            "user OAuth token. Falling back to shared pickle token.",
            stacklevel=2,
        )
        print("[credentials] WARNING: get_credentials() called without request. Falling back to pickle token.")
    elif not getattr(request.user, "is_authenticated", False):
        print("[credentials] User is not authenticated. Falling back to pickle token.")
    else:
        try:
            from allauth.socialaccount.models import SocialToken
            from django.utils import timezone

            token_obj = (
                SocialToken.objects.filter(
                    account__user=request.user,
                    account__provider="google",
                )
                .select_related("app")
                .first()
            )

            if token_obj is None:
                print(
                    f"[credentials] No Google OAuth token found for {request.user.email}. "
                    "Has the user linked their Google account with Drive/Sheets scopes? "
                    "Falling back to pickle token."
                )
            elif token_obj.expires_at and token_obj.expires_at < timezone.now():
                print(
                    f"[credentials] OAuth token for {request.user.email} expired at "
                    f"{token_obj.expires_at}. User should re-link their Google account. "
                    "Falling back to pickle token."
                )
            else:
                print(f"[credentials] Using user OAuth token for {request.user.email}")
                return Credentials(
                    token=token_obj.token,
                    refresh_token=token_obj.token_secret or None,
                    token_uri="https://oauth2.googleapis.com/token",
                    client_id=token_obj.app.client_id,
                    client_secret=token_obj.app.secret,
                )
        except Exception as exc:
            print(
                f"[credentials] OAuth token lookup failed for "
                f"{getattr(request.user, 'email', '?')}: {exc!r}. "
                "Falling back to pickle token."
            )

    # ── Path 2: shared pickle token ───────────────────────────────────────────
    print("[credentials] Falling back to pickle token")
    token_path = os.path.join(settings.BASE_DIR, "credentials", "token.pickle")
    with open(token_path, "rb") as fh:
        creds = pickle.load(fh)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(token_path, "wb") as fh:
            pickle.dump(creds, fh)

    return creds


def parse_sheet_id(url: str) -> str:
    """Extract the spreadsheet ID from a Google Sheets URL."""
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", url)
    if not match:
        raise ValueError(
            "Could not find a spreadsheet ID in that URL. "
            "Expected a URL like https://docs.google.com/spreadsheets/d/<ID>/edit"
        )
    return match.group(1)


def get_sheet_tabs(sheet_id: str, credentials) -> list:
    """Return the list of tab (sheet) names for a spreadsheet."""
    service = build("sheets", "v4", credentials=credentials)
    spreadsheet = (
        service.spreadsheets()
        .get(spreadsheetId=sheet_id, fields="sheets.properties.title")
        .execute()
    )
    return [s["properties"]["title"] for s in spreadsheet.get("sheets", [])]


def get_cell_value(sheet_id: str, tab_name: str, cell_ref: str, credentials) -> str:
    """Fetch the current display value of a single cell."""
    service = build("sheets", "v4", credentials=credentials)
    range_notation = f"'{tab_name}'!{cell_ref.upper()}"
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=sheet_id, range=range_notation)
        .execute()
    )
    rows = result.get("values", [])
    return rows[0][0] if rows and rows[0] else ""


def _col_idx_to_letter(idx: int) -> str:
    """Convert 0-based column index to spreadsheet column letter (A, B, …, Z, AA, …)."""
    result = ""
    idx += 1
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        result = chr(65 + rem) + result
    return result


def fetch_sheet_preview(sheet_id: str, tab_name: str, credentials, max_rows: int = 30) -> list:
    """
    Fetch the first max_rows rows from a spreadsheet tab.
    Returns list of {"row": <1-based int>, "cells": [{"ref": "A1", "value": "..."}]}.
    Empty trailing cells per row are included so columns stay aligned.
    """
    service = build("sheets", "v4", credentials=credentials)
    end_col = _col_idx_to_letter(25)  # Z
    range_notation = f"'{tab_name}'!A1:{end_col}{max_rows}"
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=sheet_id, range=range_notation, valueRenderOption="FORMATTED_VALUE")
        .execute()
    )
    raw_rows = result.get("values", [])
    if not raw_rows:
        return []

    max_cols = max(len(r) for r in raw_rows)
    preview = []
    for row_idx, row_data in enumerate(raw_rows, start=1):
        cells = []
        for col_idx in range(max_cols):
            cells.append({
                "ref": f"{_col_idx_to_letter(col_idx)}{row_idx}",
                "value": row_data[col_idx] if col_idx < len(row_data) else "",
            })
        preview.append({"row": row_idx, "cells": cells})
    return preview


def duplicate_sheet(sheet_id: str, credentials) -> dict:
    """
    Copy a Google Sheet to a new file in the user's Drive.
    Returns {"id": <new_file_id>, "url": <edit_url>}.
    """
    drive_service = build("drive", "v3", credentials=credentials)

    # Log which Google account is actually being used for this Drive call
    try:
        about = drive_service.about().get(fields="user").execute()
        print(f"[duplicate_sheet] Authenticated as: {about['user']['emailAddress']}")
    except Exception as e:
        print(f"[duplicate_sheet] Could not fetch Drive identity: {e}")

    # supportsAllDrives=True is required for files in Shared Drives (Team Drives).
    # Without it, Drive API v3 returns 404 even when the user has access.
    meta = drive_service.files().get(
        fileId=sheet_id, fields="name", supportsAllDrives=True
    ).execute()
    copy_name = f"[FILLED] {meta.get('name', sheet_id)}"

    copied = drive_service.files().copy(
        fileId=sheet_id, body={"name": copy_name}, supportsAllDrives=True
    ).execute()

    return {
        "id": copied["id"],
        "url": f"https://docs.google.com/spreadsheets/d/{copied['id']}/edit",
    }


def write_cell_to_sheet(sheet_id: str, tab_name: str, cell_ref: str, value, credentials) -> None:
    """Write a single value to a cell in a Google Sheet."""
    service = build("sheets", "v4", credentials=credentials)
    range_notation = f"'{tab_name}'!{cell_ref.upper()}"
    service.spreadsheets().values().update(
        spreadsheetId=sheet_id,
        range=range_notation,
        valueInputOption="USER_ENTERED",
        body={"values": [[value if value is not None else ""]]},
    ).execute()


def write_range_to_sheet(sheet_id: str, tab_name: str, range_ref: str, values: list, credentials) -> None:
    """Write a 2-D list of values to a named range in a Google Sheet."""
    service = build("sheets", "v4", credentials=credentials)
    range_notation = f"'{tab_name}'!{range_ref}"
    service.spreadsheets().values().update(
        spreadsheetId=sheet_id,
        range=range_notation,
        valueInputOption="USER_ENTERED",
        body={"values": values},
    ).execute()
