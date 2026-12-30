# -*- coding: utf-8 -*-
"""윈도우 '작업 스케줄러'에 핫정보 체크 자동 실행을 등록/해제합니다. (일요일~금요일, 정한 시각)"""
import sys, subprocess, base64, os
from pathlib import Path
HERE = Path(__file__).resolve().parent
NAME = 'HotInfoCheckAuto'


def ps(script):
    enc = base64.b64encode(script.encode('utf-16-le')).decode()
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc], capture_output=True)
    return r.returncode, (r.stdout + r.stderr).decode('utf-8', 'replace').strip()


def main():
    if os.name != 'nt':
        print('윈도우에서만 쓸 수 있습니다.'); return 1
    if '--remove' in sys.argv:
        rc, out = ps("Unregister-ScheduledTask -TaskName '%s' -Confirm:$false -ErrorAction Stop" % NAME)
        print('자동 실행 예약을 해제했습니다.' if rc == 0 else '해제할 예약이 없거나 실패했습니다: ' + out[:200]); return 0
    t = input('매일 몇 시에 자동으로 실행할까요? 24시간 형식, 예: 21:00 (그냥 엔터면 21:00): ').strip() or '21:00'
    try:
        h, m = t.split(':'); h, m = int(h), int(m); assert 0 <= h < 24 and 0 <= m < 60
    except Exception:
        print('시각을 이해하지 못했습니다. 21:00 처럼 입력해 주세요.'); return 1
    at = '%02d:%02d' % (h, m)
    bat = str(HERE / '자동실행.bat').replace("'", "''")
    work = str(HERE).replace("'", "''")
    script = """
$a = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c ""%s""' -WorkingDirectory '%s'
$t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday,Monday,Tuesday,Wednesday,Thursday,Friday -At '%s'
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3)
Register-ScheduledTask -TaskName '%s' -Action $a -Trigger $t -Settings $s -Force -ErrorAction Stop | Out-Null
(Get-ScheduledTaskInfo -TaskName '%s').NextRunTime.ToString('yyyy-MM-dd HH:mm')
""" % (bat, work, at, NAME, NAME)
    rc, out = ps(script)
    if rc != 0:
        print('등록에 실패했습니다:', out[:300]); return 1
    print('등록했습니다. 일요일~금요일 매일 %s 에 자동으로 실행됩니다.' % at)
    print('다음 실행 예정:', out.splitlines()[-1] if out else '')
    print('※ 그 시각에 노트북이 켜져 있고 로그인된 상태여야 합니다. 꺼져 있었다면 켜질 때 바로 실행됩니다.')
    return 0


if __name__ == '__main__':
    rc = main()
    sys.exit(rc)
