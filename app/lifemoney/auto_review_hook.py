"""Offline reports after rendering. Media, billing and publish flags are untouched."""
from __future__ import annotations
import json
import os
from pathlib import Path
from . import review_outputs


def _notify(progress, message):
    if progress:
        try:
            progress(message)
        except Exception:
            # A closed UI or failing log callback must not fail a completed job.
            pass


def run_review(folder, project_root=None, progress=None):
    root = None
    try:
        root = Path(folder).resolve()
        if not root.is_dir():
            return {'result': 'NOT_RUN', 'reason': '출력 폴더를 찾을 수 없음'}
        result = review_outputs.inspect(root, project=Path(project_root) if project_root else None)
        for basename, content in (
            ('lifemoney_review_report.json', json.dumps(result, ensure_ascii=False, indent=2) + '\n'),
            ('lifemoney_review_report.html', review_outputs.html_report(result)),
        ):
            destination = root / basename
            temp = root / ('.' + basename + '.tmp')
            temp.write_text(content, encoding='utf-8')
            os.replace(temp, destination)
        try:
            (root / 'lifemoney_review_error.txt').unlink(missing_ok=True)
        except OSError:
            pass
        counts = result['counts']
        _notify(progress, f"자동 검수 {result['result']}: PASS {counts['PASS']} / WARN {counts['WARN']} / FAIL {counts['FAIL']} · 게시 승인 아님")
        return {'result': result['result'], 'counts': counts}
    except Exception as error:
        # Old reports must not look like this failed inspection's fresh result.
        if root and root.is_dir():
            for basename in ('lifemoney_review_report.json', 'lifemoney_review_report.html'):
                try:
                    (root / basename).unlink(missing_ok=True)
                    (root / ('.' + basename + '.tmp')).unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                (root / 'lifemoney_review_error.txt').write_text(
                    f'자동 검수를 완료하지 못했습니다. 생성 영상은 보존됩니다.\n{type(error).__name__}: {error}\n',
                    encoding='utf-8')
            except OSError:
                pass
        _notify(progress, '자동 검수 오류: 보고서 생성 실패. 영상 파일은 보존됩니다.')
        return {'result': 'NOT_RUN', 'error': type(error).__name__}
