"""고객센터와 직원 평가가 함께 쓰는 HTTP 처리."""
import hashlib
import json
import os
import sqlite3
import uuid
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit


class Problem(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def public_id(sid):
    return hashlib.sha256(sid.encode()).hexdigest()[:32]


class BaseHandler(BaseHTTPRequestHandler):
    def fail(self, status, code, message):
        self.reply(status,dict(error=code,code=code,message=message,retryable=status in (429,503),
                               trace_id=self.trace))

    def handle_one_request(self):
        self.trace = uuid.uuid4().hex
        self.streaming = False
        try:
            super().handle_one_request()
        except (BrokenPipeError,ConnectionResetError):
            self.close_connection = True
        except (Problem,ValueError,TypeError,KeyError,sqlite3.Error,OSError) as exc:
            if isinstance(exc,Problem):
                status,code,message = exc.status,exc.code,exc.message
            elif isinstance(exc,(sqlite3.Error,OSError)):
                status,code,message = 503,'service_unavailable','자료 저장소에 연결할 수 없습니다.'
            else:
                status,code,message = 400,'invalid_request','입력 값과 요청 형식을 확인해 주세요.'
            if self.streaming:
                self.event('error',dict(code=code,message=message,retryable=status==503,trace_id=self.trace))
            else:
                self.fail(status,code,message)

    def headers_for(self, status, mime, cookie=None):
        self.send_response(status)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-cache, no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Request-Id',self.trace)
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Referrer-Policy','no-referrer')
        if os.getenv('HTTPS_ONLY')=='1':
            self.send_header('Strict-Transport-Security','max-age=31536000')
        if status == 429:
            self.send_header('Retry-After','60')
        if cookie is not None:
            secure = '; Secure' if os.getenv('HTTPS_ONLY')=='1' else ''
            self.send_header('Set-Cookie',f'sid={cookie}; HttpOnly; SameSite=Strict; Path=/{secure}')

    def reply(self,status,data,mime='application/json',cookie=None):
        body = data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.headers_for(status,mime,cookie)
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def principal(self):
        if not os.getenv('WEBSITE_INSTANCE_ID') and os.getenv('AUTH_MODE')!='appservice':
            return ''
        if self.headers.get('X-MS-CLIENT-PRINCIPAL-IDP')!='aad':
            raise Problem(401,'unauthorized','Microsoft 계정 로그인이 필요합니다.')
        identity = self.headers.get('X-MS-CLIENT-PRINCIPAL-ID')
        if not identity:
            raise Problem(401,'unauthorized','로그인 정보를 확인해 주세요.')
        return identity

    def same_origin(self):
        origin = self.headers.get('Origin')
        if origin and urlsplit(origin).netloc != self.headers.get('Host'):
            raise Problem(403,'forbidden','접근 권한이 없습니다.')

    def payload(self, limit=64000):
        size = int(self.headers.get('Content-Length',0))
        if not 0<size<=limit or self.headers.get_content_type()!='application/json':
            raise ValueError
        payload = json.loads(self.rfile.read(size))
        if not isinstance(payload,dict):
            raise ValueError
        return payload
