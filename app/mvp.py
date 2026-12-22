"""한걸음 직원 평가 실행 파일. 사용법은 README.md를 참고한다."""
import os
import sys
from http.server import ThreadingHTTPServer

import demo_roster
import reviews
from common import Problem

USAGE = """사용법: python3 app/mvp.py [명령]
  (없음)                          서버 실행
  setup                           첫 관리자 등록(이미 있으면 넘어감)
  admin-add 사번 이름 소속        관리자 등록과 개인 코드 발급
  code 사번                       개인 코드 재발급
  backup                          지금 백업
  restore 파일                    백업본으로 복원(서버를 끈 뒤 실행)
  purge YYYY-MM-DD [--yes]        기준일 이전 제출 삭제(--yes가 없으면 건수만 표시)"""


def show(code):
    print(f'개인 코드(다시 표시되지 않습니다): {code}')


def command(args):
    name,*rest = args
    if name=='setup' and not rest:
        with reviews.connect() as db:
            if reviews.has_admin(db):
                return
        print('처음 실행합니다. 관리자를 등록해 주세요.')
        rest = [input(f'{label}: ') for label in ('사번','이름','소속')]
        name = 'admin-add'
        command([name,*rest])
        with reviews.connect(True) as db:
            count,code = demo_roster.enroll(db)
        if code:
            print(f'시연용 가상 평가 {count}건을 연결했습니다. 평가자 화면은 아래 가상 평가자 코드로 볼 수 있습니다.')
            show(code)
        input('코드를 안전한 곳에 보관한 뒤 Enter를 누르세요. ')
    elif name=='admin-add' and len(rest)==3:
        with reviews.connect(True) as db:
            code = reviews.add_employee(db,'서버 명령',*rest,admin=True)
        show(code)
    elif name=='code' and len(rest)==1:
        with reviews.connect(True) as db:
            code = reviews.reissue(db,'서버 명령',rest[0])
        show(code)
    elif name=='backup' and not rest:
        print('백업 완료:',reviews.backup())
    elif name=='restore' and len(rest)==1:
        print('복원 완료. 복원 전 상태:',reviews.restore(rest[0]))
    elif name=='purge' and len(rest) in (1,2) and rest[1:] in ([],['--yes']):
        done = len(rest)==2
        count = reviews.purge(rest[0],done)
        print(f'{rest[0]} 이전 제출 {count}건'+('과 같은 기간의 임시 저장·업무 기록·에이전트 대화·AI 평가 자료를 삭제했습니다. 백업 파일에는 남아 있으니 따로 정리하세요.' if done else '. 삭제하려면 --yes를 붙이세요. 같은 기간의 임시 저장, 업무 기록, 에이전트 대화, AI 평가 자료도 함께 삭제됩니다.'))
    else:
        sys.exit(USAGE)


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # 기본값 5면 여러 명이 동시에 쓸 때 연결이 끊긴다.


def serve():
    host,port = os.getenv('HOST','127.0.0.1'),int(os.getenv('PORT',8766))
    if host not in ('127.0.0.1','localhost','::1') and os.getenv('HTTPS_ONLY')!='1':
        sys.exit('외부에 공개하려면 HTTPS 프록시 뒤에서 HTTPS_ONLY=1로 실행하세요.')
    server = Server((host,port),reviews.ReviewHandler)
    reviews.daily_backup()
    with reviews.connect() as db:
        if not reviews.has_admin(db):
            print('등록된 관리자가 없습니다. python3 app/mvp.py admin-add 사번 이름 소속',flush=True)
    server.serve_forever()


if __name__ == '__main__':
    if sys.argv[1:] in (['-h'],['--help'],['help']):
        sys.exit(USAGE)
    reviews.prepare_reviews()
    try:
        command(sys.argv[1:]) if sys.argv[1:] else serve()
    except (ValueError,Problem) as exc:
        sys.exit(getattr(exc,'message',None) or str(exc))
