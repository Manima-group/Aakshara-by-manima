# SEC-16 / SEC-13 evidence: real ClamAV and S3 code path (2026-12-22)

Scanner: `clamav/clamav:1.4` container (ClamAV 1.4.7, signatures 28210, bundled database), reached over INSTREAM on port 3310.

Command (from apps/api):

```
AAKSHARA_TEST_CLAMAV_HOST=<clamd ip> AAKSHARA_TEST_ADMIN_DSN=postgresql://postgres:postgres@127.0.0.1:55432/postgres \
  .venv/bin/python -m pytest -p no:warnings -q -rA tests/security/test_sec16_clamav_protocol.py tests/security/test_sec13_s3_storage.py
```

Result:

```
PASSED tests/security/test_sec16_clamav_protocol.py::test_instream_protocol_and_reply_parsing
PASSED tests/security/test_sec16_clamav_protocol.py::test_scanner_unreachable_is_error_not_clean
PASSED tests/security/test_sec16_clamav_protocol.py::test_real_clamd
PASSED tests/security/test_sec16_clamav_protocol.py::test_scanner_outage_refuses_upload_with_503_not_infected
PASSED tests/security/test_sec13_s3_storage.py::test_objects_private_encrypted_and_links_short_lived
```

Fixes made with this evidence:
- A clamd `ERROR` reply (e.g. size limit) was reported as "infected"; it is now `error`.
- Any non-clean scan now blocks the upload through `core.uploads.require_clean`: infected gives 422 `upload_infected`, scanner error or outage gives 503 `scan_unavailable`.
- LMS lesson resources must be a clean `lms_resource` file uploaded to the same course.

In CI the real-clamd test is skipped (no scanner service); the protocol, outage and S3 tests always run.
