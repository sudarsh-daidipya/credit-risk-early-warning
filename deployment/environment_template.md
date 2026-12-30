# CR-EWIS Environment & Secrets Template

Never commit `.env`, `.streamlit/secrets.toml`, or `data/saas_control_plane.json`.

## 1. Local `.env` (PostgreSQL ETL / UAT Tests)

Copy `.env.example` to `.env`:

| Variable | Example | Purpose |
| :--- | :--- | :--- |
| `DB_HOST` | `localhost` | PostgreSQL host for `python/*.py` and live DB pytest tests |
| `DB_PORT` | `5432` | PostgreSQL port |
| `DB_NAME` | `crewis_db` | Warehouse database name |
| `DB_USER` | `postgres` | Database user |
| `DB_PASSWORD` | `<secret>` | Database password |
| `APP_ENV` | `development` | Environment label |
| `DATA_MODE` | `SYNTHETIC_ONLY` | Data classification guard |
| `LOG_LEVEL` | `INFO` | Logging level |
| `SAAS_CONTROL_STORE_PATH` | `/mount/data/saas_control_plane.json` | Optional override for persistent tenant store path |

## 2. `.streamlit/secrets.toml` (Streamlit Community Cloud)

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` locally, or paste into **Streamlit Cloud -> App Settings -> Secrets**:

```toml
PLATFORM_OWNER_EMAIL = "your-owner-email@example.com"
PLATFORM_OWNER_PHONE = "9XXXXXXXXX"

[auth]
redirect_uri = "https://<your-app>.streamlit.app/oauth2callback"
cookie_secret = "<64-char-random-secret>"

[auth.google]
client_id = "<google-oauth-client-id>.apps.googleusercontent.com"
client_secret = "<google-oauth-client-secret>"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[razorpay]
key_id = "rzp_test_<key_id>"       # Switch to rzp_live_ only after KYC + GST decision
key_secret = "<razorpay_secret>"

[telegram]
bot_token = "<botfather_token>"
bot_username = "<bot_username_without_at>"
owner_chat_id = "<optional_owner_chat_id>"

[super_admin]
email = "your-owner-email@example.com"
phone = "9XXXXXXXXX"
password = "<strong-unique-password>"
name = "Platform Owner"
```

## 3. Environment Fallback Variables

If a secret section is absent from `st.secrets`, the clients fall back to:
- Razorpay: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`
- Telegram: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME`, `PLATFORM_OWNER_TELEGRAM_CHAT_ID`

## 4. GST Toggle

Set `GST_RATE_PCT = 18.0` in `app/pricing.py` only after GSTIN registration is complete (SAC `998314`, split as 9% CGST + 9% SGST). Currently `GST_RATE_PCT = 0.0` (flat billing).
