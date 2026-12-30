# -*- coding: utf-8 -*-
"""쿠팡 파트너스 API 키 등록. 키는 복사해 두기만 하면 프로그램이 클립보드에서 읽습니다."""
import sys, json, subprocess
import coupang_partners as C


def clip():
    try:
        o = subprocess.run(['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], capture_output=True, timeout=20)
        return o.stdout.decode('utf-8', 'replace').strip()
    except Exception:
        return ''


def main():
    print('쿠팡 파트너스 > 추가기능 > API 에서 Access Key 를 복사(Ctrl+C)해 두고, 아무것도 붙여 넣지 말고 엔터만 누르세요.')
    input('엔터: '); access = clip()
    print('이번에는 Secret Key 를 복사해 두고 엔터만 누르세요.')
    input('엔터: '); secret = clip()
    try: subprocess.run(['powershell', '-NoProfile', '-Command', 'Set-Clipboard -Value " "'], timeout=20)
    except Exception: pass
    if len(access) < 10 or len(secret) < 10 or ' ' in access or ' ' in secret or access == secret:
        print('키를 제대로 읽지 못했습니다. Access Key 와 Secret Key 를 각각 복사하고 다시 실행하세요.'); return 1
    conf = {'access_key': access, 'secret_key': secret, 'sub_id': 'hotinfo'}
    try:
        C.call('GET', '/products/search', {'keyword': '핫팩', 'limit': '1'}, conf=conf)
    except Exception as e:
        print('확인 실패:', str(e)[:200])
        print('API 사용 승인이 아직 안 났거나 키가 틀렸을 수 있습니다. 승인 전에는 쿠팡_상품목록.txt 수동 방식으로 쓰세요.')
        print('(키는 저장하지 않았습니다.)'); return 2
    C.CONF.write_text(json.dumps(conf), encoding='utf-8')
    print('연결 완료. 쿠팡 파트너스 API 를 쓸 수 있습니다.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
