# Runbook: secrets

- `.env.example` holds **placeholders only**. Real values live in AWS Secrets Manager (staging and production) and are injected into ECS task definitions. Locally, `.env` is gitignored.
- **Secrets:** `AAKSHARA_SECRET_KEY` (sessions and signed links), DB passwords for `aakshara_owner` and `aakshara_app`, provider credentials (per tenant payment account, messaging), CAPTCHA secret, S3 credentials (use IAM task roles in AWS instead).
- **Rotation:** create the new secret version, roll the services, then revoke the old version. Rotating `AAKSHARA_SECRET_KEY` invalidates outstanding signed links (≤ 5 min) and sessions, so announce it first.
- **Scanning:** gitleaks runs on every push (full history). Its allowlist covers only synthetic fixtures (`.gitleaks.toml`).
- **Never** log passwords, card data, CVV or provider secrets. Audit redaction covers known sensitive keys (`core/audit.py`).
