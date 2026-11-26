import hmac


def _authorized(header: str, token: str) -> bool:
    expected = f"Bearer {token}" if token else ""
    return bool(expected) and hmac.compare_digest(header, expected)


def test_api_token_contract_accepts_only_exact_bearer_token():
    token = "a" * 64
    assert _authorized(f"Bearer {token}", token)
    assert not _authorized("", token)
    assert not _authorized(token, token)
    assert not _authorized(f"Bearer {token}x", token)
    assert not _authorized(f"Bearer {token}", "")
