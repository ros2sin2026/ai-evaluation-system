#!/bin/zsh
cd "${0:A:h}" || exit 1
export HOST=127.0.0.1 PORT=${PORT:-8766}
# 1이면 관리자까지 모두 개인 코드 없이 이름만 골라 들어간다. 실제 직원 자료를 쓸 때는 0으로 둔다.
export OPEN_ENTRY=1
# 이 폴더의 앱이 이미 켜져 있으면 끄고 최신 버전으로 다시 켠다. 다른 프로그램은 건드리지 않는다.
for old in $(lsof -tnP -iTCP:$PORT -sTCP:LISTEN); do
    folder=$(lsof -a -p $old -d cwd -Fn | sed -n 's/^n//p')
    if [[ "$(ps -o command= -p $old)" == *app/mvp.py && "${folder:A}" == "${PWD:A}" ]]; then
        echo '켜져 있던 이전 앱을 끄고 다시 시작합니다.'
        kill $old
        for i in {1..40}; do kill -0 $old 2>/dev/null || break; sleep 0.25; done
    else
        echo "다른 프로그램이 $PORT 포트를 쓰고 있어 시작하지 못했습니다. 그 프로그램을 끄고 다시 실행해 주세요."
        exit 1
    fi
done
# 처음 한 번만 관리자를 등록한다.
python3 app/mvp.py setup || exit 1
( for i in {1..40}; do
    if curl -fs http://127.0.0.1:$PORT/ | grep -q '한걸음'; then
        open http://127.0.0.1:$PORT/
        break
    fi
    sleep 0.25
done ) &
exec python3 app/mvp.py
