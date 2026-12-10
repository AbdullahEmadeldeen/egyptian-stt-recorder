"""Storage backends for saving anonymous WAV recordings and CSV metadata."""

from __future__ import annotations

import csv
import io
import threading
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Protocol

CSV_FIELDNAMES = [
    "recording_id",
    "age_group",
    "date_utc",
    "audio_filename",
    "drive_file_id",
    "prompt_id",
    "sentence",
    "category",
    "duration_sec",
    "sample_rate_hz",
]

AGE_GROUPS = {
    "Younger (<20)": "lt20",
    "20": "20",
    "30": "30",
    "40": "40",
    "50": "50",
    "60+": "60",
}

DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"
_GLOBAL_CSV_LOCK = threading.Lock()


@dataclass(frozen=True)
class SavedRecording:
    recording_id: str
    age_group: str
    date_utc: str
    audio_filename: str
    drive_file_id: str
    prompt_id: str
    sentence: str
    storage_mode: str


class StorageBackend(Protocol):
    mode_name: str

    def get_recorded_counts(self) -> Counter[str]: ...

    def get_total_recordings(self) -> int: ...

    def save_recording(
        self,
        wav_bytes: bytes,
        prompt_id: str,
        sentence: str,
        category: str,
        age_group: str,
        duration_sec: float,
        sample_rate_hz: int,
    ) -> SavedRecording: ...


def build_recording_identity(age_group: str) -> tuple[str, str, str, str]:
    """Return (recording_id, age_tag, date_utc_iso, audio_filename) with zero user PII."""
    age_tag = AGE_GROUPS.get(age_group, "unknown")
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    uid = uuid.uuid4().hex[:12]
    recording_id = f"{stamp}_age{age_tag}_{uid}"
    date_utc = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    audio_filename = f"{recording_id}.wav"
    return recording_id, age_tag, date_utc, audio_filename


def _parse_csv_rows(csv_text: str) -> list[dict[str, str]]:
    if not csv_text.strip():
        return []
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    return [dict(row) for row in reader]


