import inspect
import socket
import time
import unittest
from unittest import mock
import support
class _Sock:
    def settimeout(self, t):
        pass
class _Resp:
    def __init__(self, body):
        self._body, self._pos, self.status = body, 0, 200
    def getheaders(self):
        return [('Content-Type', 'image/jpeg')]
    def read(self, n=-1):
        c = self._body[self._pos:self._pos + n]
        self._pos += len(c)
        return c
class _Conn:
    inst = []
    def __init__(self, host, port, ip, timeout):
        self.host, self.port, self.ip, self.timeout = host, port, ip, timeout
        self.sock, self.closed = _Sock(), False
        _Conn.inst.append(self)
    def connect(self):
        pass
    def putrequest(self, *a, **k):
        pass
    def putheader(self, *a, **k):
        pass
    def endheaders(self):
        pass
    def getresponse(self):
        return _Resp(b'0123456789')
    def close(self):
        self.closed = True
class SafeHttpTest(support.SkillTest):
    def test_http_is_rejected_by_default(self):
        with self.assertRaises(self.http.PolicyError):
            self.http._parse_url('http://example.com/feed')
        with self.assertRaises(self.http.PolicyError):
            self.http.get('http://example.com/feed')
    def test_https_is_allowed(self):
        self.assertEqual(self.http._parse_url('https://example.com/feed?a=1'), ('https', 'example.com', 443, '/feed', 'a=1'))
    def test_only_80_and_443(self):
        with self.assertRaises(self.http.PolicyError):
            self.http._parse_url('https://example.com:8443/')
        self.assertEqual(self.http._parse_url('https://example.com:80/')[2], 80)
        self.assertEqual((self.http._host_header('example.com', 80), self.http._host_header('example.com', 443)), ('example.com:80', 'example.com'))
    def test_credentials_in_url_rejected(self):
        with self.assertRaises(self.http.PolicyError):
            self.http._parse_url('https://user:pass@example.com/')
    def test_other_schemes_rejected(self):
        for bad in ('ftp://example.com/x', 'file:///etc/passwd', 'javascript:alert(1)', 'http://example.com/', ''):
            with self.assertRaises(self.http.PolicyError, msg=bad):
                self.http._parse_url(bad)
    def test_private_addresses_are_not_public(self):
        for bad in ('127.0.0.1', '10.1.2.3', '192.168.1.1', '169.254.169.254', '::1', '0.0.0.0'):
            self.assertFalse(self.http._is_public_ip(bad), bad)
        self.assertTrue(self.http._is_public_ip('8.8.8.8'))
    def test_loopback_host_is_blocked_before_connecting(self):
        with self.assertRaises(self.http.PolicyError):
            self.http.get('https://127.0.0.1/')
    def test_user_agent_carries_version(self):
        self.assertIn('dailybrief/%s' % (support.SKILL_ROOT / 'VERSION').read_text(encoding='utf-8').strip(), self.http.USER_AGENT)
    def test_304_is_not_success(self):
        resp = self.http.Response(304, {}, b'', '', 'https://example.com/')
        with mock.patch.object(self.http, '_request_once', return_value=resp):
            with self.assertRaises(self.http.HttpStatusError) as ctx:
                self.http.get('https://example.com/')
        self.assertEqual(ctx.exception.status, 304)
    def test_http_error_message_has_no_dead_switch(self):
        with self.assertRaises(self.http.PolicyError) as ctx:
            self.http._parse_url('http://example.com/feed')
        self.assertIn('HTTPS', str(ctx.exception))
        self.assertNotIn('允许HTTP', str(ctx.exception))
    def test_limits_are_unchanged(self):
        self.assertEqual((self.http.MAX_REDIRECTS, self.http.MAX_BYTES, self.http.ALLOWED_PORTS), (3, 8 * 1024 * 1024, {80, 443}))
    def test_no_http_dead_path_or_allow_http_parameter(self):
        self.assertNotIn('allow_http', inspect.signature(self.http.get).parameters)
        self.assertNotIn('allow_http', inspect.signature(self.http._parse_url).parameters)
        src = (support.SKILL_ROOT / 'scripts' / 'safe_http.py').read_text(encoding='utf-8')
        for tok in ('allow_http', '_PinnedHTTPConnection', '只允许 http/https'):
            self.assertNotIn(tok, src)
    def test_mixed_dns_rejected_and_duplicate_addresses_ordered(self):
        info = lambda a: (socket.AF_INET, socket.SOCK_STREAM, 6, '', (a, 443))
        public = [info('8.8.8.8'), info('8.8.8.8'), info('1.1.1.1')]
        with mock.patch.object(self.http.socket, 'getaddrinfo', return_value=public):
            self.assertEqual(self.http.resolve_public('example.com', 443), ['8.8.8.8', '1.1.1.1'])
        with mock.patch.object(self.http.socket, 'getaddrinfo', return_value=public + [info('10.0.0.1')]):
            with self.assertRaises(self.http.PolicyError):
                self.http.resolve_public('example.com', 443)
    def test_redirect_targets_are_revalidated(self):
        orig = self.http._request_once
        for target in ('http://example.com/x', 'https://127.0.0.1/x', 'ftp://example.com/x'):
            calls = {'n': 0}
            def fake(url, *args):
                calls['n'] += 1
                if calls['n'] == 1:
                    return self.http.Response(302, {'location': target}, b'', '', url)
                return orig(url, *args)
            with mock.patch.object(self.http, '_request_once', side_effect=fake):
                with self.assertRaises(self.http.PolicyError, msg=target):
                    self.http.get('https://example.com/')
            self.assertEqual(calls['n'], 2)
    def test_redirect_limit(self):
        with mock.patch.object(self.http, '_request_once', side_effect=lambda url, *a: self.http.Response(302, {'location': 'https://example.com/next'}, b'', '', url)):
            with self.assertRaises(self.http.HttpError) as ctx:
                self.http.get('https://example.com/')
        self.assertIn('重定向次数过多', str(ctx.exception))
    def test_body_cap_and_expired_deadline(self):
        with self.assertRaises(self.http.TransientHttpError):
            self.http.get('https://example.com/', timeout=5, deadline=time.monotonic() - 1)
        _Conn.inst = []
        with mock.patch.object(self.http, 'resolve_public', return_value=['8.8.8.8']), mock.patch.object(self.http, '_PinnedHTTPSConnection', _Conn):
            with self.assertRaises(self.http.HttpError) as ctx:
                self.http.get('https://example.com/', max_bytes=5)
        self.assertIn('超过 5 字节', str(ctx.exception))
        self.assertTrue(_Conn.inst and _Conn.inst[0].closed)
    def test_decode_text_encoding_fallback(self):
        self.assertEqual(self.http.decode_text('中文'.encode('utf-8')), '中文')
        self.assertEqual(self.http.decode_text('中文'.encode('gb18030')), '中文')
        self.assertEqual(self.http.decode_text(b'\xff\xff'), 'ÿÿ')
    def test_request_timeout_is_total_deadline_not_idle_timeout(self):
        clock = {'t': 1000.0}
        def now():
            return clock['t']
        class TrickleSock:
            def settimeout(self, t):
                pass
        class TrickleResp:
            status = 200
            def getheaders(self):
                return [('Content-Type', 'image/jpeg')]
            def read(self, n=-1):
                clock['t'] += 0.04
                return b'x'
        class RecordingConn:
            inst = []
            def __init__(self, host, port, ip, timeout):
                self.host, self.port, self.ip, self.timeout = host, port, ip, timeout
                self.sock = TrickleSock()
                self.closed = False
                RecordingConn.inst.append(self)
            def connect(self):
                pass
            def putrequest(self, *a, **k):
                pass
            def putheader(self, *a, **k):
                pass
            def endheaders(self):
                pass
            def getresponse(self):
                return TrickleResp()
            def close(self):
                self.closed = True
        RecordingConn.inst = []
        with mock.patch.object(self.http.time, 'monotonic', side_effect=now), mock.patch.object(self.http, 'resolve_public', return_value=['8.8.8.8']), mock.patch.object(self.http, '_PinnedHTTPSConnection', RecordingConn):
            with self.assertRaises(self.http.TransientHttpError) as ctx:
                self.http.get('https://example.com/', timeout=0.1, deadline=1010.0)
        self.assertIn('请求超时', str(ctx.exception))
        self.assertLess(clock['t'] - 1000.0, 0.2)
        self.assertTrue(RecordingConn.inst and RecordingConn.inst[0].closed)

if __name__ == '__main__':
    unittest.main()
