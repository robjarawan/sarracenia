import pytest
from tests.conftest import *
#from unittest.mock import Mock

import sarracenia.config
import sarracenia.config.credentials
from sarracenia.config.credentials import Credential, CredentialDB, _urlparse


class Test_UrlParseResult:

    def test_normal_password_unquoted(self):
        """Plain password is returned unchanged."""
        url = _urlparse('amqps://user:plainpass@broker.example.com/')
        assert url.password == 'plainpass'
        assert url.username == 'user'

    def test_percent_encoded_hash_in_password(self):
        """'%23' in password is decoded to '#'."""
        url = _urlparse('amqps://user:pass%23word@broker.example.com/')
        assert url.password == 'pass#word'
        assert url.raw_password == 'pass%23word'

    def test_percent_encoded_at_in_password(self):
        """'%40' in password is decoded to '@'."""
        url = _urlparse('amqps://user:pass%40word@broker.example.com/')
        assert url.password == 'pass@word'
        assert url.raw_password == 'pass%40word'

    def test_percent_encoded_colon_in_password(self):
        """'%3a' in password is decoded to ':'."""
        url = _urlparse('amqps://user:pass%3aword@broker.example.com/')
        assert url.password == 'pass:word'
        assert url.raw_password == 'pass%3aword'

    def test_none_password_stays_none(self):
        """URL with no password returns None for both password and raw_password."""
        url = _urlparse('amqps://broker.example.com/')
        assert url.password is None
        assert url.raw_password is None

    def test_raw_password_used_for_key_stripping(self):
        """raw_password returns the percent-encoded form for URL key reconstruction."""
        url = _urlparse('amqps://user:pass%23word@broker.example.com/')
        assert url.raw_password == 'pass%23word'
        assert url.password == 'pass#word'


class Test_HashDetection:
    """Verify that unencoded '#' in a credential URL is detected and reported."""

    def test_hash_in_password_detected(self, caplog):
        """CredentialDB._parse() reports an error when '#' breaks the URL."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse('amqps://user:pass#word@broker.example.com/')
        assert any('<secret>' in r.message for r in caplog.records), \
            f"expected <secret> in error log, got: {[r.message for r in caplog.records]}"

    def test_hash_detection_does_not_add_credential(self):
        """Broken credential with '#' is not added to the DB."""
        db = CredentialDB()
        db._parse('amqps://user:pass#word@broker.example.com/')
        assert len(db.credentials) == 0

    def test_valid_credential_not_falsely_flagged(self, caplog):
        """Valid credential with no '#' produces no fragment-detection error."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse('amqps://user:plainpass@broker.example.com/')
        assert not any('password likely contains' in r.message for r in caplog.records)

    def test_encoded_hash_not_flagged(self, caplog):
        """Percent-encoded '#' (%23) is valid and must not trigger the detection."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse('amqps://user:pass%23word@broker.example.com/')
        assert not any('password likely contains' in r.message for r in caplog.records)

    def test_anonymous_url_not_flagged(self, caplog):
        """Anonymous URL (no credentials) does not trigger fragment detection."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse('amqps://broker.example.com/')
        assert not any('password likely contains' in r.message for r in caplog.records)


class Test_CredentialDbAdd:

    def test_add_encoded_password_key_strips_correctly(self):
        """add() key must strip the encoded password so lookup by bare URL works."""
        db = CredentialDB()
        db.add('amqps://user:pass%23word@broker.example.com/')
        # Lookup key is URL without password (encoded form stripped)
        keys = list(db.credentials.keys())
        assert any('pass%23word' not in k and 'broker.example.com' in k for k in keys), \
            f"password not stripped from key, keys: {keys}"


class Test_QueryAndPathDetection:
    """Unencoded '?' or '/' in a password ends the host part early, like '#' (#989)."""

    @pytest.mark.parametrize('line', [
        'sftp://demo:Zq9?Secr3t@sftp.example.com/',
        'sftp://demo:Zq9/Secr3t@sftp.example.com/',
        'amqps://user:Zq9?Sec/r3t@broker.example.com/',
    ])
    def test_unencoded_delimiter_detected(self, caplog, line):
        """'?' or '/' in the password is reported, redacted, and not added."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse(line)
        messages = [r.getMessage() for r in caplog.records]
        assert any('password likely contains' in m for m in messages), messages
        assert all('Secr3t' not in m and 'Zq9' not in m for m in messages), messages
        assert len(db.credentials) == 0

    @pytest.mark.parametrize('line, password', [
        ('sftp://demo:pass%3Fword@sftp.example.com/', 'pass?word'),
        ('sftp://demo:pass%2Fword@sftp.example.com/', 'pass/word'),
    ])
    def test_encoded_delimiter_works(self, caplog, line, password):
        """Percent-encoded '?' and '/' parse and are found by user and host."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse(line)
        assert not any('password likely contains' in r.getMessage() for r in caplog.records)
        ok, details = db.get('sftp://demo@sftp.example.com/')
        assert ok
        assert details.url.password == password

    @pytest.mark.parametrize('line', [
        'amqps://user:plainpass@broker.example.com:5671/vhost',
        'https://data.example.com:8443/path/a@b',
        'https://data.example.com/path?x=a@b',
        'https://data.example.com:8443/path?x=a@b',
    ])
    def test_valid_urls_not_flagged(self, caplog, line):
        """A port, or '@' after a real host, is not mistaken for a broken password."""
        import logging
        db = CredentialDB()
        with caplog.at_level(logging.ERROR, logger='sarracenia.config.credentials'):
            db._parse(line)
        assert not any('password likely contains' in r.getMessage() for r in caplog.records)
