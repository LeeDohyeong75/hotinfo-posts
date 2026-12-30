from __future__ import annotations
import os, sys, threading
from pathlib import Path
from PySide6.QtCore import Qt, QObject, Signal, QThread, QUrl
from PySide6.QtGui import QPixmap, QFont, QDesktopServices
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,
    QGridLayout,QLabel,QLineEdit,QPlainTextEdit,QPushButton,QComboBox,QCheckBox,
    QGroupBox,QScrollArea,QSplitter,QFileDialog,QMessageBox,QListWidget,QListWidgetItem,
    QTabWidget,QProgressBar,QSpinBox,QDoubleSpinBox,QSizePolicy,QDialog)

from .core import Topic, load_samples, parse_points, compose_plan, compose_shorts_plan, verify_structure
from .video import produce
from .voice_preferences import settings_path, load_preferences, save_preferences, DEFAULT_VOICE
from .storage import JobStore
from .ai_optional import request_draft
from .carousel import CarouselOptions, build_cards, save_carousel, read_carousel, check_carousel, Card, recommend_card_count
from .fact_verification import compare_sources, attach_report, fingerprint, build_manual_source_snapshot
from .card_sync import build_card_claims, card_copy_fingerprint, write_card_evidence_report
from .topic_draft import SOURCE_TOPICS, SourceTopic, build_review_draft
from .evidence_studio import save_evidence_carousel, validate_pack

PROJECT_ROOT=Path(__file__).resolve().parent.parent

def user_dir():
    if os.name=='nt': return Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'LifeMoneyAIFactory'
    return Path.home()/'.local'/'share'/'LifeMoneyAIFactory'

class RenderWorker(QObject):
    progress=Signal(str)
    complete=Signal(str)
    failed=Signal(str)
    done=Signal()
    def __init__(self, plan, folder, silent, cancel, options=None, carousel_options=None):
        super().__init__();self.plan=plan;self.folder=folder;self.silent=silent;self.cancel=cancel;self.options=options or {}
        self.carousel_options=carousel_options
    def run(self):
        try:
            out=produce(self.plan,self.folder,PROJECT_ROOT,
                        silent_preview=self.silent,progress=self.progress.emit,cancel=self.cancel,**self.options)
            if self.carousel_options is not None and not self.cancel.is_set():
                try:
                    self.progress.emit('인스타그램 캐러셀 독립 모듈 제작')
                    card_folder=save_carousel(self.plan.topic,self.carousel_options,out,in_job=True)
                    reports=check_carousel(card_folder)
                    if any(r['status']=='FAIL' for r in reports):
                        self.progress.emit('주의: 캐러셀 자동 품질 검사 실패. 개별 검토 필요')
                    else:
                        self.progress.emit(f'캐러셀 완료 ({self.carousel_options.count}장): {card_folder}')
                except Exception as exc:
                    # Do not discard successfully rendered shorts when one optional module fails.
                    self.progress.emit('주의: 캐러셀 실패, 쇼츠 보존: '+str(exc))
            self.complete.emit(str(out))
        except Exception as e:
            self.failed.emit(str(e))
        finally:
            self.done.emit()

# LIFEMONEY_001_INTEGRATED_DEMO_V1: opt-in offline combined demo worker.
# LIFEMONEY_001_NEURAL2_OPTIN_V2: paid voice requires explicit per-request approval.
class Approved001GoogleWorker(QObject):
    progress=Signal(str)
    complete=Signal(str)
    failed=Signal(str)
    done=Signal()
    def __init__(self,project_root,output_root,cancel,google_project,monthly_limit,sapi_rate,user_data):
        super().__init__()
        self.project_root=project_root;self.output_root=output_root;self.cancel=cancel
        self.google_project=google_project;self.monthly_limit=monthly_limit
        self.sapi_rate=sapi_rate;self.user_data=user_data
    def run(self):
        try:
            from .integrated_001 import make_approved_001
            folder=make_approved_001(self.project_root,self.output_root,
                       silent=False,tts_engine='google_neural2_a',
                       google_project=self.google_project,
                       cloud_limit_usd=self.monthly_limit,
                       cloud_approved=True,cloud_user_dir=self.user_data,
                       sapi_rate=self.sapi_rate, cancel=self.cancel,
                       progress=self.progress.emit)
            self.complete.emit(str(folder))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.done.emit()

class Approved001CombinedWorker(QObject):
    progress=Signal(str)
    complete=Signal(str)
    failed=Signal(str)
    done=Signal()
    def __init__(self, project_root, output_root, cancel):
        super().__init__()
        self.project_root=project_root;self.output_root=output_root;self.cancel=cancel
    def run(self):
        try:
            from .integrated_001 import make_approved_001
            folder=make_approved_001(self.project_root,self.output_root,
                                     silent=True,cancel=self.cancel,progress=self.progress.emit)
            self.complete.emit(str(folder))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.done.emit()


class DraftWorker(QObject):
    complete=Signal(list)
    failed=Signal(str)
    done=Signal()
    def __init__(self,topic,model):
        super().__init__();self.topic=topic;self.model=model
    def run(self):
        try:self.complete.emit(request_draft(self.topic,self.model))
        except Exception as exc:self.failed.emit(str(exc))
        finally:self.done.emit()

class FactEvidenceWorker(QObject):
    completed=Signal(dict)
    done=Signal()
    def __init__(self,topic,detail):
        super().__init__();self.topic=topic;self.detail=detail
    def run(self):
        try:
            report=compare_sources(self.topic,self.detail)
        except Exception as exc:
            report={'result':'BLOCK','claims':[],'sources':[], 'notes':['원문 대조가 실패했습니다: '+str(exc)],
                    'input_fingerprint':fingerprint(self.topic,self.detail),
                    'automatic_fact_verification':False,'paid_api_calls':0}
        self.completed.emit(report)
        self.done.emit()