def _serialize_csv_rows(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


class LocalRecordingStorage:
    """Local disk storage used when Google Drive secrets are not configured."""

    mode_name = "local"

    def __init__(self, base_dir: Path, csv_filename: str = "recordings.csv") -> None:
        self.base_dir = Path(base_dir)
        self.audio_dir = self.base_dir / "audio"
        self.csv_path = self.base_dir / csv_filename
        self.audio_dir.mkdir(parents=True, exist_ok=True)

    def _read_rows(self) -> list[dict[str, str]]:
        if not self.csv_path.exists():
            return []
        return _parse_csv_rows(self.csv_path.read_text(encoding="utf-8-sig"))

    def get_recorded_counts(self) -> Counter[str]:
        with _GLOBAL_CSV_LOCK:
            rows = self._read_rows()
        return Counter(r["prompt_id"] for r in rows if r.get("prompt_id"))

    def get_total_recordings(self) -> int:
        with _GLOBAL_CSV_LOCK:
            return len(self._read_rows())

    def save_recording(
        self,
        wav_bytes: bytes,
        prompt_id: str,
        sentence: str,
        category: str,
        age_group: str,
        duration_sec: float,
        sample_rate_hz: int,
    ) -> SavedRecording:
        recording_id, age_tag, date_utc, audio_filename = build_recording_identity(age_group)
        audio_path = self.audio_dir / audio_filename
        audio_path.write_bytes(wav_bytes)

        new_row = {
            "recording_id": recording_id,
            "age_group": age_tag,
            "date_utc": date_utc,
            "audio_filename": audio_filename,
            "drive_file_id": "",
            "prompt_id": prompt_id,
            "sentence": sentence,
            "category": category,
            "duration_sec": f"{duration_sec:.3f}",
            "sample_rate_hz": str(sample_rate_hz),
        }
        with _GLOBAL_CSV_LOCK:
            rows = self._read_rows()
            rows.append(new_row)
            self.csv_path.write_bytes(_serialize_csv_rows(rows))

        return SavedRecording(
            recording_id=recording_id,
            age_group=age_tag,
            date_utc=date_utc,
            audio_filename=audio_filename,
            drive_file_id="",
            prompt_id=prompt_id,
            sentence=sentence,
            storage_mode=self.mode_name,
        )


class GoogleDriveStorage:
    """Uploads WAV files and maintains recordings.csv inside a Google Drive folder."""

    mode_name = "gdrive"

    def __init__(self, gdrive_config: Mapping[str, Any]) -> None:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        auth_mode = str(gdrive_config.get("auth_mode") or "").strip().lower()
        if not auth_mode:
            auth_mode = "service_account" if "service_account" in gdrive_config else "oauth"

        if auth_mode == "service_account":
            sa_info = dict(gdrive_config["service_account"])
            creds = service_account.Credentials.from_service_account_info(
                sa_info, scopes=[DRIVE_SCOPE]
            )
        elif auth_mode == "oauth":
            creds = Credentials(
                token=None,
                refresh_token=gdrive_config["refresh_token"],
                token_uri="https://oauth2.googleapis.com/token",
                client_id=gdrive_config["client_id"],
                client_secret=gdrive_config["client_secret"],
                scopes=[DRIVE_SCOPE],
            )
            creds.refresh(Request())
        else:
            raise ValueError(f"Unsupported gdrive auth_mode: {auth_mode!r}")

        self._creds = creds
        self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        self._csv_filename = str(gdrive_config.get("csv_filename") or "recordings.csv").strip()
        self._folder_name = str(gdrive_config.get("folder_name") or "Egyptian_STT_Recordings").strip()
        configured_id = str(gdrive_config.get("folder_id") or "").strip()
        self.folder_id = configured_id or self._get_or_create_folder(self._folder_name)

    def _get_or_create_folder(self, folder_name: str) -> str:
        safe_name = folder_name.replace("'", "\\'")
        query = (
            f"name = '{safe_name}' and "
            "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        res = (
            self._service.files()
            .list(
                q=query,
                fields="files(id, name)",
                pageSize=5,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        files = res.get("files", [])
        if files:
            return files[0]["id"]

        created = (
            self._service.files()
            .create(
                body={
                    "name": folder_name,
                    "mimeType": "application/vnd.google-apps.folder",
                },
                fields="id",
                supportsAllDrives=True,
            )
            .execute()
        )
        return created["id"]

    def _find_csv_file_id(self) -> str | None:
        safe_name = self._csv_filename.replace("'", "\\'")
        query = (
            f"name = '{safe_name}' and '{self.folder_id}' in parents and trashed = false"
        )
        res = (
            self._service.files()
            .list(
                q=query,
                fields="files(id, name)",
                pageSize=5,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        files = res.get("files", [])
        return files[0]["id"] if files else None

    def _download_csv_rows(self, file_id: str) -> list[dict[str, str]]:
        from googleapiclient.http import MediaIoBaseDownload

        request = self._service.files().get_media(fileId=file_id, supportsAllDrives=True)
        buf = io.BytesIO()
        downloader = MediaIoBaseDownload(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return _parse_csv_rows(buf.getvalue().decode("utf-8-sig"))

    def get_recorded_counts(self) -> Counter[str]:
        with _GLOBAL_CSV_LOCK:
            csv_id = self._find_csv_file_id()
            if not csv_id:
                return Counter()
            rows = self._download_csv_rows(csv_id)
        return Counter(r["prompt_id"] for r in rows if r.get("prompt_id"))

    def get_total_recordings(self) -> int:
        with _GLOBAL_CSV_LOCK:
            csv_id = self._find_csv_file_id()
            if not csv_id:
                return 0
            return len(self._download_csv_rows(csv_id))

    def save_recording(
        self,
        wav_bytes: bytes,
        prompt_id: str,
        sentence: str,
        category: str,
        age_group: str,
        duration_sec: float,
        sample_rate_hz: int,
    ) -> SavedRecording:
        from googleapiclient.http import MediaIoBaseUpload

        recording_id, age_tag, date_utc, audio_filename = build_recording_identity(age_group)
        wav_media = MediaIoBaseUpload(
            io.BytesIO(wav_bytes), mimetype="audio/wav", resumable=False
        )
        uploaded_wav = (
            self._service.files()
            .create(
                body={"name": audio_filename, "parents": [self.folder_id]},
                media_body=wav_media,
                fields="id",
                supportsAllDrives=True,
            )
            .execute()
        )
        drive_file_id = uploaded_wav["id"]

        new_row = {
            "recording_id": recording_id,
            "age_group": age_tag,
            "date_utc": date_utc,
            "audio_filename": audio_filename,
            "drive_file_id": drive_file_id,
            "prompt_id": prompt_id,
            "sentence": sentence,
            "category": category,
            "duration_sec": f"{duration_sec:.3f}",
            "sample_rate_hz": str(sample_rate_hz),
        }

        with _GLOBAL_CSV_LOCK:
            csv_id = self._find_csv_file_id()
            rows = self._download_csv_rows(csv_id) if csv_id else []
            rows.append(new_row)
            csv_media = MediaIoBaseUpload(
                io.BytesIO(_serialize_csv_rows(rows)),
                mimetype="text/csv",
                resumable=False,
            )
            if csv_id:
                self._service.files().update(
                    fileId=csv_id,
                    media_body=csv_media,
                    supportsAllDrives=True,
                ).execute()
            else:
                self._service.files().create(
                    body={"name": self._csv_filename, "parents": [self.folder_id]},
                    media_body=csv_media,
                    fields="id",
                    supportsAllDrives=True,
                ).execute()

        return SavedRecording(
            recording_id=recording_id,
            age_group=age_tag,
            date_utc=date_utc,
            audio_filename=audio_filename,
            drive_file_id=drive_file_id,
            prompt_id=prompt_id,
            sentence=sentence,
            storage_mode=self.mode_name,
        )
