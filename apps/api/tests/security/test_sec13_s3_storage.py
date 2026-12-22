"""SEC-13: S3 backend keeps objects private and encrypted, and hands out only short-lived presigned links.
Runs against moto's in-process S3 (no network, no credentials); the deployed bucket policy is in Terraform."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from moto import mock_aws

from aakshara.config import get_settings
from aakshara.core import storage as st


@pytest.fixture
def s3(monkeypatch):
    with mock_aws():
        monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
        s = get_settings()
        monkeypatch.setattr(s, "s3_endpoint_url", None, raising=False)
        monkeypatch.setattr(s, "s3_bucket", "aakshara-private-test", raising=False)
        monkeypatch.setattr(s, "s3_access_key", "testing", raising=False)
        monkeypatch.setattr(s, "s3_secret_key", "testing", raising=False)
        client = boto3.client("s3", region_name="ap-south-1")
        client.create_bucket(Bucket="aakshara-private-test",
                             CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        yield st.S3Storage(), client


def test_objects_private_encrypted_and_links_short_lived(s3):
    store, client = s3
    store.put("t1/receipt/abc.pdf", b"%PDF-1.4 synthetic", "application/pdf")
    assert store.exists("t1/receipt/abc.pdf") and not store.exists("t1/receipt/missing.pdf")
    assert store.get("t1/receipt/abc.pdf") == b"%PDF-1.4 synthetic"

    head = client.head_object(Bucket="aakshara-private-test", Key="t1/receipt/abc.pdf")
    assert head["ServerSideEncryption"] == "AES256"
    grants = client.get_object_acl(Bucket="aakshara-private-test", Key="t1/receipt/abc.pdf")["Grants"]
    assert not any("AllUsers" in (g["Grantee"].get("URI") or "") or "AuthenticatedUsers" in (g["Grantee"].get("URI") or "")
                   for g in grants)  # never public

    url = store.signed_url("t1/receipt/abc.pdf", 120, "receipt.pdf", "application/pdf")
    q = parse_qs(urlparse(url).query)
    assert q["X-Amz-Expires"] == ["120"] and "X-Amz-Signature" in q
    assert 'attachment; filename="receipt.pdf"' in q["response-content-disposition"][0]
    assert q["response-content-type"] == ["application/pdf"]
