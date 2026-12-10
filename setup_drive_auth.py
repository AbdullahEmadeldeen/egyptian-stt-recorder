"""One-time owner setup helper to create the Google Drive folder and .streamlit/secrets.toml.

Run this locally once:
    python setup_drive_auth.py --client-secrets client_secret.json

It opens Google OAuth in your browser (using YOUR Google account, not end-users'),
creates (or reuses) the target Google Drive folder, and writes .streamlit/secrets.toml
so anyone can record anonymously without signing in.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/drive"]


def get_or_create_folder(service, folder_name: str) -> str:
    safe_name = folder_name.replace("'", "\\'")
    query = (
        f"name = '{safe_name}' and "
        "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    res = service.files().list(q=query, fields="files(id, name)", pageSize=5).execute()
    files = res.get("files", [])
    if files:
        return files[0]["id"]

    created = (
        service.files()
        .create(
            body={"name": folder_name, "mimeType": "application/vnd.google-apps.folder"},
            fields="id",
        )
        .execute()
    )
    return created["id"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up Google Drive OAuth secrets for recorder.")
    parser.add_argument(
        "--client-secrets",
        required=True,
        help="Path to OAuth Desktop Client JSON downloaded from Google Cloud Console.",
    )
    parser.add_argument(
        "--folder-id",
        default="1ArRAv2pTnX3ss3XzkTDjSrtBtww-vN5s",
        help="Existing Google Drive folder ID (skips creating a new folder if set).",
    )
    parser.add_argument(
        "--folder-name",
        default="Egyptian_STT_Recordings",
        help="Folder name to create or reuse if --folder-id is empty.",
    )
    parser.add_argument(
        "--csv-filename",
        default="recordings.csv",
        help="CSV filename inside the Google Drive folder.",
    )
    args = parser.parse_args()

    flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise RuntimeError(
            "Google did not return a refresh_token. Revoke prior app access in your Google "
            "Account security settings and rerun with prompt='consent'."
        )

    service = build("drive", "v3", credentials=creds, cache_discovery=False)
    folder_id = args.folder_id.strip() or get_or_create_folder(service, args.folder_name)

    secrets_dir = Path(__file__).resolve().parent / ".streamlit"
    secrets_dir.mkdir(parents=True, exist_ok=True)
    secrets_path = secrets_dir / "secrets.toml"
    secrets_text = (
        "[gdrive]\n"
        'auth_mode = "oauth"\n'
        f'folder_id = "{folder_id}"\n'
        f'folder_name = "{args.folder_name}"\n'
        f'csv_filename = "{args.csv_filename}"\n'
        f'client_id = "{creds.client_id}"\n'
        f'client_secret = "{creds.client_secret}"\n'
        f'refresh_token = "{creds.refresh_token}"\n'
    )
    secrets_path.write_text(secrets_text, encoding="utf-8")
    print(f"Created/verified Google Drive folder '{args.folder_name}' (id={folder_id})")
    print(f"Wrote {secrets_path}")
    print(f"Folder URL: https://drive.google.com/drive/folders/{folder_id}")


if __name__ == "__main__":
    main()
