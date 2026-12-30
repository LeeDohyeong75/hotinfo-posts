"""1080×1920 기준 자막 설정. 값 변경 후 앱을 다시 실행하세요."""
from dataclasses import dataclass

@dataclass(frozen=True)
class SubtitleStyle:
    font_size:int=58
    left:int=80
    right:int=190
    bottom:int=360
    color:str='&H00FFFFFF'
    outline:int=4

STYLE=SubtitleStyle()

