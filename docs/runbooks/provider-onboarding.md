# Runbook: onboarding an external provider

Any external payment, messaging, GPS, biometric, OCR, signature, government or AI provider follows these steps. **No step is complete without Manima approval** (V4-01, V4-40).

1. **Decision:** Manima selects the provider and records the decision in `docs/decisions.md`. A qualified review covers the contract and data processing.
2. **Credentials:** store test credentials in the secret manager (never in the repo). Configure the tenant's provider account in the Control Centre.
3. **Sandbox UAT:** run the provider's sandbox against staging. Verify signatures on the raw body, idempotency, duplicate and out-of-order events, and failure paths. Use only the provider's official documentation for schemas (V4-29).
4. **Readiness gate:** a platform operator sets the provider's readiness for the tenant. Features with `provider_readiness` stay blocked for live actions until then. History stays readable.
5. **Live approval:** the Manima owner approves live use per tenant. Record who approved it and when.
6. **Monitor:** watch webhook failure rates, settlement variance and dead letters.

Current status of every integration: `docs/integrations.md`.
