# CR-EWIS Deployment & Monitoring Checklist

## Pre-Deploy Gate
- [ ] `git status` shows no `.env`, `.streamlit/secrets.toml`, `.pem`, `.key`, or `data/saas_control_plane.json`.
- [ ] Non-DB tests pass: `pytest tests/test_billing_and_otp.py tests/test_connector.py -v`.
- [ ] If PostgreSQL warehouse is running locally, all 13 DB UAT tests pass too.
- [ ] `requirements.txt` installs cleanly on target Python version (recommend `3.12`/`3.13` on Streamlit Community Cloud).
- [ ] Razorpay starts in **TEST** mode (`rzp_test_*`) until end-to-end callback verification is confirmed.
- [ ] `PLATFORM_OWNER_EMAIL`, `PLATFORM_OWNER_PHONE`, and `[super_admin].password` are set via secrets (never hardcoded).
- [ ] `[auth].redirect_uri` matches the live HTTPS callback URL in Google Cloud Console.

## Post-Deploy Verification
- [ ] Landing page (`Login` / `Sign Up`) loads cleanly with no Python traceback in Streamlit Cloud logs.
- [ ] `Try Demo` button opens `00 What This App Does` and navigates cleanly across `01`–`05` and `07 Pricing & Plans`.
- [ ] Pricing page displays expected flat INR totals (`₹50`, `₹500`, `₹1,499`).
- [ ] Reserved Super Admin email/phone cannot be registered through public `Sign Up`.
- [ ] Google Sign-In callback redirects back cleanly (if configured).
- [ ] Telegram OTP link & delivery verified with a test bot (if configured).
- [ ] Razorpay Test Mode payment link redirects back with valid HMAC signature and activates tenant plan (if configured).
- [ ] Update `endpoints.demo` and `status` in `kaashverse.manifest.json` after URL is live.

## Ongoing Operations
- **Weekly:** Check Streamlit Cloud app logs for deprecation warnings, failed OAuth redirects, or connection errors.
- **Monthly:** Back up tenant store (`data/saas_control_plane.json` or future Neon PG database), verify dependencies for CVEs (`pip-audit`), and check UptimeRobot/synthetic health checks.
- **Quarterly:** Rotate `[auth].cookie_secret`, Telegram bot token (if exposed), and Razorpay keys.
- **Before accepting paid production tenants:** Migrate `app/saas_control_plane.py` from local JSON to Neon PostgreSQL (or a persistent encrypted volume via `SAAS_CONTROL_STORE_PATH`).
