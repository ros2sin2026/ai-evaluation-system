"""테스트에서 app/ 모듈을 불러오기 위한 경로 설정."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
