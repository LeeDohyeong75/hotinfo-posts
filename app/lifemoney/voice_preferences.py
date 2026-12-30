"""Local, nonsecret convenience settings for the voice selector.

Crucially, this file NEVER remembers cloud budget, paid-call approval,
credentials, or the silence-preview switch. Each launch is safe by default.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import uuid

PREFERENCE_FILENAME = 'voice_preferences.json'
DEFAULT_VOICE = 'google_neural2_a'  # previously user-approved listening choice
VOICES = frozenset({'sapi', 'google_neural2_a', 'google_neural2_c'})
PROJECT_PATTERN = re.compile(r'[a-z][a-z0-9-]{3,61}[a-z0-9]')


def settings_path(base: Path) -> Path:
    return Path(base) / PREFERENCE_FILENAME


def clean_project_id(value: str) -> str:
    candidate = str(value).strip()
    # A project ID is public identifier, NOT a secret; reject invalid/oversized fields.
    return candidate if candidate and PROJECT_PATTERN.fullmatch(candidate) else ''


def default_preferences() -> dict:
    return {'voice_engine': DEFAULT_VOICE, 'google_project_id': ''}


def load_preferences(path: Path) -> dict:
    """Corruption or unknown values revert to safe UI preferences.

    Never copy unknown JSON keys into the returned result.
    """
    result = default_preferences()
    try:
        raw = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return result
    if not isinstance(raw, dict) or raw.get('version') != 1:
        return result
    engine = raw.get('voice_engine')
    if engine in VOICES:
        result['voice_engine'] = engine
    result['google_project_id'] = clean_project_id(raw.get('google_project_id', ''))
    return result


def save_preferences(path: Path, engine: str, project_id: str) -> None:
    """Atomically persist two safe fields; never persist cost authorizations."""
    if engine not in VOICES:
        raise ValueError('알 수 없는 음성 엔진입니다.')
    project = clean_project_id(project_id)
    # Invalid partly entered project IDs must not overwrite a prior valid ID.
    if str(project_id).strip() and not project:
        raise ValueError('올바르지 않은 프로젝트 ID는 저장하지 않습니다.')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {'version': 1, 'voice_engine': engine, 'google_project_id': project}
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
