"""Count actual HTTPS requests on a local test origin, including failure paths."""
import gzip
import json
import os
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from src.errors import ResponseSizeLimitError, SourceTimeoutError, SourceRateLimitError, SourceResponseError, SourceAuthenticationError
from urllib.parse import parse_qs, urlsplit

from src.api_client import fetch_configured
from src.config import load_config

class Origin(BaseHTTPRequestHandler):
    def respond(self):
        request = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.received.append((self.command,request.path,parse_qs(request.query),
                                     self.headers.get("Accept-Language"),body))
        status = int(request.path.strip("/"))
        if self.headers.get("If-None-Match")=='"abcd"':
            status=304
        self.send_response(status)
        self.send_header("ETag",'"abcd"')
        if 300 <= status < 400:
            self.send_header("Location", "/200")
        if status == 429:
            self.send_header("Retry-After","0")
        self.send_header("Content-Type","text/html" if status==201 else "application/json")
        if request.path=="/200" and "gzip" in parse_qs(request.query):
            self.send_header("Content-Encoding","gzip")
            self.end_headers()
            self.wfile.write(gzip.compress(b'"'+b'x'*1100000+b'"'))
            return
        self.end_headers()
        self.wfile.write(b'{"jobs":[{"url":"/application"}],"next":"/page2","total":500}')

    do_GET = do_POST = respond

    def log_message(self, *args):
        pass


class SingleSourceRequest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cert,key = (Path(temp.name)/n for n in ("cert.pem","key.pem"))
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                        "-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1",
                        "-out",str(cert),"-keyout",str(key)],check=True,capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert,key)
        cls.server = ThreadingHTTPServer(("127.0.0.1",0),Origin)
        cls.addClassCleanup(cls.server.server_close)
        cls.server.socket = tls.wrap_socket(cls.server.socket,server_side=True)
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        env = patch.dict(os.environ,{"SSL_CERT_FILE":str(cert),"no_proxy":"127.0.0.1"})
        env.start()
        cls.addClassCleanup(env.stop)

    def setUp(self):
        self.cfg = load_config("tests/fixtures/remotive-config.json")
        self.source = self.cfg["source"]
        self.server.received = []

    def fetch(self, status):
        self.source["api_url"] = f"https://127.0.0.1:{self.server.server_port}/{status}?existing=yes"
        return fetch_configured(self.source,self.cfg["safety"],json.load)

    def test_get_and_post_stop_after_one_response(self):
        for method in ("GET","POST"):
            with self.subTest(method=method):
                self.server.received.clear()
                payload = {"region":"India"} if method=="POST" else None
                self.source.update(method=method,request_body=payload,headers={"Accept-Language":"en"},
                                   query_parameters={"skill":"data analysis"})
                response = self.fetch(200)
                self.assertEqual(len(response["jobs"]),1)
                (verb,path,query,language,body), = self.server.received
                self.assertEqual((verb,path,query,language),(method,"/200",{"existing":["yes"],"skill":["data analysis"]},"en"))
                self.assertEqual(json.loads(body) if body else None,payload)

    def test_redirects_rate_limits_and_server_errors_never_repeat(self):
        for method in ("GET","POST"):
            for code in (301,302,303,307,308,400,401,403,404,408,429,503):
                with self.subTest(method=method,code=code):
                    self.server.received.clear()
                    self.source["method"]=method
                    with self.assertRaises({408:SourceTimeoutError,401:SourceAuthenticationError,403:SourceAuthenticationError,429:SourceRateLimitError}.get(code,SourceResponseError)):
                        self.fetch(code)
                    self.assertEqual([(r[0],r[1]) for r in self.server.received],[(method,f"/{code}")])

    def test_conditional_response_uses_one_request(self):
        cache={}
        self.source["_conditional"]=cache
        self.fetch(200)
        self.assertEqual(cache["received"],'"abcd"')
        cache["previous"]=cache.pop("received")
        self.assertEqual(self.fetch(200),0)
        self.assertEqual(len(self.server.received),2)
        self.assertEqual(cache["received"],cache["previous"])

    def test_gzip_limit_independent_of_wire_size(self):
        self.source["query_parameters"]={"gzip":"yes"}
        self.cfg["safety"]["maximum_decompressed_size_mb"]=1
        with self.assertRaises(ResponseSizeLimitError):
            self.fetch(200)
        self.assertEqual(len(self.server.received),1)
        self.cfg["safety"]["maximum_decompressed_size_mb"]=2
        self.assertEqual(len(self.fetch(200)),1100000)

    def test_untrusted_certificate_prevents_http_request(self):
        from src.errors import SourceConnectionError
        with patch.dict(os.environ,{"SSL_CERT_FILE":"/dev/null"}),self.assertRaises(SourceConnectionError):
            self.fetch(200)
        self.assertFalse(self.server.received)

    def test_missing_bearer_secret_blocks_before_connecting(self):
        self.source["authentication_secret_name"]="SOURCE_TOKEN"
        with patch.dict(os.environ,{"SOURCE_TOKEN":""}),self.assertRaises(SourceAuthenticationError):
            self.fetch(200)
        self.assertFalse(self.server.received)

    def test_socket_timeout_closes_without_retry(self):
        with patch("src.api_client.build_opener") as opener:
            opener.return_value.open.side_effect=TimeoutError()
            with self.assertRaises(SourceTimeoutError):
                self.fetch(200)
            opener.return_value.open.assert_called_once()

    def test_html_response_is_rejected_before_decode(self):
        with self.assertRaisesRegex(SourceResponseError,"Content-Type"):
            self.fetch(201)
