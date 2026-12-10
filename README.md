# Anonymous Egyptian Arabic Voice Recorder

A minimal, anonymous Streamlit web app for collecting real Egyptian Arabic voice recordings (16 kHz, mono, 16-bit PCM `.wav`) directly into a Google Drive folder alongside a `recordings.csv` metadata manifest.

## Features

- **Mobile-first Arabic RTL UI:** Responsive layout with native `st.audio_input` (no nested iframe mic issues on iOS Safari / Android Chrome) and touch-friendly buttons.
- **Completely anonymous:** No sign-in, no names, no speaker IDs, no personal metadata collected.
- **Anonymous age group selector:** Single-tap age pills (`أقل من 20`, `20`, `30`, `40`, `50`, `60+`) embedded directly in `recording_id` / `.wav` filenames (`{YYYYMMDD_HHMMSS}_age{tag}_{uid}.wav`) and `age_group` in `recordings.csv` for easy dataset stratification.
- **Manual Start / Stop & Save / Discard:** Native mobile-compatible Start/Stop recording at 16 kHz normalized to 16 kHz mono 16-bit PCM `.wav`, followed by playback and explicit `حفظ والانتقال للجملة التالية` or `حذف وإعادة التسجيل`.
- **Balanced random sentence viewer:** Always prioritizes under-recorded sentences randomly and avoids repeating sentences within a session, with a `جملة أخرى` skip button.
- **Google Drive folder + CSV sync:** Saves `{YYYYMMDD_HHMMSS}_age{tag}_{uid}.wav` in your configured Drive folder (`1ArRAv2pTnX3ss3XzkTDjSrtBtww-vN5s`) and updates `recordings.csv` with `recording_id`, `age_group`, `date_utc`, `audio_filename`, `drive_file_id`, `prompt_id`, `sentence`, `category`, `duration_sec`, and `sample_rate_hz`.
- **Local fallback:** If `.streamlit/secrets.toml` is not configured, saves locally under `local_recordings/` for easy testing.

## Quick Local Run

```powershell
cd recorder
pip install -r requirements.txt
streamlit run app.py
```

## Connecting Your Google Drive Folder

> [!NOTE]
> Personal `@gmail.com` Google Drive accounts do not give storage quota to standalone Google Cloud **Service Accounts** unless you upload to a Google Workspace **Shared Drive**. For personal Google Drive, use **OAuth2 Refresh Token** mode (`setup_drive_auth.py`).

1. In [Google Cloud Console](https://console.cloud.google.com/):
   - Enable the **Google Drive API**.
   - Under **APIs & Services → Credentials**, create an **OAuth client ID** of type **Desktop app** and download `client_secret.json`.
2. Run the one-time setup helper from `recorder/`:

```powershell
python setup_drive_auth.py --client-secrets path\to\client_secret.json --folder-name Egyptian_STT_Recordings
```

This opens Google sign-in once for **your** account, creates `Egyptian_STT_Recordings` in your Google Drive, and writes `recorder/.streamlit/secrets.toml` (ignored by git).

3. To deploy publicly on **Streamlit Community Cloud** (so contributors record anonymously with zero login):
   - Point Streamlit Cloud to `recorder/app.py`.
   - Copy the contents of `recorder/.streamlit/secrets.toml` into **App Settings → Secrets**.
