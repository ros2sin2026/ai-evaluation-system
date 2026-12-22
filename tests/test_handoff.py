import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _path
import support


class HandoffTest(unittest.TestCase):
    def call(self, path, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else b''
        fields = {'Content-Type': 'application/json', 'Content-Length': str(len(body)), **(headers or {})}
        request = ('POST' if body else 'GET') + ' ' + path + ' HTTP/1.0\r\n'
        request += ''.join(f'{key}: {value}\r\n' for key, value in fields.items())
        sock = Mock()
        sock.makefile.return_value = io.BytesIO((request + '\r\n').encode() + body)
        support.Handler(sock, ('127.0.0.1', 1), Mock())
        raw = b''.join(args.args[0] for args in sock.sendall.call_args_list)
        head, data = raw.decode().split('\r\n\r\n', 1)
        return head, json.loads(data)

    def test_ticket_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(support, 'DB', Path(folder)/'test.db'):
            support.initialize()
            with sqlite3.connect(support.DB) as db:
                key = db.execute('SELECT value FROM settings').fetchone()[0]
            admin = {'Authorization': 'Bearer '+key}
            head, _ = self.call('/v1/chat', {'message': '상담원 연결'})
            customer = {'Cookie': head.split('Set-Cookie: ')[1].split(';')[0]}
            self.assertIn('401', self.call('/v1/operator/tickets')[0])
            self.assertEqual([], self.call('/v1/tickets')[1])
            row, = self.call('/v1/operator/tickets', headers=admin)[1]
            update = {'id': row['id'], 'status': '처리 중'}
            self.assertTrue(self.call('/v1/operator/update', update, admin)[1]['updated'])
            update.update(status='완료', answer='접수 내용을 확인했습니다.')
            self.assertTrue(self.call('/v1/operator/update', update, admin)[1]['updated'])
            self.assertEqual([[row['id'], '완료', update['answer']]], self.call('/v1/tickets', headers=customer)[1])
            self.call('/v1/chat', {'message':'상담원 연결'}, customer)
            self.assertEqual(2,len(self.call('/v1/tickets', headers=customer)[1]))