class SourceDraftWorker(QObject):
    completed=Signal(dict)
    failed=Signal(str)
    done=Signal()
    def __init__(self,spec):
        super().__init__();self.spec=spec
    def run(self):
        try:self.completed.emit(build_review_draft(self.spec))
        except Exception as exc:self.failed.emit(str(exc))
        finally:self.done.emit()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
        self.setWindowTitle('LifeMoney AI Factory · Official Topic Research Pilot 19')
        self.resize(1000,640)
        self.busy=False
        self.store=JobStore(user_dir()/'jobs.sqlite3')
        self.samples=load_samples(PROJECT_ROOT)
        self.thread=None;self.worker=None;self.cancel=threading.Event()
        self.last_output=None;self.ai_draft=None;self.reviewed_source_snapshot=None
        self.fact_thread=None;self.fact_worker=None;self.last_fact_report=None
        self.draft_thread=None;self.draft_worker=None
        self.card_fact_thread=None;self.card_fact_worker=None
        self.card_fact_snapshot=None
        self.carousel_folder=None;self.carousel_cards=[];self.carousel_current=0;self.carousel_topic=None;self.carousel_options=None
        self.build()
        self.load_sample(0)
        self.reload_history()
        import json
        unfinished=0
        for path in (user_dir()/'outputs').glob('*/job_state.json'):
            try:
                if json.loads(path.read_text(encoding='utf-8')).get('state')=='RUNNING':unfinished+=1
            except (ValueError,OSError):continue
        if unfinished:self.log(f'미완료 상태 작업 {unfinished}개가 있습니다. 이전 실행 중 종료됐을 수 있습니다. 기존 파일은 보존되며 새로 제작할 수 있습니다.')
        from .compact_ui import enable_compact_window
        enable_compact_window(self,(1000,640))

    def selected_official_spec(self):
        selection=self.source_topic_combo.currentData()
        if selection == -1:
            url_lines=[x.strip() for x in self.sources_input.toPlainText().splitlines() if x.strip()]
            keywords=tuple(dict.fromkeys(x.strip() for x in self.source_keywords.text().split(',') if len(x.strip())>=2))
            if len(url_lines)!=1 or not keywords or not self.title_input.text().strip():
                raise ValueError('직접 URL 방식은 제목·공식 HTTPS 주소 하나·관련 키워드(쉼표 구분)가 필요합니다.')
            return SourceTopic('직접 URL',self.title_input.text().strip(),keywords,url_lines[0])
        return SOURCE_TOPICS[selection]

    def start_source_draft(self):
        if self.busy or self.draft_thread is not None or self.fact_thread is not None:
            QMessageBox.information(self,'다른 작업 실행 중','현재 작업이 완료된 후 초안을 만들 수 있습니다.')
            return
        try:spec=self.selected_official_spec()
        except ValueError as exc:
            QMessageBox.warning(self,'입력 필요',str(exc));return
        if QMessageBox.question(self,'공식 웹페이지 조회 승인',
              f'등록된 공식 문서 1개만 인터넷으로 직접 읽습니다.\n\n{spec.official_url}\n\n'
              '외부 AI·Google TTS 비용은 없고 자동 검색·자동 게시도 하지 않습니다.\n'
              '관련 원문 3문장을 찾지 못하면 초안을 만들지 않습니다. 없던 조언도 지어내지 않습니다.\n'
              '접속 실패 시 크롬에서 열어 원문을 수동 붙여넣는 대체 방법이 있습니다. 조회할까요?',
              QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
              QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.source_draft_btn.setEnabled(False)
        self.source_draft_status.setText('공식 원문 HTTPS 조회·문장 발췌 중… (연결 대기 최대 약 18초, 재시도 없음)')
        self.draft_thread=QThread()
        self.draft_worker=SourceDraftWorker(spec)
        self.draft_worker.moveToThread(self.draft_thread)
        self.draft_thread.started.connect(self.draft_worker.run)
        self.draft_worker.completed.connect(self.on_source_draft)
        self.draft_worker.failed.connect(self.on_source_draft_failure)
        self.draft_worker.done.connect(self.draft_thread.quit)
        self.draft_worker.done.connect(self.draft_worker.deleteLater)
        self.draft_thread.finished.connect(self.draft_thread.deleteLater)
        self.draft_thread.finished.connect(self.on_source_draft_finished)
        self.draft_thread.start()

    def open_official_in_browser(self):
        try:spec=self.selected_official_spec()
        except ValueError as exc:
            QMessageBox.warning(self,'입력 필요',str(exc));return
        try:
            from .fact_verification import validated_url
            url=validated_url(spec.official_url, resolve_dns=False)
        except Exception as exc:
            QMessageBox.warning(self,'공식 URL 확인',str(exc));return
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(self,'브라우저 열기 실패','크롬에 공식 URL을 직접 붙여 넣어 주세요: '+url)

    def paste_browser_source(self):
        """Explicit browser-copy fallback; no hidden network or false online provenance."""
        if self.busy or self.draft_thread is not None or self.fact_thread is not None:
            QMessageBox.information(self,'다른 작업 실행 중','현재 작업이 끝난 후 실행해 주세요.');return
        try:spec=self.selected_official_spec()
        except ValueError as exc:
            QMessageBox.warning(self,'입력 필요',str(exc));return
        try:
            from .fact_verification import validated_url
            validated_url(spec.official_url, resolve_dns=False)
        except Exception as exc:
            QMessageBox.warning(self,'공식 URL 확인',str(exc));return
        dialog=QDialog(self);dialog.setWindowTitle('크롬 원문 붙여넣기 · 수동 출처 / 온라인 검증 아님')
        dialog.resize(840,620)
        panel=QVBoxLayout(dialog)
        help_text=QLabel('① 「크롬에서 공식자료 열기」로 해당 기사에 접속하세요.\n'
                         '② 기사 본문을 마우스로 선택하여 Ctrl+C로 복사하세요.\n'
                         '③ 아래에 Ctrl+V로 붙여넣고, 제목·발행일·출처와 원문 전체를 직접 확인하세요.\n\n'
                         '※ 이 자료는 사용자가 복사한 텍스트입니다. 프로그램이 사이트에서 직접 검증한 정보가 아니며 자동 게시·사실 승인되지 않습니다. 로그인·민감정보는 복사하지 마세요.')
        help_text.setWordWrap(True);panel.addWidget(help_text)
        panel.addWidget(QLabel('대상 공식 URL: '+spec.official_url))
        pasted=QPlainTextEdit();pasted.setPlaceholderText('공식 기사 본문을 복사하여 붙여넣기 (최소 200자)')
        panel.addWidget(pasted,1)
        buttons=QHBoxLayout()
        browser=QPushButton('크롬에서 공식자료 열기');browser.clicked.connect(self.open_official_in_browser)
        apply=QPushButton('붙여넣은 원문으로 검토용 초안 만들기')
        cancel=QPushButton('취소')
        buttons.addWidget(browser);buttons.addWidget(apply);buttons.addWidget(cancel)
        panel.addLayout(buttons)
        def confirm():
            try:
                build_manual_source_snapshot(spec.official_url,pasted.toPlainText())
            except ValueError as exc:
                QMessageBox.warning(dialog,'원문 확인 필요',str(exc));return
            dialog.accept()
        apply.clicked.connect(confirm);cancel.clicked.connect(dialog.reject)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        try:
            snapshot=build_manual_source_snapshot(spec.official_url,pasted.toPlainText())
            payload=build_review_draft(spec,fetcher=lambda _url:snapshot)
        except Exception as exc:
            self.source_draft_status.setText('수동 초안 작성 실패 · 기존 입력 보존: '+str(exc))
            QMessageBox.warning(self,'수동 원문 검토 실패',str(exc)+'\n기존 내용은 유지됩니다.');return
        self.source_draft_status.setText('크롬 복사 원문에서 검토용 후보를 추출했습니다. 온라인 원문 검증으로 간주하지 않습니다.')
        self.on_source_draft(payload)

    def on_source_draft(self,payload):
        raw=payload['topic'];edited=payload['editorial_topic'];bundle=payload['editorial']
        dialog=QDialog(self);dialog.setWindowTitle('Pilot 16 · 행동 정보 검토 / 근거 대조')
        dialog.resize(1100,790);layout=QVBoxLayout(dialog)
        manual=payload.get('manual_source_unverified',False)
        lead=QLabel(('수동 복사 입력: 온라인 원문 조회·사이트 진위 대조를 하지 않았습니다. 원본을 크롬에서 직접 확인하세요.\n' if manual else '공식 사이트 HTTPS 조회 성공: 자동 발췌 후보를 확인하세요.\n') +
                    '원문 3개와 편집 후보를 비교하세요. 장문 축약은 의미가 달라질 수 있고 숫자 각주(*)는 유지했습니다.\n'
                    '편집 후보의 문구 대조는 사실·최신성·조건 검증이 아닙니다. 게시·유료 API 호출 없음.')
        lead.setWordWrap(True);layout.addWidget(lead)
        panes=QHBoxLayout()
        raw_col=QVBoxLayout();raw_col.addWidget(QLabel('① 공식 원문 발췌 — 변경 없음'))
        raw_text=QPlainTextEdit();raw_text.setReadOnly(True)
        raw_text.setPlainText('제목: '+raw.title+'\n\n'+'\n\n'.join(f'{i}. {p}' for i,p in enumerate(raw.points,1)))
        raw_col.addWidget(raw_text);panes.addLayout(raw_col,1)
        edited_col=QVBoxLayout();edited_col.addWidget(QLabel('② 카드용 편집 후보 — 반드시 검토'))
        edited_text=QPlainTextEdit();edited_text.setReadOnly(True)
        edited_text.setPlainText('제목: '+edited.title+'\n\n'+'\n\n'.join(f'{i}. {p}' for i,p in enumerate(edited.points,1)))
        edited_col.addWidget(edited_text);panes.addLayout(edited_col,1)
        layout.addLayout(panes,2)
        remarks=[]
        for i,item in enumerate(bundle['edits'],1):
            remarks.append(f"{i}번 편집: {item['method']}")
            remarks.extend('  ※ '+msg for msg in item['notes'])
        remarks.extend(['공식 URL: '+raw.sources[0],
                        '원문 대조: '+payload['report']['result']+' / 편집 후보 대조: '+payload['editorial_report']['result'],
                        '자료 입력 경로: '+('크롬에서 사용자 수동 복사 (온라인 검증 아님)' if manual else '프로그램 HTTPS 조회' ),
                        '자료 입력 시각(UTC): '+str(payload['retrieved_at']),
                        '근거 일치는 최신성·사실관계 검증 완료를 뜻하지 않습니다.'])
        warnings=QPlainTextEdit();warnings.setReadOnly(True)
        warnings.setPlainText('\n'.join(remarks));warnings.setMaximumHeight(95)
        layout.addWidget(warnings)
        # Pilot16: rank actionable ▲ clauses by reader stage, with their full
        # containing sentence visible. Never fabricate missing categories.
        action_plan=payload.get('action_plan',{})
        action_primary=action_plan.get('primary',[])
        action_ready=bool(action_plan.get('action_draft_available'))
        action_intro=QLabel('③ 실용 정보형 3개 항목 (추천 초안) — ' +
            ('후보 확보, 원문과 비교 후 선택 가능' if action_ready else
             '행동 지침 3개 부족: 통계로 채우지 않고 추천 초안 사용 불가') +
            '\n부족한 종류: '+(', '.join(action_plan.get('missing_stages',[])) or '없음')+
            ' · 공식자료가 설명하지 않은 상세 절차·환불 권리는 자동 생성하지 않습니다.')
        action_intro.setWordWrap(True);layout.addWidget(action_intro)
        action_preview=QPlainTextEdit();action_preview.setReadOnly(True)
        if action_ready:
            from .action_composer import STAGE_LABELS
            action_preview.setPlainText('\n\n'.join(
                f'{i}. [{STAGE_LABELS.get(a["category"],a["category"])}] {a["original"]}\n'
                f'   근거가 되는 전체 문장: {a["source_sentence"]}'
                for i,a in enumerate(action_primary,1)))
        else:
            action_preview.setPlainText('자료에서 확인되는 행동 지침이 3개 미만입니다. 추가 근거를 확인하거나 기존 원문 발췌를 수동 검토하세요.')
        action_preview.setMinimumHeight(100);action_preview.setMaximumHeight(135)
        layout.addWidget(action_preview)
        # Action-first excerpt display. Additional claims are optional and must be
        # checked INDIVIDUALLY; neither a lexical score nor a selection is fact approval.
        candidates=payload.get('practical_candidates',[])
        coverage=payload.get('practical_report',{}).get('coverage',{})
        core_actions=payload.get('primary_actionable_count',0)
        missing=coverage.get('missing_labels',[])
        info_label=QLabel(
            f'④ 추가 근거 후보 · 기존 기본 3문장 중 행동 정보 {core_actions}개 / 추가 후보 {len(candidates)}개\n'
            + ('원문에서 확인하지 못한 종류: '+', '.join(missing) if missing
               else '실용정보 종류가 감지됐어도 구체적인 메뉴·기한·조건이 검증됐다는 뜻은 아닙니다.')
            + '\n항목을 직접 원문과 대조한 후 필요한 것만 체크하세요. 선택하지 않으면 추가 입력 0개입니다.'
        )
        info_label.setWordWrap(True)
        layout.addWidget(info_label)
        candidate_checks=[]
        if candidates:
            from .source_value import CATEGORY_LABELS
            scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setMaximumHeight(128)
            pane=QWidget();candidate_layout=QVBoxLayout(pane)
            for number,item in enumerate(candidates,1):
                line=QWidget();horizontal=QHBoxLayout(line)
                choice=QCheckBox(f'{number}번 채택')
                choice.setChecked(False)
                candidate_checks.append(choice)
                item_categories=' / '.join(CATEGORY_LABELS.get(k,k) for k in item.categories)
                excerpt=QLabel(f'[{item_categories}]  {item.original}')
                excerpt.setWordWrap(True)
                excerpt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                horizontal.addWidget(choice);horizontal.addWidget(excerpt,1)
                candidate_layout.addWidget(line)
            candidate_layout.addStretch()
            scroll.setWidget(pane);layout.addWidget(scroll)
        else:
            empty=QLabel('이 원문에서는 추가적인 행동 지침을 안전하게 추출하지 못했습니다. '
                         '통계나 기관 조치 계획을 실용 팁으로 대신 채우지 않습니다. '
                         '기존 기본 문장과 공식 원문을 확인하세요.')
            empty.setWordWrap(True);layout.addWidget(empty)
        buttons=QHBoxLayout()
        choose_action=QPushButton('실용 정보 3개로 입력 (추천·재검증 필수)')
        choose_action.setEnabled(action_ready)
        choose_edited=QPushButton('기존 편집 후보로 입력 (재검증 필수)')
        choose_original=QPushButton('원문 발췌 그대로 입력')
        cancel=QPushButton('취소 · 기존 원고 유지')
        choose_action.clicked.connect(lambda:dialog.done(3))
        choose_edited.clicked.connect(lambda:dialog.done(1))
        choose_original.clicked.connect(lambda:dialog.done(2))
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(choose_action);buttons.addWidget(choose_edited);buttons.addWidget(choose_original);buttons.addWidget(cancel)
        layout.addLayout(buttons)
        selection=dialog.exec()
        if selection not in (1,2,3):
            self.source_draft_status.setText('초안 반영을 취소했습니다. 기존 입력은 그대로 보존했습니다.')
            return
        draft=payload['action_topic'] if selection==3 else edited if selection==1 else raw
        report=payload['action_report'] if selection==3 else payload['editorial_report'] if selection==1 else payload['report']
        # Fill only after user approval. The live source comparison is tied to the
        # selected draft fingerprint; no previous findings may be reused after edits.
        self.title_input.setText(draft.title)
        self.points_input.setPlainText('\n'.join(draft.points))
        self.sources_input.setPlainText('\n'.join(draft.sources))
        approved_extras=[c.original for c,choice in zip(candidates,candidate_checks)
                         if choice.isChecked() and not any(c.original==p or c.original in p or p in c.original for p in draft.points)]
        self.c_deep.setPlainText('\n'.join(approved_extras))
        self.c_count.setCurrentIndex(0)  # automatically allocate 2..6 from actual content
        self.kind_box.setCurrentText(draft.kind)
        self.demo_box.setChecked(True)
        self.scripts.clear();self.consent.setChecked(False)
        if manual:
            self.last_fact_report=None
            self.c_suggestions.setEnabled(False)
            self.c_fact_status.setText('수동 복사 자료: 공식 사이트 실시간 원문 대조 미실시 · 게시 검증 승인 불가. 별도로 공식 원문 대조를 실행하세요.')
        elif report.get('input_fingerprint')==fingerprint(self.topic(),self.c_deep.toPlainText()):
            if report.get('result')=='BLOCK':
                # Editorial drafts may be less literally identical than the source;
                # do not present a modal that could be misread as a failed edit.
                # Keep BLOCK and require a fresh human-reviewed verification.
                self.last_fact_report=report
                self.c_suggestions.setEnabled(False)
                self.c_fact_status.setText('편집 후보의 근거 대조: BLOCK · 자동 게시 불가. 편집 내용과 수치·조건을 원문과 비교해 수정한 뒤 다시 대조하세요.')
            else:
                self.on_fact_report(report)
        else:
            self.invalidate_fact_evidence()
        mode='실용 정보형 3항목' if selection==3 else '읽기 쉬운 편집 후보' if selection==1 else '원문 발췌'
        self.reviewed_source_snapshot={'source_method':payload.get('source_method','UNKNOWN'),
                                       'manual_source_unverified':manual,
                                       **payload.get('practical_report',{}),
                                       'selected_original_excerpts':approved_extras,
                                       'action_plan':action_plan,
                                       'selected_action_source_trace': action_primary if selection==3 else [],
                                       'selection_fingerprint':fingerprint(self.topic(),self.c_deep.toPlainText())}
        self.source_draft_status.setText(f'{mode} 3개(행동 안내 {core_actions}개) + 추가 원문 {len(approved_extras)}개를 입력했습니다. ' +
                                         ('수동 복사 자료: 온라인 검증되지 않았습니다. 실게시 전 공식원문 재대조 필수.' if manual else '선택 문장도 공식 원문 재대조가 필요합니다.') +
                                         ' 자동 게시·승인 없음.')
        self.log(f'Pilot 16: {mode} + 추가 실천 후보 {len(approved_extras)}건 입력 · 대조 {report["result"]} · 자동 게시 없음')

    def on_source_draft_failure(self,message):
        self.source_draft_status.setText('공식자료 초안 작성 실패 · 기존 원고는 그대로 유지됨: '+message)
        QMessageBox.warning(self,'공식자료 초안 미작성',message+'\n\n근거가 없거나 추출에 실패하면 사실을 만들어내지 않습니다.')

    def on_source_draft_finished(self):
        self.draft_thread=None;self.draft_worker=None
        self.card_fact_thread=None;self.card_fact_worker=None
        self.card_fact_snapshot=None
        self.source_draft_btn.setEnabled(True)

    def make_group(self,title,layout):
        group=QGroupBox(title);group.setLayout(layout);return group

    def build(self):
        self.setStyleSheet('''
        QMainWindow, QWidget { background-color: #f2f5f8; color: #17293b; }
        QGroupBox { background: white; border: 1px solid #dfe7ef; border-radius: 10px;
                    padding: 16px 10px 12px; margin-top: 12px; font-weight: 650; }
        QGroupBox::title { subcontrol-origin: margin; left: 16px; top: 1px; }
        QPushButton { background: #1867ad; border: none; color: white; padding: 9px 12px;
                      border-radius: 6px; font-weight: 600; }
        QPushButton:disabled {background: #aab9c7;}
        QLineEdit,QPlainTextEdit,QComboBox,QListWidget { background: white; border:1px solid #cdd8e3;
                                                       border-radius:5px;padding:6px; }
        QTabWidget::pane { border: 1px solid #dfe7ef; background:white; }
        ''')
        page=QWidget();outer=QVBoxLayout(page);outer.setContentsMargins(12,8,12,10)
        header=QHBoxLayout()
        brand=QVBoxLayout()
        name=QLabel('LifeMoney AI Factory');name.setFont(QFont('Malgun Gothic',18,QFont.Weight.Bold))
        subtitle=QLabel('공식 원문 → 행동 지침 3개 + 추가 근거 검토 → 2~6장 카드  |  Topic Research Pilot 19')
        subtitle.setWordWrap(True);subtitle.setStyleSheet('color:#667789;')
        brand.addWidget(name);brand.addWidget(subtitle)
        header.addLayout(brand,1)
        flag=QLabel('PHASE 1 · 자동 발행 없음');flag.setStyleSheet('color:#7e4b0c;background:#fff1d7;padding:10px;border-radius:6px;')
        header.addWidget(flag);outer.addLayout(header)
        self.integrated_workflow_btn=QPushButton('통합 제작 · 주제 → 공식자료 → 카드뉴스·음성 쇼츠 → 검수')
        self.integrated_workflow_btn.setMinimumHeight(34)
        self.integrated_workflow_btn.clicked.connect(self.open_integrated_workflow)
        outer.addWidget(self.integrated_workflow_btn)
        # One-click approved 001 demo, visible on small laptops without scrolling.
        self.one_click_001=QPushButton('LifeMoney 001 · 승인 5장 + 32초 쇼츠 한 번에 제작 (무음·무료)')
        self.one_click_001.setMinimumHeight(34)
        self.one_click_001.clicked.connect(self.start_approved_001_combined)
        self.one_click_001.setText('LifeMoney 001 · 카드 5장 + 무음 쇼츠 (무료)')
        self.one_click_001.setToolTip('기존 5장+32초 무음 원클릭 제작')
        self.one_click_google=QPushButton('LifeMoney 001 · 여성 음성 쇼츠 (유료·승인)')
        self.one_click_google.setMinimumHeight(34)
        self.one_click_google.clicked.connect(self.start_approved_001_google)
        oneclick_row=QHBoxLayout()
        oneclick_row.addWidget(self.one_click_001,1)
        oneclick_row.addWidget(self.one_click_google,1)
        outer.addLayout(oneclick_row)
        self.tabs=QTabWidget();outer.addWidget(self.tabs,1)
        create=QWidget();layout=QHBoxLayout(create);layout.setContentsMargins(8,16,8,8)
        left=QWidget();form=QVBoxLayout(left);form.setSpacing(13)
        row=QHBoxLayout();row.addWidget(QLabel('예제 불러오기'))
        self.sample_combo=QComboBox();self.sample_combo.addItems([s.title for s in self.samples]);row.addWidget(self.sample_combo,1)
        load=QPushButton('불러오기');load.clicked.connect(lambda:self.load_sample(self.sample_combo.currentIndex()))
        row.addWidget(load);form.addLayout(row)
        draft_line=QHBoxLayout();draft_line.addWidget(QLabel('공식 출처로 초안'))
        self.source_topic_combo=QComboBox()
        for pos,item in enumerate(SOURCE_TOPICS):self.source_topic_combo.addItem(item.label,pos)
        self.source_topic_combo.addItem('직접 입력한 공식 URL + 키워드 이용',-1)
        draft_line.addWidget(self.source_topic_combo,1)
        form.addLayout(draft_line)
        self.source_keywords=QLineEdit()
        self.source_keywords.setPlaceholderText('직접 URL 사용 시 관련 키워드 (쉼표 구분)')
        form.addWidget(self.source_keywords)
        self.source_draft_btn=QPushButton('공식 자료 읽고 편집용 초안 만들기 (온라인·무료·검토 필수)')
        self.source_draft_btn.clicked.connect(self.start_source_draft)
        form.addWidget(self.source_draft_btn)
        access_row=QHBoxLayout()
        browser_open=QPushButton('크롬에서 공식자료 열기');browser_open.clicked.connect(self.open_official_in_browser)
        self.browser_paste_btn=QPushButton('크롬 원문 붙여넣기 (연결 실패 대체)')
        self.browser_paste_btn.clicked.connect(self.paste_browser_source)
        access_row.addWidget(browser_open);access_row.addWidget(self.browser_paste_btn)
        form.addLayout(access_row)
        self.source_draft_status=QLabel('등록 공식자료 2건 · 행동 문장 우선 선별 + 개별 실천 후보 검토 · 승인 후 자동 카드 수 결정 · 자동 게시/사실 승인 없음')
        self.source_draft_status.setWordWrap(True)
        self.source_draft_status.setStyleSheet('color:#175275;background:#e8f3fd;padding:8px;border-radius:5px;')
        form.addWidget(self.source_draft_status)
        info=QLabel('샘플은 최신 뉴스나 검증된 사실이 아닙니다. 직접 입력한 내용도 원문 검증 전에는 게시하지 마세요.')
        info.setWordWrap(True);info.setStyleSheet('color:#925a13;')
        form.addWidget(info)
        title_box=QVBoxLayout();title_box.addWidget(QLabel('콘텐츠 제목'))
        self.title_input=QLineEdit();title_box.addWidget(self.title_input);form.addLayout(title_box)
        points_box=QVBoxLayout();points_box.addWidget(QLabel('핵심 내용 3줄 · 한 줄에 하나씩'))
        self.points_input=QPlainTextEdit();self.points_input.setMinimumHeight(132)
        points_box.addWidget(self.points_input);form.addLayout(points_box)
        source_box=QVBoxLayout();source_box.addWidget(QLabel('근거 URL · 하나씩 줄바꿈'))
        self.sources_input=QPlainTextEdit();self.sources_input.setPlaceholderText('https://...')
        self.sources_input.setMinimumHeight(80);source_box.addWidget(self.sources_input);form.addLayout(source_box)
        opts=QHBoxLayout();opts.addWidget(QLabel('콘텐츠 스타일'))
        self.kind_box=QComboBox();self.kind_box.addItems(['생활경제','생활정보','정책안내']);opts.addWidget(self.kind_box)
        self.demo_box=QCheckBox('시연용 샘플');opts.addWidget(self.demo_box);opts.addStretch()
        form.addLayout(opts)
        self.mode_box=QComboBox();self.mode_box.addItems(['B형 빠른 정보 전달 · 30~35초','기존 5장면 · 40~60초'])
        form.addWidget(self.mode_box)
        text_label=QLabel('장면별 음성 원고 (선택 수정 / 빈칸이면 규칙 기반 원고)')
        form.addWidget(text_label)
        self.scripts=QPlainTextEdit();self.scripts.setPlaceholderText('기본 원고 채우기로 현재 장면 수를 확인하세요. 장면마다 한 줄입니다.')
        self.scripts.setMinimumHeight(150);form.addWidget(self.scripts)
        tools=QHBoxLayout();self.build_script_btn=QPushButton('기본 원고 채우기')
        self.build_script_btn.clicked.connect(self.fill_basic_draft);tools.addWidget(self.build_script_btn)
        self.ai_btn=QPushButton('AI 원고 생성 (유료 API 선택)')
        self.ai_btn.clicked.connect(self.ask_ai);tools.addWidget(self.ai_btn)
        form.addLayout(tools)
        self.silent_box=QCheckBox('무음 테스트 영상 만들기 (한국어 TTS 미사용 / 실게시용 아님)')
        self.silent_box.setChecked(True)
        form.addWidget(self.silent_box)
        voice_row=QHBoxLayout()
        self.rate=QSpinBox();self.rate.setRange(-5,5);self.rate.setValue(0)
        self.volume=QSpinBox();self.volume.setRange(1,100);self.volume.setValue(100)
        self.duration=QSpinBox();self.duration.setRange(30,35);self.duration.setValue(32)
        self.mode_box.currentIndexChanged.connect(self.mode_changed)
        for label,control in [('속도',self.rate),('음량',self.volume),('목표 초',self.duration)]:
            voice_row.addWidget(QLabel(label));voice_row.addWidget(control)
        form.addLayout(voice_row)
        self.tts_engine=QComboBox()
        self.tts_engine.addItem('Windows 로컬 SAPI · 무료', 'sapi')
        self.tts_engine.addItem('Google Neural2-A · 여성 / 유료 선택', 'google_neural2_a')
        self.tts_engine.addItem('Google Neural2-C · 남성 / 유료 선택', 'google_neural2_c')
        form.addWidget(QLabel('음성 합성 엔진 · 최초 실행은 Neural2-A 선택 (실제 유료 합성은 별도 승인)'))
        form.addWidget(self.tts_engine)
        self.project_id=QLineEdit()
        self.project_id.setPlaceholderText('Google Cloud 프로젝트 ID (비밀키 아님)')
        self.project_id.setMaxLength(64)
        self.budget=QDoubleSpinBox()
        self.budget.setDecimals(2)
        self.budget.setRange(0,1000)
        self.budget.setSingleStep(0.10)
        self.budget.setPrefix('USD $')
        self.budget.setValue(0.0)
        form.addWidget(QLabel('Google Cloud 할당량 프로젝트 ID (Cloud 선택 시 필수)'))
        form.addWidget(self.project_id)
        form.addWidget(QLabel('Google TTS 월간 추가 요청 상한 · 실행할 때마다 $0로 초기화 (안전 차단)'))
        form.addWidget(self.budget)
        self.tts_engine.currentIndexChanged.connect(self.tts_engine_changed)
        self.voice=QLineEdit();self.voice.setPlaceholderText('로컬 한국어 SAPI 음성 이름 (빈칸: 첫 한국어 음성)')
        form.addWidget(self.voice)
        note=QLabel('음성 종류와 프로젝트 ID만 로컬에 기억합니다. 비용 상한·유료 승인·무음 테스트 해제는 저장하지 않습니다. Google은 매번 비용 승인이 필요하며 API 키를 입력하지 마세요.')
        note.setWordWrap(True);form.addWidget(note)
        self.voice_status=QLabel('음성 모드 준비 중')
        self.voice_status.setWordWrap(True)
        self.voice_status.setStyleSheet('color:#19609b;background:#e8f3fd;padding:8px;border-radius:5px;')
        form.addWidget(self.voice_status)
        self.restore_voice_preferences()
        self.tts_engine.currentIndexChanged.connect(self.persist_voice_preferences)
        self.project_id.editingFinished.connect(self.persist_voice_preferences)
        self.silent_box.toggled.connect(self.update_voice_status)
        self.budget.valueChanged.connect(self.update_voice_status)
        self.project_id.textChanged.connect(self.update_voice_status)
        self.tts_engine_changed()
        self.consent=QCheckBox('내용을 확인했으며, 게시 전 사실 검증이 별도로 필요함을 이해했습니다.')
        form.addWidget(self.consent)
        buttons=QHBoxLayout()
        self.render_btn=QPushButton('인스타그램 카드 + 유튜브 쇼츠 원클릭 제작')
        self.render_btn.setMinimumHeight(40);self.render_btn.clicked.connect(self.start_render)
        self.cancel_btn=QPushButton('작업 중단');self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.request_cancel)
        buttons.addWidget(self.render_btn,3);buttons.addWidget(self.cancel_btn,1)
        outer.addLayout(buttons)
        self.include_carousel=QCheckBox('원클릭 제작 시 인스타 캐러셀도 추가 생성 (별도 모듈)')
        self.include_carousel.setChecked(True)
        form.addWidget(self.include_carousel)
        form.addStretch()
        self.input_scroll=QScrollArea();self.input_scroll.setWidgetResizable(True)
        left.setMinimumWidth(420);form.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.input_scroll.setWidget(left);layout.addWidget(self.input_scroll,3)
        right=QWidget();rv=QVBoxLayout(right)
        rv.addWidget(QLabel('생성 결과'))
        self.preview=QLabel('이미지가 제작되면 여기에 표시됩니다.')
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(200,180)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        self.preview.setStyleSheet('background:#dce6ef;border-radius:9px;')
        rv.addWidget(self.preview,2)
        open_buttons=QHBoxLayout()
        self.open_btn=QPushButton('결과 폴더 열기');self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_output)
        open_buttons.addWidget(self.open_btn)
        self.copy_btn=QPushButton('폴더 경로 복사');self.copy_btn.clicked.connect(self.copy_output)
        self.copy_btn.setEnabled(False);open_buttons.addWidget(self.copy_btn)
        rv.addLayout(open_buttons)
        self.stage=QLabel('대기 중');self.stage.setWordWrap(True);self.stage.setMaximumHeight(55);rv.addWidget(self.stage)
        self.progress_bar=QProgressBar();self.progress_bar.setRange(0,1);self.progress_bar.setValue(0);self.progress_bar.setTextVisible(False);rv.addWidget(self.progress_bar)
        rv.addWidget(QLabel('제작 로그'))
        self.log_view=QPlainTextEdit();self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(70);rv.addWidget(self.log_view,1)
        right_scroll=QScrollArea();right_scroll.setWidgetResizable(True);right_scroll.setWidget(right)
        right_scroll.setMinimumWidth(250);layout.addWidget(right_scroll,2)
        self.tabs.addTab(create,'콘텐츠 제작')
        hist=QWidget();h=QVBoxLayout(hist)
        h.addWidget(QLabel('작업 내역 — PC의 로컬 SQLite에 저장됩니다. 외부 계정으로 업로드하지 않습니다.'))
        self.history_list=QListWidget();h.addWidget(self.history_list)
        histbtn=QPushButton('내역 새로고침');histbtn.clicked.connect(self.reload_history)
        h.addWidget(histbtn);self.tabs.addTab(hist,'작업 내역')
        self.build_carousel_tab()
        footnote=QLabel('※ 주제별 등록 공식 URL 1건씩 발췌하는 시범 기능입니다. 웹 전체 자동 검색·최신성 승인·플랫폼 발행·수익 집계는 아직 미지원입니다.')
        footnote.setWordWrap(True);form.insertWidget(form.count()-1,footnote)
        self.setCentralWidget(page)

    def build_carousel_tab(self):
        """Independent image-only editing controls; no paid TTS or API calls."""
        tab=QScrollArea();tab.setWidgetResizable(True)
        panel=QWidget();outer=QVBoxLayout(panel);tab.setWidget(panel)
        explain=QLabel('콘텐츠 제작 탭의 제목·핵심 3줄·공식 URL을 사용합니다. 원문 대조는 별도 온라인 버튼입니다. 비슷한 표현은 검토 후보일 뿐 사실 검증이 아닙니다. 숫자 오기 수정안은 반드시 사람이 승인하고 재검증해야 합니다.')
        explain.setWordWrap(True);outer.addWidget(explain)
        row=QHBoxLayout()
        self.c_count=QComboBox()
        self.c_count.addItem('내용에 따라 자동 결정 (기본)',0)
        self.c_count.addItem('A형 · 1장',1)
        self.c_count.addItem('B형 · 2장',2)
        self.c_count.addItem('C형 · 3장 (기존)',3)
        self.c_count.addItem('D형 · 4장 심화',4)
        self.c_count.addItem('D형 · 5장 심화',5)
        self.c_count.addItem('D형 · 6장 심화',6)
        self.c_count.setCurrentIndex(0)
        row.addWidget(QLabel('카드 구성'));row.addWidget(self.c_count)
        self.c_hook=QComboBox()
        for label,value in [('규칙 기반 자동 추천','auto'),('손실 회피형','loss'),('즉시 해결형','solution'),('궁금증 유발형','curiosity'),('직접 입력','custom')]:
            self.c_hook.addItem(label,value)
        row.addWidget(QLabel('첫 장 훅'));row.addWidget(self.c_hook)
        outer.addLayout(row)
        row2=QHBoxLayout()
        self.c_theme=QComboBox();self.c_theme.addItems(['생활정보형','경제뉴스형','정책안내형'])
        self.c_format=QComboBox();self.c_format.addItems(['PNG','JPG'])
        row2.addWidget(QLabel('디자인'));row2.addWidget(self.c_theme)
        row2.addWidget(QLabel('파일 형식'));row2.addWidget(self.c_format)
        outer.addLayout(row2)
        self.c_custom=QLineEdit();self.c_custom.setPlaceholderText('직접 훅 제목 입력 (직접 입력 선택 시)')
        outer.addWidget(self.c_custom)
        self.c_detail_help=QLabel('Pilot 16 원칙: 1장은 시선 집중용 표지, 2장부터는 공식자료에서 찾은 실용 정보. 정보가 길면 2~6장으로 분할하며 원고의 내용을 임의 삭제하거나 지어내지 않습니다.')
        self.c_detail_help.setWordWrap(True);outer.addWidget(self.c_detail_help)
        self.c_deep=QPlainTextEdit()
        self.c_deep.setPlaceholderText('확인한 추가 정보·비교·조건·절차를 한 줄에 하나씩 입력 (자동 모드 0~6줄). 반드시 실제 근거를 확인하세요.')
        self.c_deep.setMinimumHeight(96)
        outer.addWidget(self.c_deep)
        self.c_series=QLineEdit();self.c_series.setPlaceholderText('선택: 시리즈명 (예: 월급 지키는 5분 점검)')
        self.c_next=QLineEdit();self.c_next.setPlaceholderText('선택: 실제로 기획한 다음 편 제목 (없는 경우 비워두세요)')
        outer.addWidget(self.c_series);outer.addWidget(self.c_next)
        self.c_count.currentIndexChanged.connect(self.update_carousel_inputs)
        self.c_deep.textChanged.connect(self.update_auto_recommendation)
        self.title_input.textChanged.connect(self.update_auto_recommendation)
        self.points_input.textChanged.connect(self.update_auto_recommendation)
        self.c_fact_button=QPushButton('공식 원문 대조 (온라인·무료·별도 실행)')
        self.c_fact_button.clicked.connect(self.start_fact_check)
        outer.addWidget(self.c_fact_button)
        self.c_fact_status=QLabel('원문 대조 미실시 · 공식 .go.kr 또는 지정 공공기관 HTTPS URL을 콘텐츠 제작 탭에 입력하세요. PDF 원문은 현재 미지원.')
        self.c_fact_status.setWordWrap(True)
        self.c_fact_status.setStyleSheet('color:#925a13; padding:7px; background:#fff8e9;')
        outer.addWidget(self.c_fact_status)
        self.c_suggestions=QPushButton('출처 기반 수정 제안 검토 (자동 적용 없음)')
        self.c_suggestions.setEnabled(False)
        self.c_suggestions.clicked.connect(self.show_correction_suggestions)
        outer.addWidget(self.c_suggestions)
        for field in (self.title_input,self.points_input,self.sources_input,self.c_deep):
            field.textChanged.connect(self.invalidate_fact_evidence)
        self.c_auto_note=QLabel('첫 장은 훅·디자인, 그다음은 정보 충실도. 카드 수 판단은 규칙 기반이며 사실 검증은 별도입니다.')
        self.c_auto_note.setWordWrap(True)
        self.c_auto_note.setStyleSheet('color:#175275; padding:5px;')
        outer.addWidget(self.c_auto_note)
        self.update_carousel_inputs()
        ctl=QHBoxLayout()
        self.c_generate=QPushButton('캐러셀만 제작 (무료·로컬)')
        self.c_generate.clicked.connect(self.create_carousel)
        self.c_regenerate=QPushButton('전체 카드 새로 제작')
        self.c_regenerate.clicked.connect(self.create_carousel)
        ctl.addWidget(self.c_generate);ctl.addWidget(self.c_regenerate)
        outer.addLayout(ctl)
        # Pilot 17: review-only, human-curated multi-source evidence pack -> 5-card design.
        # This does not fetch, synthesize, verify or publish any new internet claims.
        pack_box=QHBoxLayout()
        self.c_quality_sample=QPushButton('LifeMoney 001 · 승인 원고 5장 제작 (무료)')
        self.c_quality_sample.clicked.connect(self.create_quality_sample)
        self.c_quality_import=QPushButton('출처별 정보 자료팩(JSON)으로 제작')
        self.c_quality_import.clicked.connect(self.import_evidence_pack)
        self.c_brief_import=QPushButton('검토한 정보 목록(JSON) → 2~6장 자동 배치 (무료)')
        self.c_brief_import.clicked.connect(self.import_editorial_brief)
        pack_box.addWidget(self.c_quality_sample);pack_box.addWidget(self.c_quality_import)
        outer.addLayout(pack_box)
        outer.addWidget(self.c_brief_import)
        self.c_topic_research=QPushButton('새 주제 → 공식자료 1~3곳 → 실용 정보 선택 → 카드 제작 (Pilot 19 · 무료)')
        self.c_topic_research.clicked.connect(self.open_topic_research)
        outer.addWidget(self.c_topic_research)
        self.c_quality_export=QPushButton('현재 결과의 원고·출처 자료팩 복사 저장 (수정 후 재제작)')
        self.c_quality_export.clicked.connect(self.export_evidence_pack)
        self.c_quality_export.setEnabled(False)
        outer.addWidget(self.c_quality_export)
        pack_label=QLabel('Pilot 19: 주제/공식 URL을 선택해 원문 실용 문장을 검토하고 승인 디자인으로 제작할 수 있습니다. 공식 검색은 시범 기능이며 진위/최신성을 자동으로 확정하지 않습니다. 모든 결과는 REVIEW_REQUIRED입니다.')
        pack_label.setWordWrap(True)
        outer.addWidget(pack_label)
        main=QHBoxLayout()
        editor=QWidget();edit=QVBoxLayout(editor)
        edit.addWidget(QLabel('선택한 카드 제목'))
        self.c_title=QLineEdit();edit.addWidget(self.c_title)
        edit.addWidget(QLabel('선택한 카드 내용 (줄마다 한 항목)'))
        self.c_bullets=QPlainTextEdit();self.c_bullets.setMinimumHeight(125)
        edit.addWidget(self.c_bullets)
        edit.addWidget(QLabel('카드 하단 안내'))
        self.c_footnote=QLineEdit();edit.addWidget(self.c_footnote)
        self.c_save_one=QPushButton('선택한 카드만 수정·재생성')
        self.c_save_one.clicked.connect(self.save_one_carousel)
        edit.addWidget(self.c_save_one)
        self.c_card_recheck=QPushButton('편집된 카드 문구 공식 원문 재대조 (온라인·무료·검토 필수)')
        self.c_card_recheck.clicked.connect(self.start_card_fact_check)
        edit.addWidget(self.c_card_recheck)
        self.c_caption=QPlainTextEdit();self.c_caption.setReadOnly(True)
        self.c_caption.setPlaceholderText('인스타그램 설명문이 여기에 표시됩니다.')
        self.c_caption.setMinimumHeight(120)
        edit.addWidget(QLabel('자동 생성된 게시물 설명문'))
        edit.addWidget(self.c_caption)
        self.c_value_status=QLabel('Pilot 12 정보 충실도: 카드 제작 후 입력 정보 누락과 실천 정보를 점검합니다.')
        self.c_value_status.setWordWrap(True)
        self.c_value_status.setStyleSheet('color:#175275; padding:6px; background:#edf6fc;')
        edit.addWidget(self.c_value_status)
        self.c_status=QLabel('제작 전 · 출처 확인 후 게시 필요')
        self.c_status.setWordWrap(True);edit.addWidget(self.c_status)
        main.addWidget(editor,3)
        previewbox=QWidget();previewlayout=QVBoxLayout(previewbox)
        nav=QHBoxLayout()
        b_prev=QPushButton('← 이전');b_prev.clicked.connect(lambda:self.carousel_page(-1))
        b_next=QPushButton('다음 →');b_next.clicked.connect(lambda:self.carousel_page(1))
        self.c_page=QLabel('0 / 0');self.c_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav.addWidget(b_prev);nav.addWidget(self.c_page);nav.addWidget(b_next)
        previewlayout.addLayout(nav)
        self.c_preview=QLabel('생성한 카드를 미리 볼 수 있습니다.')
        self.c_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.c_preview.setMinimumSize(200,240)
        self.c_preview.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        self.c_preview.setStyleSheet('background:#e6ebef;border-radius:8px;')
        previewlayout.addWidget(self.c_preview,1)
        c_zoom=QPushButton('선택 카드 확대 미리보기');c_zoom.clicked.connect(self.zoom_carousel)
        previewlayout.addWidget(c_zoom)
        self.c_open=QPushButton('캐러셀 결과 폴더 열기');self.c_open.clicked.connect(self.open_carousel_folder)
        previewlayout.addWidget(self.c_open)
        main.addWidget(previewbox,2)
        outer.addLayout(main,1)
        outer.addWidget(QLabel('DEMO/WARN 결과는 자동 발행되지 않습니다. AI API·유료 API 호출 없음.'))
        self.tabs.addTab(tab,'인스타 캐러셀')

    def update_carousel_inputs(self,*_):
        selected=self.c_count.currentData()
        deep=selected in (0,2,3,4,5,6)
        self.c_deep.setEnabled(deep)
        self.c_deep.setVisible(deep)
        self.update_auto_recommendation()

    def update_auto_recommendation(self,*_):
        if not hasattr(self,'c_auto_note'):
            return
        if self.c_count.currentData()!=0:
            self.c_auto_note.setText('직접 선택한 카드 구성입니다. 자동 추천을 선택하면 내용량에 따른 이유를 표시합니다.')
            return
        try:
            rec=recommend_card_count(self.topic(),self.c_deep.toPlainText())
            self.c_auto_note.setText(f'1장=시선 유도 / 이후={rec.extra_facts + 3}개 입력 정보 보존 · 추천 {rec.count}장 ({rec.reason})  ※ 내용의 사실성은 별도 검토')
        except ValueError as exc:
            self.c_auto_note.setText('자동 추천 대기: '+str(exc))

    def carousel_spec(self):
        requested=self.c_count.currentData()
        count=recommend_card_count(self.topic(),self.c_deep.toPlainText()).count if requested==0 else requested
        return CarouselOptions(count=count,selection_mode='auto' if requested==0 else 'manual',hook_mode=self.c_hook.currentData(),
                               custom_hook=self.c_custom.text().strip(),theme=self.c_theme.currentText(),
                               image_format=self.c_format.currentText(),detail_text=self.c_deep.toPlainText() if count in (2,3,4,5,6) else '',
                               series_name=self.c_series.text().strip(),next_topic=self.c_next.text().strip())

    def invalidate_fact_evidence(self,*_):
        if (self.reviewed_source_snapshot and
                self.reviewed_source_snapshot.get('selection_fingerprint')!=
                fingerprint(self.topic(),self.c_deep.toPlainText())):
            self.reviewed_source_snapshot=None
        if self.last_fact_report is not None:
            self.last_fact_report=None
            self.c_suggestions.setEnabled(False)
            self.c_fact_status.setText('입력 문구·출처가 바뀌었습니다. 이전 원문 대조 기록은 무효입니다. 다시 대조해 주세요.')

    def start_fact_check(self):
        if self.busy or self.fact_thread is not None or self.draft_thread is not None:
            QMessageBox.information(self,'원문 대조 진행 중','이미 진행 중인 검사가 완료된 후 다시 실행하세요.')
            return
        topic=self.topic()
        detail=self.c_deep.toPlainText()
        if not topic.sources:
            QMessageBox.warning(self,'공식 URL 필요','콘텐츠 제작 탭에 공식기관 HTTPS 근거 URL을 한 줄에 하나씩 입력하세요.')
            return
        if QMessageBox.question(self,'공식 원문 온라인 조회',
              '지금 입력한 공식 HTTPS 주소(최대 5개)를 실제 인터넷으로 조회합니다.\n'
              'Google 유료 API는 사용하지 않습니다. 확인된 문구라도 사실 검증 완료로 처리하지 않습니다. 조회할까요?',
              QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
              QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        self.last_fact_report=None
        self.c_suggestions.setEnabled(False)
        self.c_fact_button.setEnabled(False)
        self.c_fact_status.setText('공식기관 원문 조회 중…  URL별 접속이 최대 약 18초 걸릴 수 있습니다.')
        self.fact_thread=QThread()
        self.fact_worker=FactEvidenceWorker(topic,detail)
        self.fact_worker.moveToThread(self.fact_thread)
        self.fact_thread.started.connect(self.fact_worker.run)
        self.fact_worker.completed.connect(self.on_fact_report)
        self.fact_worker.done.connect(self.fact_thread.quit)
        self.fact_worker.done.connect(self.fact_worker.deleteLater)
        self.fact_thread.finished.connect(self.fact_thread.deleteLater)
        self.fact_thread.finished.connect(self.on_fact_finished)
        self.fact_thread.start()

    def on_fact_report(self,report):
        if report.get('input_fingerprint') != fingerprint(self.topic(),self.c_deep.toPlainText()):
            self.last_fact_report=None
            self.c_suggestions.setEnabled(False)
            self.c_fact_status.setText('조회 중 내용이 변경됐습니다. 이전 결과는 폐기했으니 다시 원문을 대조해 주세요.')
            return
        self.last_fact_report=report
        blocks=sum(x['status']=='BLOCK' for x in report.get('claims',[]))
        text_matches=sum(x['status']=='TEXT_MATCH_REVIEW_REQUIRED' for x in report.get('claims',[]))
        context_matches=sum(x['status']=='CONTEXT_CANDIDATE_REVIEW_REQUIRED' for x in report.get('claims',[]))
        paraphrase_matches=sum(x['status']=='PARAPHRASE_CANDIDATE_REVIEW_REQUIRED' for x in report.get('claims',[]))
        proposed=sum(bool(x.get('correction_suggestion')) for x in report.get('claims',[]))
        self.c_suggestions.setEnabled(proposed>0)
        failed=sum(s['status']=='ERROR' for s in report.get('sources',[]))
        self.c_fact_status.setText(f"근거 대조 {report['result']} · 동일 문구 {text_matches}개 · 숫자 문맥 후보 {context_matches}개 · 표현 검토 후보 {paraphrase_matches}개 · 수정안 {proposed}개 · 차단 주장 {blocks}개 · URL 오류 {failed}개. "
                 '원문 일치가 사실의 참·최신성 확인을 의미하지 않습니다. 신규 카드 제작 시 보고서를 결과 폴더에 첨부합니다.')
        self.log('공식 원문 대조 결과: '+report['result']+f' / 동일 문구 {text_matches} / 접속 오류 {failed}')
        if report['result']=='BLOCK':
            QMessageBox.warning(self,'공식 근거 대조: BLOCK',
                  '공식 원문 조회 실패 또는 숫자·기간·대상·조건 문맥의 근거가 부족합니다. 실제 게시 금지.\n'
                  '입력 URL 또는 숫자·문맥을 확인하세요. DEMO 시연용 카드 제작만 가능합니다.')

    def show_correction_suggestions(self):
        report=self.last_fact_report
        if not report or report.get('input_fingerprint')!=fingerprint(self.topic(),self.c_deep.toPlainText()):
            QMessageBox.warning(self,'수정안 만료','내용이 바뀌었습니다. 새로 공식 원문 대조를 실행해 주세요.')
            return
        suggestions=[(c['location'],c['correction_suggestion']) for c in report.get('claims',[]) if c.get('correction_suggestion')]
        if not suggestions:
            QMessageBox.information(self,'수정안 없음','근거가 충분한 검토용 수정 제안이 없습니다.')
            return
        dialog=QDialog(self);dialog.setWindowTitle('검토용 숫자 수정 제안 · 게시 승인 아님')
        dialog.resize(750,460)
        layout=QVBoxLayout(dialog)
        label=QLabel('자동 수정·발행되지 않습니다. 원문을 직접 확인한 뒤 필요한 문장만 입력란에 반영하고 반드시 다시 대조하세요.')
        label.setWordWrap(True);layout.addWidget(label)
        choices=QListWidget()
        for location,sug in suggestions:
            choices.addItem(f"{location}: {sug['old_token']} → {sug['proposed_token']}")
        choices.setCurrentRow(0);layout.addWidget(choices)
        preview=QPlainTextEdit();preview.setReadOnly(True);layout.addWidget(preview)
        def update_preview(index):
            if index<0:return
            loc,sug=suggestions[index]
            preview.setPlainText(f"위치: {loc}\n\n수정 전: {sug['original_claim']}\n\n제안: {sug['suggested_claim']}\n\n공식 URL: {sug['source_url']}\n\n원문: {sug['source_excerpt']}\n\n※ 정확성·최신성은 보증하지 않으며 입력 후 재검증해야 합니다.")
        choices.currentRowChanged.connect(update_preview)
        update_preview(0)
        buttons=QHBoxLayout()
        apply=QPushButton('선택한 제안을 입력란에 반영 (재검증 필수)')
        close=QPushButton('닫기')
        close.clicked.connect(dialog.reject)
        def apply_reviewed():
            index=choices.currentRow()
            if index<0:return
            loc,sug=suggestions[index]
            if QMessageBox.question(dialog,'사람 검토 필요',
                 '출처·기간·대상·조건을 직접 확인했습니까?\n입력란에만 반영되고 기존 근거 결과는 무효가 됩니다. 게시 승인이나 자동 재검증은 하지 않습니다. 반영할까요?',
                 QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                 QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                return
            old=sug['original_claim'];new=sug['suggested_claim']
            if loc=='제목':
                if self.title_input.text().strip()!=old:return
                self.title_input.setText(new)
            elif loc.startswith('핵심 '):
                number=int(loc.split()[1]);text=self.points_input.toPlainText().splitlines()
                populated=[i for i,line in enumerate(text) if line.strip()]
                if number>len(populated) or text[populated[number-1]].strip()!=old:return
                text[populated[number-1]]=new
                self.points_input.setPlainText('\n'.join(text))
            elif loc.startswith('추가 '):
                number=int(loc.split()[1]);text=self.c_deep.toPlainText().splitlines()
                populated=[i for i,line in enumerate(text) if line.strip()]
                if number>len(populated) or text[populated[number-1]].strip()!=old:return
                text[populated[number-1]]=new
                self.c_deep.setPlainText('\n'.join(text))
            else:return
            self.last_fact_report=None
            self.c_suggestions.setEnabled(False)
            self.c_fact_status.setText('검토용 수정안을 입력란에 반영했습니다. 기존 대조는 무효입니다. 다시 공식 원문 대조를 실행하세요.')
            dialog.accept()
        apply.clicked.connect(apply_reviewed)
        buttons.addWidget(apply);buttons.addWidget(close);layout.addLayout(buttons)
        dialog.exec()

    def on_fact_finished(self):
        self.fact_thread=None;self.fact_worker=None
        self.c_fact_button.setEnabled(True)

    def start_approved_001_google(self):
        # A separate, explicitly paid path. The silent preview always remains free.
        if self.busy or self.thread is not None or self.draft_thread is not None or self.fact_thread is not None or self.card_fact_thread is not None:
            QMessageBox.information(self,'진행 중인 작업','현재 작업이 끝나면 다시 실행할 수 있습니다.')
            return
        from PySide6.QtWidgets import QInputDialog
        from .integrated_001 import approved_shorts_plan
        from .cloud_tts import build_request,spending_this_month,ledger_file
        from .video import _wrap_subtitle
        from decimal import Decimal
        import json,re
        from .voice_preferences import save_preferences,settings_path
        proj=self.project_id.text().strip()
        if not re.fullmatch(r'[a-z][a-z0-9-]{3,61}[a-z0-9]',proj):
            proj,ok=QInputDialog.getText(self,'Google Cloud 프로젝트 ID',
                '기존에 설정한 Google Cloud 프로젝트 ID를 입력하세요. API 키/비밀번호는 입력하지 마세요.')
            if not ok:return
            proj=proj.strip()
            if not re.fullmatch(r'[a-z][a-z0-9-]{3,61}[a-z0-9]',proj):
                QMessageBox.warning(self,'프로젝트 ID 오류','유효한 Google Cloud 프로젝트 ID가 필요합니다.')
                return
            self.project_id.setText(proj)
            try:save_preferences(settings_path(user_dir()),'google_neural2_a',proj)
            except OSError:pass
        if self.budget.value()<=0:
            dollars,ok=QInputDialog.getDouble(self,'월간 유료 음성 사용 한도',
                '이번 실행에서 허용할 월간 사용 한도(USD). 요청별 승인도 별도로 받습니다.',
                0.10,0.01,10.0,2)
            if not ok:return
            self.budget.setValue(dollars)
        try:
            pack=json.loads((PROJECT_ROOT/'quality_examples'/'lifemoney_001_subscription.json').read_text(encoding='utf-8'))
            plan=approved_shorts_plan(pack)
            rate=max(.8,min(1.2,1+self.rate.value()*.04))
            spec=build_request(plan.scenes,_wrap_subtitle,voice='ko-KR-Neural2-A',speaking_rate=rate)
            used=spending_this_month(ledger_file(user_dir()))
            upper=Decimal(spec['estimated_max_usd'])
            budget=Decimal(str(self.budget.value()))
            if used+upper>budget:
                raise PermissionError('이번 달 예약 사용액과 합산하면 설정한 월 한도를 초과합니다.')
        except Exception as exc:
            QMessageBox.warning(self,'음성 제작 사전 검사 실패',str(exc));return
        msg=(f"Google 음성: {spec['voice']} / API 요청 {spec['calls']}회\n"
             f"음성 글자수 상한 {spec['billable_upper_chars']}자 / 이번 요청 최대 추정 ${upper}\n"
             f"이번 달 기기 예약액 ${used} / 월 한도 ${budget}\n\n"
             '실제 Google 요금과 무료할당량은 다를 수 있습니다.\n'
             '이번 요청에 과금될 수 있고, 음성 길이가 30~35초 범위를 벗어나면\n'
             '영상 제작은 중단될 수 있습니다(합성된 WAV는 보존).\n'
             '카드뉴스는 기존 승인 5장만 사용하고 자동 게시하지 않습니다.\n\n'
             '이 1회 유료 Google 음성 API 호출을 승인하시겠습니까?')
        if QMessageBox.question(self,'Google Neural2-A 유료 호출 승인',msg,
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.cancel.clear();self.set_busy(True)
        self.thread=QThread(self)
        self.worker=Approved001GoogleWorker(PROJECT_ROOT,user_dir()/'outputs',
                 self.cancel,proj,float(self.budget.value()),self.rate.value(),user_dir())
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.log)
        self.worker.complete.connect(self.on_approved_001_google)
        self.worker.failed.connect(self.on_failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.done.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self.on_thread_finished)
        self.thread.start()

    def on_approved_001_google(self,folder):
        self.last_output=Path(folder)
        self.open_btn.setEnabled(True);self.copy_btn.setEnabled(True)
        image=self.last_output/'instagram'/'carousel_01_cover.png'
        pix=QPixmap(str(image))
        if not pix.isNull():
            self.preview.setPixmap(pix.scaled(self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        try:
            topic,_,_,_=read_carousel(self.last_output/'instagram')
            self.store.save_carousel(topic,self.last_output/'instagram')
        except Exception as exc:self.log('작업 기록 저장 경고: '+str(exc))
        try:
            self.load_carousel_folder(self.last_output/'instagram')
            self.tabs.setCurrentIndex(2)
            self.c_status.setText('승인 001 카드 5장 + Google 여성 음성 쇼츠 제작 완료 · 청취 검토 / 게시 불가')
        except Exception as exc:self.log('카드 미리보기 경고: '+str(exc))
        self.log('승인 001 Google 여성 음성 통합 검토본 생성: '+str(self.last_output))
        self.log('Google Neural2 유료 요청 1회 / 자동 게시 없음 / 내용·청취 검토 필요')
        self.reload_history()

    def start_approved_001_combined(self):
        # Uses bundled approved source pack only. No external APIs, no auto publishing.
        if self.busy or self.thread is not None or self.draft_thread is not None or self.fact_thread is not None or self.card_fact_thread is not None:
            QMessageBox.information(self,'진행 중인 작업','현재 작업이 끝나면 다시 실행할 수 있습니다.')
            return
        self.cancel.clear()
        self.set_busy(True)
        self.thread=QThread(self)
        self.worker=Approved001CombinedWorker(PROJECT_ROOT,user_dir()/'outputs',self.cancel)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.log)
        self.worker.complete.connect(self.on_approved_001_combined)
        self.worker.failed.connect(self.on_failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.done.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self.on_thread_finished)
        self.thread.start()

    def on_approved_001_combined(self, folder):
        self.last_output=Path(folder)
        self.open_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        image=self.last_output/'instagram'/'carousel_01_cover.png'
        pix=QPixmap(str(image))
        if not pix.isNull():
            self.preview.setPixmap(pix.scaled(self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        try:
            topic,_,_,_=read_carousel(self.last_output/'instagram')
            self.store.save_carousel(topic,self.last_output/'instagram')
        except Exception as exc:self.log('작업 기록 저장 경고: '+str(exc))
        try:
            self.load_carousel_folder(self.last_output/'instagram')
            self.tabs.setCurrentIndex(2)
            self.c_status.setText('승인 LifeMoney 001 카드 5장 + 무음 쇼츠 32초 제작 완료 · 검토용 / 게시 불가')
        except Exception as exc:self.log('카드 미리보기 경고: '+str(exc))
        self.log('승인 원고 통합 시연 완료: '+str(self.last_output))
        self.log('유료 API 0회 · 자동 게시 없음 · 최신성/음성 승인 없음')
        self.reload_history()

    def open_integrated_workflow(self):
        if self.busy or any(x is not None for x in (self.thread,self.draft_thread,self.fact_thread,self.card_fact_thread)):
            QMessageBox.information(self,'작업 중','현재 작업이 끝난 뒤 실행하세요.');return
        from .workflow_ui import WorkflowDialog
        def completed(folder):
            self.last_output=folder;self.open_btn.setEnabled(True)
            topic,_,_,_=read_carousel(folder/'instagram')
            self.store.save_carousel(topic,folder/'instagram');self.reload_history()
            self.log('통합 검토본 생성: '+str(folder)+' · 자동 게시 없음')
        dialog=WorkflowDialog(self,PROJECT_ROOT,user_dir(),completed);dialog.exec()

    def create_quality_sample(self):
        """Build one benchmark from curated evidence; no API/no automatic source approval."""
        path=PROJECT_ROOT/'quality_examples'/'lifemoney_001_subscription.json'
        art=PROJECT_ROOT/'quality_examples'/'assets'/'subscription_hero.png'
        self._build_evidence_pack(path,art)

    def import_editorial_brief(self):
        selected,_=QFileDialog.getOpenFileName(self,'검토한 실용 정보 목록을 선택하세요',
                           str(PROJECT_ROOT/'quality_examples'),'JSON 개요 (*.json)')
        if not selected:
            return
        try:
            import json
            from uuid import uuid4
            from .brief_builder import build_pack_from_brief
            brief=json.loads(Path(selected).read_text(encoding='utf-8'))
            pack=build_pack_from_brief(brief)
            validate_pack(pack)
            # Save the compiled pack as a stable, editable input in the user's data folder.
            directory=user_dir()/'reviewed_packs'
            directory.mkdir(parents=True,exist_ok=True)
            target=directory/('compiled_'+uuid4().hex[:12]+'.json')
            target.write_text(json.dumps(pack,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            self._build_evidence_pack(target,None)
        except Exception as exc:
            QMessageBox.warning(self,'자동 배치 실패',str(exc))

    def open_topic_research(self):
        """User explicitly approves URLs and claims before any new online source read."""
        if self.busy:
            QMessageBox.information(self,'제작 작업 중','현재 제작이 끝나면 자료 조사를 시작하세요.')
            return
        from .topic_research_ui import TopicResearchDialog
        from .evidence_studio import save_evidence_carousel
        def render_selected(pack):
            # Never overwrite earlier jobs or the previously approved 001/002 result.
            try:
                slides,sources,claims=validate_pack(pack)
                folder=save_evidence_carousel(pack,user_dir()/'outputs')
                topic,opts,_,_=read_carousel(folder)
                self.store.save_carousel(topic,folder)
                self.load_carousel_folder(folder)
                self.c_status.setText(f'Pilot 19 원문 선택형 {len(slides)}장 · 실용 정보 {len(claims)}개 · 게시 재검토 필수')
                self.log(f'Pilot 19 검토용 제작 완료: {folder}')
                QMessageBox.information(self,'검토용 제작 완료',
                    f'{len(slides)}장 이미지 생성 완료. 새 폴더에 보존되었습니다.\n'
                    '공식 원문 자동 조회와 문장 발췌만 했으며, 사실 검증·게시 승인은 하지 않았습니다.')
            except Exception as exc:
                QMessageBox.warning(self,'카드 제작 실패',str(exc))
        dialog=TopicResearchDialog(self,output_folder=user_dir(),on_pack_ready=render_selected)
        dialog.exec()

    def export_evidence_pack(self):
        if not self.carousel_folder:
            return
        original=self.carousel_folder/'source_pack_snapshot.json'
        if not original.is_file():
            QMessageBox.warning(self,'자료팩 없음','현재 결과에는 원본 자료팩이 없습니다.')
            return
        selected,_=QFileDialog.getSaveFileName(self,'원고·출처 자료팩 복사본 저장',
                      str(Path.home()/'Documents'/'lifemoney_review_pack.json'),'JSON 자료팩 (*.json)')
        if not selected:
            return
        try:
            destination=Path(selected)
            # Never overwrite the source of the currently displayed output.
            if destination.resolve()==original.resolve():
                raise ValueError('현재 결과 폴더의 원본 자료팩은 덮어쓸 수 없습니다.')
            destination.write_bytes(original.read_bytes())
            QMessageBox.information(self,'자료팩 복사 완료',
               '원고·공식 URL·항목별 근거를 JSON으로 복사했습니다.\n'
               '복사본을 수정한 뒤 「출처별 정보 자료팩(JSON)으로 제작」을 누르세요.\n'
               '수정 내용은 자동 사실 검증을 통과한 것으로 간주하지 않습니다.')
        except Exception as exc:
            QMessageBox.warning(self,'복사 실패',str(exc))

    def import_evidence_pack(self):
        selected,_=QFileDialog.getOpenFileName(self,'검토할 출처 자료팩을 선택하세요',
                                                  str(PROJECT_ROOT/'quality_examples'),
                                                  'JSON 자료팩 (*.json)')
        if selected:self._build_evidence_pack(Path(selected),None)

    def _build_evidence_pack(self,path,art):
        if self.busy:
            QMessageBox.warning(self,'제작 중','현재 작업이 끝난 뒤 진행해 주세요.');return
        try:
            import json
            pack=json.loads(Path(path).read_text(encoding='utf-8'))
            slides,sources,claims=validate_pack(pack)
            if QMessageBox.question(self,'출처별 자료팩 제작 · 검토 필수',
                  f"{len(slides)}장 · 실용 항목 {len(claims)}개 · 출처 {len(sources)}곳\n"
                  '자료팩 텍스트를 그대로 디자인에 배치합니다. 웹 사실 검증·공식 승인·게시를 하지 않습니다.\n'
                  '무료 로컬 카드를 제작하시겠습니까?',
                  QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                  QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            folder=save_evidence_carousel(pack,user_dir()/'outputs',art)
            topic,opts,_,_=read_carousel(folder)
            self.store.save_carousel(topic,folder)
            self.load_carousel_folder(folder)
            self.c_status.setText(f'{len(slides)}장 품질 기준 제작 · 출처 {len(sources)}곳 · 원문 자동 검증 없음 · 게시 검토 필수')
            self.log(f'출처 자료팩 캐러셀 {len(slides)}장 제작 완료: {folder}')
            QMessageBox.information(self,'자료팩 제작 완료',
                     '카드, 출처 근거표(evidence_map.json), 편집용 자료팩을 생성했습니다.\n'
                     '이 결과는 REVIEW_REQUIRED이며, 게시 전 내용·표시·출처를 직접 확인해 주세요.')
        except Exception as exc:
            QMessageBox.warning(self,'자료팩 제작 실패',str(exc))

    def create_carousel(self):
        if self.busy:
            QMessageBox.warning(self,'제작 중','기존 영상 작업이 끝난 후 진행해 주세요.');return
        topic=self.topic()
        try:
            opts=self.carousel_spec()
            from .core import verify_structure
            status,warnings=verify_structure(topic)
            if status=='BLOCK':raise ValueError('제작 차단: '+'; '.join(warnings))
            if QMessageBox.question(self,'검수 전 시연용 제작',
                f'검증 상태: {status}\n자동 사실 검증은 수행하지 않습니다.\n'
                '카드는 공개 승인 상태로 저장되지 않습니다. 제작할까요?',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            folder=save_carousel(topic,opts,user_dir()/'outputs')
            if (self.reviewed_source_snapshot and
                    self.reviewed_source_snapshot.get('selection_fingerprint')==fingerprint(topic,opts.detail_text)):
                import json
                (folder/'practical_source_excerpt_report.json').write_text(
                    json.dumps(self.reviewed_source_snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
            if (self.last_fact_report is not None and
                    self.last_fact_report.get('input_fingerprint')==fingerprint(topic,opts.detail_text)):
                attach_report(folder,self.last_fact_report,topic,opts.detail_text)
            self.store.save_carousel(topic,folder)
            self.load_carousel_folder(folder)
            if opts.selection_mode=='auto':
                self.log('자동 카드 수 결정: '+str(opts.count)+'장 · '+recommend_card_count(topic,opts.detail_text).reason)
            self.log(f'캐러셀 제작 완료: {folder}')
        except Exception as exc:QMessageBox.warning(self,'캐러셀 제작 실패',str(exc))

    def load_carousel_folder(self,folder):
        topic,opts,cards,meta=read_carousel(folder)
        self.carousel_folder=Path(folder);self.carousel_cards=cards
        if hasattr(self,'c_quality_export'):
            self.c_quality_export.setEnabled((self.carousel_folder/'source_pack_snapshot.json').is_file())
        self.carousel_topic=topic;self.carousel_options=opts;self.carousel_current=0
        self.show_carousel_page()
        caption_file=self.carousel_folder/'instagram_caption.txt'
        self.c_caption.setPlainText(caption_file.read_text(encoding='utf-8-sig'))
        self.c_card_recheck.setEnabled(bool(topic.sources))
        kind='자동 추천' if opts.selection_mode=='auto' else '직접 선택'
        editorial=meta.get('editorial_preflight',{})
        warn_count=editorial.get('warnings',0)
        quality_label=f' · 편집 검토 경고 {warn_count}건 (결과 폴더 보고서)' if editorial else ''
        fact_note=' · 공식 근거 대조 '+meta.get('verification',{}).get('evidence_result','미실시')
        self.c_status.setText(f"{opts.count}장 생성 ({kind}) · 상태 {meta['review_state']}{quality_label}{fact_note} · 게시 전 사람 검수 필요")
        self.update_information_value_status()

    def update_information_value_status(self):
        if not self.carousel_folder or not hasattr(self,'c_value_status'):
            return
        try:
            import json
            data=json.loads((self.carousel_folder/'information_value_report.json').read_text(encoding='utf-8'))
            metric=data.get('practical_signals',{})
            summary=(f"1장: 관심 유도 / 2장 이후: 원고 {data['input_claims']}개 중 "
                     f"{data['displayed_claims']}개 항목 표시 · "
                     f"입력 정보 보존 {'확인' if data['retained_all_input_claims'] else '재검토 필요'} · "
                     f"실천/확인 신호 {metric.get('action_or_check',0)}개 · "
                     f"보강 검토 {len(data.get('warnings',[]))}건 (보고서 확인) · 사실 검증 아님")
            self.c_value_status.setText(summary)
        except (OSError, ValueError, KeyError):
            self.c_value_status.setText('이전 버전 결과물이거나 정보 충실도 보고서가 없어 수동 검토가 필요합니다.')

    def show_carousel_page(self):
        if not self.carousel_cards or not self.carousel_folder:return
        i=self.carousel_current;card=self.carousel_cards[i]
        self.c_title.setText(card.title)
        self.c_bullets.setPlainText('\n'.join(card.bullets))
        self.c_footnote.setText(card.footnote)
        meta=read_carousel(self.carousel_folder)[3]
        pix=QPixmap(str(self.carousel_folder/meta['files'][i]))
        if not pix.isNull():self.c_preview.setPixmap(pix.scaled(385,470,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        self.c_page.setText(f'{i+1} / {len(self.carousel_cards)}')

    def carousel_page(self,delta):
        if self.carousel_cards:
            self.carousel_current=(self.carousel_current+delta)%len(self.carousel_cards)
            self.show_carousel_page()

    def save_one_carousel(self):
        if not self.carousel_folder:return
        if read_carousel(self.carousel_folder)[3].get('evidence_pack'):
            QMessageBox.information(self,'출처 연동 카드 수정',
                '이 카드는 항목별 근거 자료팩에서 만들어졌습니다. 원고와 출처가 어긋나지 않도록 '
                '원본 JSON 자료팩을 수정한 후 「출처별 정보 자료팩(JSON)으로 제작」을 이용해 다시 제작해 주세요.')
            return
        i=self.carousel_current;old=self.carousel_cards[i]
        updated=Card(old.role,self.c_title.text().strip(),
                     [x.strip() for x in self.c_bullets.toPlainText().splitlines() if x.strip()],
                     self.c_footnote.text().strip())
        if not updated.title:
            QMessageBox.warning(self,'수정 실패','제목은 비울 수 없습니다.');return
        cards=list(self.carousel_cards);cards[i]=updated
        try:
            save_carousel(self.carousel_topic,self.carousel_options,user_dir()/'outputs',
                          cards=cards,existing=self.carousel_folder,only_index=i)
            self.carousel_cards=read_carousel(self.carousel_folder)[2];self.show_carousel_page()
            updated_meta=read_carousel(self.carousel_folder)[3]
            warn_count=updated_meta.get('editorial_preflight',{}).get('warnings',0)
            self.c_status.setText(f'{len(cards)}장 · 편집 검토 경고 {warn_count}건 (결과 폴더 보고서) · 게시 전 사실/시각 검수 필요')
            self.c_caption.setPlainText((self.carousel_folder/'instagram_caption.txt').read_text(encoding='utf-8-sig'))
            self.c_status.setText(self.c_status.text()+' · 기존 근거 대조 무효: 재검증 필요')
            self.c_fact_status.setText('카드 수정으로 기존 근거 검증은 무효입니다. 편집된 카드 문구를 별도로 재대조하세요.')
            self.last_fact_report=None
            self.c_suggestions.setEnabled(False)
            self.update_information_value_status()
            self.log(f'인스타 캐러셀 {i+1}번 카드만 재생성 완료 · 설명문/태그 동기화 · 재검증 필요')
        except Exception as exc:QMessageBox.warning(self,'카드 수정 실패',str(exc))

    def start_card_fact_check(self):
        """Explicit online review of final on-card copy; never auto-approve."""
        if not self.carousel_folder or not self.carousel_cards:return
        if self.busy or self.fact_thread is not None or self.card_fact_thread is not None:
            QMessageBox.information(self,'검사 진행 중','기존 작업이 끝난 후 다시 실행해 주세요.');return
        try:
            review_topic, detail = build_card_claims(self.carousel_topic,self.carousel_cards)
        except ValueError as exc:
            QMessageBox.warning(self,'검토할 문구 없음',str(exc));return
        if not review_topic.sources:
            QMessageBox.warning(self,'공식 URL 없음','카드에 연결된 공식기관 출처 URL이 없습니다.');return
        if QMessageBox.question(self,'편집된 카드 문구 온라인 재대조',
              '실제 카드에 표시된 문장으로 공식 HTTPS 페이지를 조회합니다.\n'
              '무료 공개 원문 조회이며 Google 유료 API/게시 기능은 사용하지 않습니다.\n'
              '결과는 사실 확인 완료가 아니라 검토용입니다. 실행할까요?',
              QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
              QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        snapshot=card_copy_fingerprint(self.carousel_cards)
        self.card_fact_snapshot=(str(self.carousel_folder),snapshot)
        self.c_card_recheck.setEnabled(False)
        self.c_status.setText('편집 카드 원문 조회 중... 게시/자동 승인 없음')
        thread=QThread(self);worker=FactEvidenceWorker(review_topic,detail)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self.on_card_fact_result)
        worker.done.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self.on_card_fact_finished)
        self.card_fact_thread=thread;self.card_fact_worker=worker
        thread.start()

    def on_card_fact_result(self,report):
        snap=self.card_fact_snapshot
        if not snap or not self.carousel_folder or str(self.carousel_folder)!=snap[0] or card_copy_fingerprint(self.carousel_cards)!=snap[1]:
            self.c_status.setText('조회 중 카드가 변경되어 결과를 폐기했습니다. 재검증 필요')
            return
        try:
            write_card_evidence_report(self.carousel_folder,report,snap[1])
            failed=sum(source.get('status')=='ERROR' for source in report.get('sources',[]))
            blocked=sum(claim.get('status')=='BLOCK' for claim in report.get('claims',[]))
            self.c_status.setText(f'편집 카드 원문 대조 {report.get("result","BLOCK")} · 차단 주장 {blocked}개 · URL 오류 {failed}개 · 사람이 검토해야 합니다 (게시 승인 아님)')
            self.log('편집 카드 원문 대조: '+report.get('result','BLOCK'))
            if report.get('result')=='BLOCK':
                QMessageBox.warning(self,'편집 카드 근거 미확인','카드 근거가 부족하거나 원문을 읽지 못했습니다. 게시 금지. 보고서를 확인하세요.')
        except Exception as exc:
            self.c_status.setText('편집 카드 재검증 기록 실패: '+str(exc))

    def on_card_fact_finished(self):
        self.card_fact_thread=None;self.card_fact_worker=None;self.card_fact_snapshot=None
        if hasattr(self,'c_card_recheck'):
            self.c_card_recheck.setEnabled(bool(self.carousel_folder and self.carousel_topic and self.carousel_topic.sources))

    def zoom_carousel(self):
        if not self.carousel_folder or not self.carousel_cards:return
        meta=read_carousel(self.carousel_folder)[3]
        file=self.carousel_folder/meta['files'][self.carousel_current]
        dialog=QDialog(self);dialog.setWindowTitle('카드 확대 미리보기')
        dialog.resize(560,760)
        box=QVBoxLayout(dialog)
        view=QLabel();view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix=QPixmap(str(file))
        if not pix.isNull():view.setPixmap(pix.scaled(500,675,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        box.addWidget(view)
        close=QPushButton('닫기');close.clicked.connect(dialog.accept);box.addWidget(close)
        dialog.exec()

    def open_carousel_folder(self):
        if self.carousel_folder:
            import subprocess
            if os.name=='nt':os.startfile(self.carousel_folder)
            elif sys.platform=='darwin':subprocess.Popen(['open',str(self.carousel_folder)])
            else:subprocess.Popen(['xdg-open',str(self.carousel_folder)])

    def tts_engine_changed(self, _index=None):
        google = self.tts_engine.currentData() != 'sapi'
        self.project_id.setEnabled(google)
        self.budget.setEnabled(google)
        self.voice.setEnabled(not google)
        self.update_voice_status()

    def restore_voice_preferences(self):
        prefs = load_preferences(settings_path(user_dir()))
        index = self.tts_engine.findData(prefs.get('voice_engine', DEFAULT_VOICE))
        self.tts_engine.setCurrentIndex(index if index >= 0 else 1)
        self.project_id.setText(prefs.get('google_project_id', ''))
        # Never restore budget, previous paid approval, or silent-preview off.
        self.budget.setValue(0.0)
        self.silent_box.setChecked(True)

    def persist_voice_preferences(self, *_):
        try:
            save_preferences(settings_path(user_dir()), self.tts_engine.currentData(),
                             self.project_id.text())
        except ValueError:
            # A partial project ID is not a valid setting. Allow user to finish typing.
            return
        except OSError as exc:
            self.log('음성 선택을 저장하지 못했습니다. 다음 실행 시 다시 선택하세요: ' + str(exc))
        self.update_voice_status()

    def update_voice_status(self, *_):
        if not hasattr(self, 'voice_status'):
            return
        engine = self.tts_engine.currentData()
        if self.silent_box.isChecked():
            status = '무료 무음 미리보기: 음성 생성·유료 Google 호출 없음 (음성 선택은 예약만 됨).'
        elif engine == 'sapi':
            status = '로컬 SAPI 실제 음성: 무료이나 기계음·발음 품질이 낮을 수 있습니다.'
        elif self.budget.value() <= 0:
            status = 'Google Neural2 유료 음성: 월간 상한 $0로 호출 차단. 실사용은 상한 조정과 요청별 승인이 필요합니다.'
        elif not self.project_id.text().strip():
            status = 'Google Neural2 유료 음성: Cloud 프로젝트 ID 필요. 제작 시 건별 예상 비용과 승인을 확인합니다.'
        else:
            status = 'Google Neural2 유료 음성 준비: 제작 시 요청별 예상 비용 안내 후 별도 승인을 받습니다.'
        self.voice_status.setText(status)

    def load_sample(self,index):
        s=self.samples[index]
        self.title_input.setText(s.title)
        self.points_input.setPlainText('\n'.join(s.points))
        self.sources_input.setPlainText('\n'.join(s.sources))
        self.kind_box.setCurrentText(s.kind)
        self.demo_box.setChecked(True)
        self.scripts.clear();self.consent.setChecked(False)
        self.log('샘플을 불러왔습니다. 시연용이며 최신 정보 검증은 수행되지 않았습니다.')

    def topic(self):
        return Topic(self.title_input.text().strip(),parse_points(self.points_input.toPlainText()),
                     [s.strip() for s in self.sources_input.toPlainText().splitlines() if s.strip()],
                     self.kind_box.currentText(),self.demo_box.isChecked())

    def make_plan(self,edited=None):
        fn=compose_shorts_plan if self.mode_box.currentIndex()==0 else compose_plan
        return fn(self.topic(),edited)

    def mode_changed(self,index):
        self.duration.setRange(30,35) if index==0 else self.duration.setRange(40,60)
        self.duration.setValue(32 if index==0 else 40)
        self.scripts.clear();self.consent.setChecked(False)
        self.log('제작 모드를 변경했습니다. 기본 원고 채우기로 원고를 확인하세요.')

    def edited_scripts(self):
        raw=self.scripts.toPlainText().strip()
        return [line.strip() for line in raw.splitlines() if line.strip()] if raw else None

    def fill_basic_draft(self):
        try:
            plan=self.make_plan()
            self.scripts.setPlainText('\n'.join(scene.narration for scene in plan.scenes))
        except Exception as err:
            QMessageBox.warning(self,'원고 확인 필요',str(err))

    def ask_ai(self):
        if self.mode_box.currentIndex()==0:
            QMessageBox.information(self,'AI 원고 모드 안내','선택형 AI 원고는 기존 5장면 모드에서 제공됩니다. 해당 모드를 선택해 주세요. API는 호출하지 않았습니다.')
            return
        topic=self.topic()
        status,warnings=verify_structure(topic)
        if status=='BLOCK':
            QMessageBox.warning(self,'검사 실패','\n'.join(warnings));return
        if not os.environ.get('OPENAI_API_KEY'):
            QMessageBox.warning(self,'API 키 미설정','환경 변수 OPENAI_API_KEY를 먼저 설정하세요. 이 버튼은 유료 API를 사용할 수 있습니다.')
            return
        response=QMessageBox.question(self,'유료 API 사용 승인',
            'OpenAI API를 호출하면 실제 이용 요금이 발생할 수 있습니다.\n모델: gpt-4.1-mini\n정확한 비용 상한은 여기서 보장되지 않습니다.\n이 1회 호출을 승인하시겠습니까?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if response!=QMessageBox.StandardButton.Yes:return
        self.set_busy(True)
        self.thread=QThread();self.worker=DraftWorker(topic,'gpt-4.1-mini')
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.complete.connect(self.on_ai_completed)
        self.worker.failed.connect(self.on_failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.done.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self.on_thread_finished)
        self.thread.start()
        self.log('AI API 원고 생성 요청 중 (사실 검증은 별도)')

    def on_ai_completed(self,scenes):
        if self.mode_box.currentIndex()==0:
            QMessageBox.information(self,'AI 원고 검토','AI 결과는 기존 5장면 원고입니다. 기존 모드로 전환하여 표시합니다. B형은 기본 원고 채우기를 이용하세요.')
            self.mode_box.setCurrentIndex(1)
        self.scripts.setPlainText('\n'.join(s.replace('\n',' ') for s in scenes))
        self.log('AI 원고가 입력되었습니다. 게시 전에 반드시 내용과 사실을 검토하세요.')

    def start_render(self):
        if not self.consent.isChecked():
            QMessageBox.warning(self,'사전 확인','내용 검토 확인에 체크해야 진행할 수 있습니다.');return
        topic=self.topic()
        try: plan=self.make_plan(self.edited_scripts())
        except Exception as e:QMessageBox.warning(self,'제작 차단',str(e));return
        warning='\n'.join(plan.warnings)
        if QMessageBox.question(self,'제작 전 확인',f'검사 상태: {plan.status}\n{warning}\n\n제작을 계속하시겠습니까?',
                   QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                   QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        engine=self.tts_engine.currentData()
        cloud_approved=False
        if not self.silent_box.isChecked() and engine.startswith('google'):
            from .cloud_tts import build_request, spending_this_month, ledger_file
            from .video import _wrap_subtitle
            from decimal import Decimal
            import re
            proj=self.project_id.text().strip()
            if not re.fullmatch(r'[a-z][a-z0-9-]{3,61}[a-z0-9]',proj):
                QMessageBox.warning(self,'Google Cloud 프로젝트 필요','Cloud 할당량 프로젝트 ID를 확인해 주세요. API 키는 입력하지 마세요.');return
            voice='ko-KR-Neural2-A' if engine=='google_neural2_a' else 'ko-KR-Neural2-C'
            speed=max(.8,min(1.2,1+self.rate.value()*.04))
            try:
                spec=build_request(plan.scenes,_wrap_subtitle,voice=voice,speaking_rate=speed)
                used=spending_this_month(ledger_file(user_dir()))
                if used+Decimal(spec['estimated_max_usd'])>Decimal(str(self.budget.value())):
                    raise PermissionError('월간 상한을 초과하거나 상한이 $0입니다. 월간 상한을 확인하세요.')
            except Exception as exc:
                QMessageBox.warning(self,'Google 요청 차단',str(exc));return
            message=(f"선택: {voice}\n호출: {spec['calls']}회\nSSML 상한 글자 수: {spec['billable_upper_chars']}\n"
                     f"이번 요청 최대 추정 ${spec['estimated_max_usd']} (무료분 반영 안 함)\n"
                     f"이 PC 이번 달 예약액: ${used} / 설정 한도: ${self.budget.value():.2f}\n\n"
                     '실제 요금은 프로젝트의 다른 사용량·Google 가격·과금 규칙에 따라 달라질 수 있습니다.\n'
                     '요청 실패 시에도 과금될 수 있어 한도 기록은 보수적으로 유지됩니다.\n'
                     '개별 요청 취소 후에도 네트워크 요청은 이미 접수되었을 수 있습니다.\n\n'
                     '이 1회 Google Cloud 유료 합성 API 호출을 승인하시겠습니까?')
            if QMessageBox.question(self,'Google Cloud TTS 비용 사전 승인',message,
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            cloud_approved=True
        self.cancel.clear();self.set_busy(True)
        self.thread=QThread();self.worker=RenderWorker(plan,user_dir()/'outputs',self.silent_box.isChecked(),self.cancel,{'target_seconds':self.duration.value(),'speech_rate':self.rate.value(),'speech_volume':self.volume.value(),'voice_name':self.voice.text().strip(), 'tts_engine':engine,'google_project':self.project_id.text().strip(),'cloud_limit_usd':self.budget.value(),'cloud_approved':cloud_approved,'cloud_user_dir':user_dir()}, self.carousel_spec() if self.include_carousel.isChecked() else None)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.log)
        self.worker.complete.connect(lambda folder:self.on_completed(plan,folder))
        self.worker.failed.connect(self.on_failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.done.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self.on_thread_finished)
        self.thread.start()

    def on_completed(self,plan,folder):
        self.last_output=Path(folder)
        try:self.store.save(plan,self.last_output,state='DEMO' if plan.topic.demo else 'REVIEW_REQUIRED')
        except Exception as e:self.log('작업 저장 실패: '+str(e))
        self.open_btn.setEnabled(True);self.copy_btn.setEnabled(True)
        photo=self.last_output/'instagram_1080x1350.png'
        pix=QPixmap(str(photo))
        if not pix.isNull(): self.preview.setPixmap(pix.scaled(self.preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        self.log('시연/검토용 출력 저장 완료. 사실 검증과 청취 검토 전에는 게시용 완료가 아닙니다.')
        if (self.last_output/'instagram'/'carousel_metadata.json').is_file():
            try:self.load_carousel_folder(self.last_output/'instagram')
            except Exception as exc:self.log('캐러셀 미리보기 불러오기 실패: '+str(exc))
        self.reload_history()

    def on_failed(self,error):
        self.log('오류: '+error)
        QMessageBox.critical(self,'작업을 완료하지 못했습니다',error)

    def request_cancel(self):
        self.cancel.set();self.log('중단 요청을 전달했습니다.')

    def on_thread_finished(self):
        self.thread=None;self.worker=None;self.set_busy(False)

    def set_busy(self,busy):
        self.busy=busy
        self.input_scroll.setEnabled(not busy)
        self.progress_bar.setRange(0,0 if busy else 1)
        self.render_btn.setEnabled(not busy);self.ai_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self.c_generate.setEnabled(not busy);self.c_regenerate.setEnabled(not busy)
        self.c_save_one.setEnabled(not busy)
        self.integrated_workflow_btn.setEnabled(not busy)
        self.one_click_001.setEnabled(not busy)
        self.one_click_google.setEnabled(not busy)

    def log(self,s):
        self.log_view.appendPlainText(s)
        if hasattr(self,'stage'):self.stage.setText(s.split(': ')[0] if len(s)>60 else s)

    def open_output(self):
        if self.last_output:
            import subprocess
            if os.name=='nt': os.startfile(self.last_output)
            elif sys.platform=='darwin':subprocess.Popen(['open',str(self.last_output)])
            else:subprocess.Popen(['xdg-open',str(self.last_output)])

    def copy_output(self):
        if self.last_output:QApplication.clipboard().setText(str(self.last_output))

    def reload_history(self):
        self.history_list.clear()
        for created,title,validation,folder,state in self.store.history():
            row=QListWidgetItem(f'{created}  |  {validation}  |  {title}\n{folder}')
            self.history_list.addItem(row)

    def closeEvent(self,event):
        if self.busy or self.fact_thread is not None or self.card_fact_thread is not None or self.draft_thread is not None:
            QMessageBox.information(self,'작업 중','진행 중인 작업이 끝난 뒤 종료해 주세요.')
            self.cancel.set()
            event.ignore()
        else:event.accept()


def main():
    app=QApplication(sys.argv)
    app.setFont(QFont('Malgun Gothic',10))
    win=MainWindow();win.show()
    sys.exit(app.exec())
