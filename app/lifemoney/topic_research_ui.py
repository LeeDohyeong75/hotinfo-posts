"""Standalone review dialog for Pilot 19; network is opt-in, no hidden auto-publishing."""
from __future__ import annotations

from pathlib import Path
import json
import uuid

from PySide6.QtCore import QObject, QThread, Signal, Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,
                               QPlainTextEdit,QPushButton,QScrollArea,QWidget,QCheckBox,
                               QMessageBox,QGroupBox,QApplication)

from .topic_research import profile_for, research_official_sources, make_review_brief, find_public_official_candidates
from .brief_builder import build_pack_from_brief


class OfficialResearchWorker(QObject):
    complete=Signal(dict)
    failed=Signal(str)
    finished=Signal()

    def __init__(self,topic,urls):
        super().__init__();self.topic=topic;self.urls=urls

    def run(self):
        try:self.complete.emit(research_official_sources(self.topic,self.urls))
        except Exception as exc:self.failed.emit(str(exc))
        finally:self.finished.emit()


class OfficialSearchWorker(QObject):
    complete=Signal(dict)
    failed=Signal(str)
    finished=Signal()

    def __init__(self,topic):
        super().__init__();self.topic=topic

    def run(self):
        try:self.complete.emit(find_public_official_candidates(self.topic))
        except Exception as exc:self.failed.emit(str(exc))
        finally:self.finished.emit()


class TopicResearchDialog(QDialog):
    def __init__(self, parent=None, *, output_folder:Path, on_pack_ready=None):
        super().__init__(parent)
        self.setWindowTitle('LifeMoney · 주제별 공식자료 조사·원고 검토 · Pilot 20')
        self.resize(820,580)
        self.setSizeGripEnabled(True)
        self.setStyleSheet('QPushButton { padding:6px 8px; }')
        self.output_folder=Path(output_folder)
        self.on_pack_ready=on_pack_ready
        self.thread=None;self.worker=None;self.report=None;self.editors=[]
        window_layout=QVBoxLayout(self)
        window_layout.setContentsMargins(8,8,8,8);window_layout.setSpacing(6)
        self.page_scroll=QScrollArea();self.page_scroll.setWidgetResizable(True)
        body=QWidget();outer=QVBoxLayout(body);outer.setSpacing(7)
        outer.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.page_scroll.setWidget(body);window_layout.addWidget(self.page_scroll,1)
        heading=QLabel('주제 → 공식 URL 지정 → 원문 발췌 → 직접 선택 → 검토용 카드 제작')
        heading.setWordWrap(True);heading.setStyleSheet('font-size:15px;font-weight:700;')
        outer.addWidget(heading)
        note=QLabel('공식문서 검색엔진·LLM 자동 검증 기능이 아닙니다. 추천 URL은 시작용 예시이며, 직접 승인한 1~3개 주소만 조회합니다.\n'
                    '원문 자동 발췌는 게시 승인이나 최신 사실 검증을 의미하지 않습니다. 비용과 자동 발행 없음.')
        note.setWordWrap(True);note.setStyleSheet('color:#3F5975;background:#EEF5FB;padding:9px;')
        outer.addWidget(note)
        outer.addWidget(QLabel('① 카드뉴스 주제'))
        self.topic=QLineEdit();self.topic.setPlaceholderText('예: 매달 내는 휴대폰 통신비, 줄일 수 있는 항목');outer.addWidget(self.topic)
        self.search_terms=QLineEdit();self.search_terms.setPlaceholderText('추가 검색어 (선택): 예 복지할인, 다자녀 · 기존 원문/주제는 유지')
        outer.addWidget(self.search_terms)
        row=QHBoxLayout()
        self.examples=QPushButton('주제에 맞는 공식 URL 예시 채우기')
        self.examples.clicked.connect(self.fill_examples)
        row.addWidget(self.examples)
        self.web_search=QPushButton('공식 URL 후보 웹 검색 · 선택 필수')
        self.web_search.clicked.connect(self.search_links)
        row.addWidget(self.web_search);row.addStretch();outer.addLayout(row)
        outer.addWidget(QLabel('② 승인할 공식 HTTPS URL (한 줄에 하나 · 최대 3개)'))
        self.urls=QPlainTextEdit();self.urls.setPlaceholderText('https://www.smartchoice.or.kr/...')
        self.urls.setFixedHeight(66);outer.addWidget(self.urls)
        self.read_btn=QPushButton('공식 원문 읽고 실용 문장 후보 찾기 · 무료')
        self.read_btn.clicked.connect(self.read_sources);outer.addWidget(self.read_btn)
        self.status=QLabel('대기 중 · 원문 수집 전');self.status.setWordWrap(True)
        outer.addWidget(self.status)
        # One page scroll contains instructions, diagnostics and all candidates.
        # The action rows below it never move out of the window.
        self.scroll=self.page_scroll
        self.items_widget=QWidget();self.items_layout=QVBoxLayout(self.items_widget)
        outer.addWidget(self.items_widget)
        review_actions=QHBoxLayout()
        self.view_all_btn=QPushButton('후보 전체 보기')
        self.view_all_btn.clicked.connect(self.show_all_candidates)
        self.copy_all_btn=QPushButton('후보 전체 복사')
        self.copy_all_btn.clicked.connect(self.copy_all_candidates)
        review_actions.addWidget(self.view_all_btn)
        review_actions.addWidget(self.copy_all_btn)
        window_layout.addLayout(review_actions)
        self.select_note=QLabel('③ 수집한 원문을 직접 확인하고 필요한 항목만 체크하세요. 제목·본문 편집 가능(수정 시 재검토 필수).')
        self.select_note.setWordWrap(True);outer.addWidget(self.select_note)
        buttons=QHBoxLayout()
        self.export_btn=QPushButton('선택 항목 → 검토용 JSON 저장')
        self.export_btn.clicked.connect(lambda:self.save_selected(False));self.export_btn.setEnabled(False)
        self.create_btn=QPushButton('선택 항목 → 승인 디자인 카드 제작')
        self.create_btn.clicked.connect(lambda:self.save_selected(True));self.create_btn.setEnabled(False)
        buttons.addWidget(self.export_btn);buttons.addWidget(self.create_btn)
        window_layout.addLayout(buttons)
        # Secondary operations remain available in a separate dialog instead of
        # consuming the limited vertical space of a 14-inch screen.
        self.tools_dialog=QDialog(self)
        self.tools_dialog.setWindowTitle('LifeMoney · 추가 조사 및 진단 도구')
        self.tools_dialog.resize(570,510)
        tools_outer=QVBoxLayout(self.tools_dialog)
        tools_scroll=QScrollArea();tools_scroll.setWidgetResizable(True)
        tools_body=QWidget();tools=QVBoxLayout(tools_body)
        tools_scroll.setWidget(tools_body);tools_outer.addWidget(tools_scroll,1)
        self.candidate_diag_btn=QPushButton('후보 추출·탈락 진단 복사')
        self.candidate_diag_btn.clicked.connect(self.copy_candidate_diagnostics);tools.addWidget(self.candidate_diag_btn)
        self.gap_btn=QPushButton('부족한 근거 확인')
        self.gap_btn.clicked.connect(self.show_gaps);tools.addWidget(self.gap_btn)
        self.diagnostics_btn=QPushButton('검색 진단 보기');self.diagnostics_btn.clicked.connect(self.show_search_diagnostics);tools.addWidget(self.diagnostics_btn)
        self.fallback_btn=QPushButton('대체 무료 검색 · 기본 브라우저');self.fallback_btn.clicked.connect(self.open_fallback_search);self.fallback_btn.setEnabled(False);tools.addWidget(self.fallback_btn)
        self.import_link_btn=QPushButton('브라우저에서 찾은 공식 URL 선택');self.import_link_btn.clicked.connect(self.import_browser_link);tools.addWidget(self.import_link_btn)
        self.extra_search=QPushButton('추가 공식자료 무료 검색')
        self.extra_search.clicked.connect(self.search_extra);tools.addWidget(self.extra_search)
        self.extra_read=QPushButton('선택한 자료 추가 읽기')
        self.extra_read.clicked.connect(self.read_extra);tools.addWidget(self.extra_read)
        tool_row=QHBoxLayout()
        self.retry_search=QPushButton('다른 공식 문서 재검색');self.retry_search.clicked.connect(lambda:self.search_extra(exclude_failed=True))
        self.paste_source=QPushButton('브라우저 원문 붙여넣기');self.paste_source.clicked.connect(self.paste_browser_source)
        tool_row.addWidget(self.retry_search);tool_row.addWidget(self.paste_source);tools.addLayout(tool_row)
        tools.addStretch()
        tools_close=QPushButton('닫기');tools_close.clicked.connect(self.tools_dialog.hide);tools_outer.addWidget(tools_close)
        self.tools_btn=QPushButton('추가 조사·진단')
        self.tools_btn.setToolTip('추가 조사 · 근거 확인 · 검색 진단 도구 열기')
        self.tools_btn.clicked.connect(self.tools_dialog.show)
        review_actions.addWidget(self.tools_btn)
        self.discovery_metadata={}
        self.recommended_urls=[];self.pending_append=False;self.pending_search=False
        self.gap_status=QLabel('근거 상태: BLOCK · 원문 수집 전');self.gap_status.setWordWrap(True);outer.addWidget(self.gap_status)
        self.review_checks={}
        from .evidence_gaps import FIELDS
        from PySide6.QtWidgets import QGridLayout
        row=QGridLayout()
        for index,(key,label) in enumerate(FIELDS.items()):
            cb=QCheckBox(label+' 원문 확인');cb.toggled.connect(self.refresh_gap_status)
            row.addWidget(cb,index//3,index%3);self.review_checks[key]=cb
        outer.addLayout(row)
        outer.addStretch()
        self._clear_candidates()
        self.topic.textEdited.connect(self.clear_stale_review)
        from .compact_ui import enable_compact_window
        enable_compact_window(self,(820,580))
        enable_compact_window(self.tools_dialog,(560,460))

    def _candidate_copy_text(self):
        if not self.editors:
            return ''
        sections=[]
        for index,(candidate,checkbox,heading,detail) in enumerate(self.editors,1):
            scores=candidate.get('scores',{})
            sections.append('\n'.join([
                f'[{index:02}] 선택: {"예" if checkbox.isChecked() else "아니오"}',
                '제목: '+heading.text(),
                '원문: '+candidate.get('original',''),
                '편집 본문: '+detail.toPlainText(),
                '출처: '+candidate.get('source_url',''),
                '원문 문맥: '+candidate.get('parent_original',''),
                '평가점수(사실검증 아님): '+json.dumps(scores,ensure_ascii=False),
                '추가 검토: '+' / '.join(candidate.get('additional_checks',[])),
            ]))
        return ('LifeMoney 공식자료 문장 후보 — 자동 사실검증 아님\n\n'
                +'\n\n'.join(sections))

    def copy_candidate_diagnostics(self):
        diagnostics=(self.report or {}).get('candidate_diagnostics',[])
        if not diagnostics:
            QMessageBox.information(self,'진단 없음','공식 원문 읽기 후 이용해 주세요.')
            return
        contents={'topic':(self.report or {}).get('topic',''),
                  'candidate_count':len((self.report or {}).get('candidates',[])),
                  'diagnostics':diagnostics,
                  'note':'규칙 기반 후보 제외 기록이며 사실검증/최신성 판정이 아닙니다.'}
        QApplication.clipboard().setText(json.dumps(contents,ensure_ascii=False,indent=2))
        QMessageBox.information(self,'복사 완료','후보 탈락 사유와 예시를 복사했습니다. 채팅에 붙여넣을 수 있어요.')

    def copy_all_candidates(self):
        content=self._candidate_copy_text()
        if not content:
            QMessageBox.information(self,'후보 없음','원문을 읽어 후보를 만든 뒤 이용해 주세요.')
            return
        QApplication.clipboard().setText(content)
        QMessageBox.information(self,'복사 완료',
                                f'후보 {len(self.editors)}개를 클립보드에 복사했습니다. 메모장이나 채팅에 붙여넣을 수 있어요.')

    def show_all_candidates(self):
        if not self.editors:
            QMessageBox.information(self,'후보 없음','원문을 읽어 후보를 만든 뒤 이용해 주세요.')
            return
        dialog=QDialog(self)
        dialog.setWindowTitle('LifeMoney · 후보 전체 보기 / 편집 / 선택')
        screen=self.screen() or QApplication.primaryScreen()
        available=screen.availableGeometry() if screen is not None else None
        if available is not None:
            dialog.resize(min(1000,max(500,available.width()-35)),
                          min(790,max(400,available.height()-55)))
        else:
            dialog.resize(900,650)
        layout=QVBoxLayout(dialog)
        note=QLabel('선택과 제목·본문 수정은 원래 창에 바로 반영됩니다. 현재성·자격·금액은 별도 검토가 필요합니다.')
        note.setWordWrap(True)
        layout.addWidget(note)
        area=QScrollArea();area.setWidgetResizable(True)
        content=QWidget();inside=QVBoxLayout(content)
        for index,(candidate,original_checkbox,original_heading,original_detail) in enumerate(self.editors,1):
            box=QGroupBox(f'{index:02} · {candidate.get("source_id","")}')
            form=QVBoxLayout(box)
            selected=QCheckBox('이 후보 선택 (게시 전 재검토)')
            selected.setChecked(original_checkbox.isChecked())
            selected.toggled.connect(original_checkbox.setChecked)
            form.addWidget(selected)
            form.addWidget(QLabel('카드 항목 제목'))
            heading=QLineEdit(original_heading.text())
            heading.textChanged.connect(original_heading.setText)
            heading.textChanged.connect(self.invalidate_gap_review)
            form.addWidget(heading)
            form.addWidget(QLabel('본문 · 원문 그대로 또는 직접 편집'))
            detail=QPlainTextEdit(original_detail.toPlainText())
            detail.setMinimumHeight(100)
            detail.textChanged.connect(lambda d=detail,o=original_detail: o.setPlainText(d.toPlainText()))
            form.addWidget(detail)
            context=QPlainTextEdit('원문: '+candidate.get('original','')
                +'\n문맥: '+candidate.get('parent_original','')
                +'\n출처: '+candidate.get('source_url','')
                +'\n평가(사실검증 아님): '+json.dumps(candidate.get('scores',{}),ensure_ascii=False)
                +'\n추가 검토: '+' / '.join(candidate.get('additional_checks',[])))
            context.setReadOnly(True)
            context.setMinimumHeight(145)
            form.addWidget(context)
            inside.addWidget(box)
        inside.addStretch()
        area.setWidget(content)
        layout.addWidget(area,1)
        actions=QHBoxLayout()
        copy=QPushButton('후보 전체 복사');copy.clicked.connect(self.copy_all_candidates)
        close=QPushButton('닫기 · 변경 내용 유지');close.clicked.connect(dialog.accept)
        actions.addWidget(copy);actions.addWidget(close);layout.addLayout(actions)
        from .compact_ui import enable_compact_window
        enable_compact_window(dialog,(820,580))
        dialog.setSizeGripEnabled(True)
        dialog.exec()

    def clear_stale_review(self,*args):
        self.last_search_result=None;self.fallback_btn.setEnabled(False)
        self.report=None;self.recommended_urls=[]
        self._clear_candidates()
        self.gap_status.setText('근거 상태: BLOCK · 주제가 변경되어 재조회 필요')
        for cb in self.review_checks.values():cb.blockSignals(True);cb.setChecked(False);cb.blockSignals(False)

    def fill_examples(self):
        found=profile_for(self.topic.text())
        if not found:
            QMessageBox.information(self,'준비된 공식 URL 없음',
                '이 주제는 등록된 공식 URL 예시가 아직 없습니다.\n'
                '직접 확인한 공식기관 HTTPS URL 1~3개를 입력해 주세요.\n'
                '자동 웹 검색은 제공하지 않습니다.')
            return
        if self.urls.toPlainText().strip():
            if QMessageBox.question(self,'기존 URL 교체','현재 URL 입력란을 예시 주소로 바꿀까요?',
                  QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                  QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.urls.setPlainText('\n'.join(item[1] for item in found))
        self.status.setText('공식 URL 예시가 채워졌습니다. 주소를 확인한 뒤 조회를 승인해 주세요.')

    def search_links(self):
        if self.thread is not None:return
        topic=self.topic.text().strip()
        if self.pending_search and self.report:
            from .evidence_gaps import analyze_gaps
            topic=(self.report['topic']+' '+' '.join(analyze_gaps(self.report,{key:cb.isChecked() for key,cb in self.review_checks.items()})['missing']))[:90]
        if self.search_terms.text().strip():topic=topic[:60]+' | '+self.search_terms.text().strip()[:27]
        if not 4<=len(topic)<=90:
            QMessageBox.warning(self,'주제 입력','검색할 주제를 4~90자로 입력해 주세요.');return
        if QMessageBox.question(self,'외부 검색엔진 사용 승인',
            '검색할 주제가 Bing에 전송됩니다(최대 4회, 제한 재시도 포함).\n'
            '공식 도메인 결과 링크만 후보로 표시하며, 링크의 내용은 아직 읽지 않습니다.\n'
            '검색 엔진에서 RSS가 차단될 수 있습니다. 검색할까요?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.topic.setEnabled(False);self.urls.setEnabled(False)
        self.web_search.setEnabled(False)
        self.status.setText('공식기관 URL 후보를 검색 중입니다. 검색 결과는 사실 근거가 아닙니다.')
        self.thread=QThread(self)
        self.worker=OfficialSearchWorker(topic)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.complete.connect(self.search_complete)
        self.worker.failed.connect(self.read_failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self._worker_finished)
        self.thread.start()

    def search_complete(self, result):
        # QDialog.exec runs a nested event loop: thread.finished may arrive here.
        additional_search = self.pending_search
        try:
            self._show_search_results(result, additional_search)
        finally:
            self.pending_search=False

    def _show_search_results(self, result, additional_search):
        from .research_support import rank_results
        context=self.report if additional_search else {'topic':self.topic.text()}
        if additional_search:
            context={**context,'discovery_excluded_urls':getattr(self,'search_excluded_urls',[])}
        result=rank_results(result,context)
        self.fallback_btn.setEnabled(bool(result.get('fallback')))
        self.last_search_result=result
        self.diagnostic_save_error=''
        try:
            folder=self.output_folder/'search_diagnostics';folder.mkdir(parents=True,exist_ok=True)
            target=folder/('search_'+uuid.uuid4().hex+'.json')
            target.write_text(json.dumps(result['diagnostics'],ensure_ascii=False,indent=2),encoding='utf-8')
            self.last_diagnostic_path=target
        except OSError as exc:
            self.last_diagnostic_path=None;self.diagnostic_save_error='진단 파일 저장 실패: '+str(exc)
        # A duplicated search hit must not count as another selected source.
        links=list({r['url']:r for r in result.get('results',[])}.values())
        if not links:
            self.status.setText('관련 공식자료를 찾지 못했습니다. 적합한 결과 0건입니다. '+result['diagnostics']['summary']+' 추가 검색어 변경 또는 검색 진단 보기를 이용하세요. '
                                +' / '.join(result.get('errors',[]))+' '+self.diagnostic_save_error
                                +' / '.join(x['reason'] for x in result.get('excluded_results',[]) if x.get('review_required')))
            return
        chooser=QDialog(self);chooser.setWindowTitle('공식 링크 후보 선택 · 최대 3곳');chooser.resize(780,580)
        layout=QVBoxLayout(chooser)
        note=QLabel('검색 링크만 발견한 상태입니다. 출처의 사실 여부는 확인하지 않았습니다.\n'
                    '공식기관 URL을 눈으로 확인하고 최대 3개만 선택하세요.')
        note.setWordWrap(True);layout.addWidget(note)
        checks=[]
        scroll=QScrollArea();scroll.setWidgetResizable(True);inner=QWidget();inside=QVBoxLayout(inner)
        for candidate in links:
            cb=QCheckBox(candidate['title']+'\n'+candidate['institution']+' · '+candidate['url']+'\n'+candidate['reason']+' · 기준일 미확인');cb.setToolTip('제목·URL 기반 추정입니다. 원문 수집 전에는 근거가 아닙니다.')
            inside.addWidget(cb);checks.append((cb,candidate))
        inside.addStretch();scroll.setWidget(inner);layout.addWidget(scroll)
        choose=QPushButton('선택한 URL 입력란에 반영')
        def commit():
            selected=[c['url'] for cb,c in checks if cb.isChecked()]
            if not 1<=len(selected)<=3:
                QMessageBox.warning(chooser,'선택 수 확인','공식 문서 URL을 1~3개만 선택해 주세요.');return
            self.discovery_metadata.update({c['url']:c for cb,c in checks if cb.isChecked()})
            if additional_search:
                self.recommended_urls=selected
                self.status.setText('추가 읽기 대기: '+' / '.join(selected))
                chooser.accept();return
            self.urls.setPlainText('\n'.join(selected))
            self.status.setText(f'{len(selected)}개 후보 URL 반영. 원문 조회 버튼에서 다시 인터넷 접속을 승인해야 합니다.')
            chooser.accept()
        choose.clicked.connect(commit);layout.addWidget(choose);chooser.exec()

    def show_search_diagnostics(self):
        result=getattr(self,'last_search_result',None)
        if not result or 'diagnostics' not in result:
            QMessageBox.information(self,'검색 진단','검색을 먼저 실행하세요.');return
        diag=result['diagnostics'];counts=diag['excluded_counts']
        dialog=QDialog(self);dialog.setWindowTitle('검색 진단 · 원본 후보와 제외 사유');dialog.resize(820,620)
        layout=QVBoxLayout(dialog)
        note=QLabel(diag['summary']+'\n검색 결과는 원문 근거가 아닙니다. 일부 요청 실패는 상세 기록에서 확인하세요.')
        note.setWordWrap(True);layout.addWidget(note)
        flow=QLabel(f"요청 {diag['request_count']}회 (전송·형식 정상 {diag['successful_requests']}, 실패 {diag['failed_requests']}) → 원본 {diag['raw_result_count']}건\n"
                    f"검색 내용 유효 요청 {diag.get('content_successful_requests',0)}회 / 무관 응답 {diag.get('irrelevant_response_count',0)}회\n"
                    f"보안 제외 {counts['security']} / 기관 제외 {counts['institution']} / 관련성 제외 {counts['relevance']} / 중복 {counts['duplicate']} / 응답 부적합 제외 {counts.get('response_irrelevant',0)}\n"
                    f"재검색 제외 {counts['retry_exclusion']} / 개수 제한 {counts['limit']} → 최종 {diag['final_result_count']}건")
        flow.setWordWrap(True);layout.addWidget(flow)
        detail=QPlainTextEdit();detail.setReadOnly(True);detail.setPlainText(json.dumps(diag,ensure_ascii=False,indent=2));layout.addWidget(detail)
        location=QLabel(str(getattr(self,'last_diagnostic_path',''))+' '+getattr(self,'diagnostic_save_error',''));location.setWordWrap(True);layout.addWidget(location)
        close=QPushButton('닫기');close.clicked.connect(dialog.accept);layout.addWidget(close);dialog.exec()

    def open_fallback_search(self):
        if self.thread is not None:return
        result=(getattr(self,'last_search_result',None) or {})
        fallback=result.get('fallback')
        if not fallback:return
        if QMessageBox.question(self,'다른 무료 검색 열기',
            '기본 브라우저에서 Google 검색을 엽니다. 검색어가 Google에 전송됩니다.\n'
            +fallback['query']+'\n자동 수집하지 않습니다. 검색 후 공식 문서의 제목과 URL을 직접 선택하세요.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        opened=QDesktopServices.openUrl(QUrl(fallback['url']))
        fallback['status']='BROWSER_OPEN_REQUESTED' if opened else 'BROWSER_OPEN_FAILED'
        fallback['search_success_verified']=False
        result['diagnostics']['fallback']=dict(fallback)
        self.persist_search_diagnostics()
        self.status.setText('브라우저 열기를 요청했습니다. 결과는 아직 수집·검증되지 않았습니다. 공식 문서에서 제목과 URL을 복사한 뒤 브라우저에서 찾은 공식 URL 선택을 누르세요.' if opened else '브라우저를 열지 못했습니다. 검색 진단의 대체 검색 주소를 직접 열어주세요.')

    def persist_search_diagnostics(self):
        try:
            path=getattr(self,'last_diagnostic_path',None)
            if path:path.write_text(json.dumps(self.last_search_result['diagnostics'],ensure_ascii=False,indent=2),encoding='utf-8')
        except OSError as exc:self.diagnostic_save_error='진단 기록 저장 실패: '+str(exc)

    def import_browser_link(self):
        if self.thread is not None:return
        from .candidate_context import browser_context, inspect_candidate
        try:context=browser_context(self.topic.text(),self.report)
        except ValueError as exc:
            QMessageBox.warning(self,'주제 확인',str(exc));return
        dialog=QDialog(self);dialog.setWindowTitle('브라우저에서 직접 확인한 공식 문서');layout=QVBoxLayout(dialog)
        topic_note=QLabel('판정 주제: '+context['topic']);topic_note.setWordWrap(True);layout.addWidget(topic_note)
        title=QLineEdit();title.setPlaceholderText('실제 문서 제목 그대로');layout.addWidget(title)
        url=QLineEdit();url.setPlaceholderText('브라우저 주소창의 최종 공식 HTTPS URL');layout.addWidget(url)
        confirm=QCheckBox('해당 문서에서 제목과 URL을 직접 확인했습니다.');layout.addWidget(confirm)
        button=QPushButton('후보 검사 및 선택');layout.addWidget(button)
        def commit():
            if not confirm.isChecked():QMessageBox.warning(dialog,'확인 필요','문서 제목과 URL을 직접 확인해 주세요.');return
            from .research_support import rank_results
            from .fact_verification import validated_url
            try:context=browser_context(self.topic.text(),self.report)
            except ValueError as exc:QMessageBox.warning(dialog,'주제 확인',str(exc));return
            diagnostic=inspect_candidate(context['topic'],title.text().strip(),url.text().strip(),
                visible_topic=self.topic.text(),report_topic=(self.report or {}).get('topic'))
            self.last_browser_diagnostic=diagnostic
            try:
                folder=self.output_folder/'search_diagnostics';folder.mkdir(parents=True,exist_ok=True)
                self.last_browser_diagnostic_path=folder/('browser_'+uuid.uuid4().hex+'.json')
                self.last_browser_diagnostic_path.write_text(json.dumps(diagnostic,ensure_ascii=False,indent=2),encoding='utf-8')
                saved_note='\n진단 기록: '+str(self.last_browser_diagnostic_path)
            except OSError as exc:saved_note='\n진단 기록 저장 실패: '+str(exc)
            if diagnostic['security']=='REJECTED':
                QMessageBox.warning(dialog,'URL 확인',diagnostic['reason']+saved_note);return
            result=rank_results({'results':[{'title':title.text().strip(),'url':url.text().strip(),
                    'method':'USER_BROWSER_LINK_UNVERIFIED','engine':'USER_BROWSER'}]},context)
            if not result['results']:
                QMessageBox.warning(dialog,'후보 제외',' / '.join(x['reason'] for x in result['excluded_results'])+'\n판정 주제: '+context['topic']+'\n분류: '+diagnostic['topic_family']+' / 호스트: '+str(diagnostic.get('hostname',''))+saved_note);return
            selected=result['results'][0]
            self.discovery_metadata[selected['url']]=selected
            if self.report:self.recommended_urls=[selected['url']]
            else:self.urls.setPlainText(selected['url'])
            self.status.setText('브라우저 선택 URL 확인 완료 · '+selected['topic_assessment']+' · 원문과 기준일은 미확인입니다. 원문 읽기 버튼에서 별도 승인하세요.')
            previous=(getattr(self,'last_search_result',None) or {})
            if 'diagnostics' in previous:
                previous['diagnostics'].setdefault('manual_browser_selections',[]).append(selected)
                self.persist_search_diagnostics()
            dialog.accept()
        button.clicked.connect(commit);layout.addWidget(button);dialog.exec()

    def read_sources(self):
        if self.thread is not None:return
        topic=self.topic.text().strip()
        urls=[s.strip() for s in self.urls.toPlainText().splitlines() if s.strip()]
        try:
            from .topic_research import clean_urls
            if len(topic)<4 or len(topic)>90:raise ValueError('주제를 4~90자로 입력해 주세요.')
            urls=clean_urls(urls)
        except Exception as exc:
            QMessageBox.warning(self,'입력 확인',str(exc));return
        if QMessageBox.question(self,'인터넷 연결 승인',
            '다음 공식 HTTPS 주소만 조회합니다.\n\n'+'\n'.join(urls)+
            '\n\n최대 3회 외부 접속 · 유료 AI 없음 · 자동 사실검증/게시 없음. 진행할까요?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self._clear_candidates();self.report=None
        self.topic.setEnabled(False);self.urls.setEnabled(False)
        self.read_btn.setEnabled(False);self.examples.setEnabled(False);self.web_search.setEnabled(False)
        self.status.setText('공식 문서 접속 중입니다. 조회 실패한 주소는 오류로 따로 표시합니다.')
        self.thread=QThread(self)
        self.worker=OfficialResearchWorker(topic,urls)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.complete.connect(self.read_complete)
        self.worker.failed.connect(self.read_failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self._worker_finished)
        self.thread.start()

    def _worker_finished(self):
        self.pending_append=False
        self.thread=None;self.worker=None
        self.topic.setEnabled(True);self.urls.setEnabled(True)
        self.read_btn.setEnabled(True);self.examples.setEnabled(True);self.web_search.setEnabled(True)

    def read_failed(self,message):
        self.pending_search=False
        self.status.setText('원문 조사 실패: '+message)
        QMessageBox.warning(self,'공식자료 조회 실패',message)

    def _clear_candidates(self):
        while self.items_layout.count():
            item=self.items_layout.takeAt(0)
            if item.widget():item.widget().deleteLater()
        self.editors=[]
        self.items_layout.addStretch()
        self.export_btn.setEnabled(False)
        self.create_btn.setEnabled(False)

    def read_complete(self,report:dict):
        saved={(c['source_url'],c['original']):(cb.isChecked(),heading.text(),detail.toPlainText()) for c,cb,heading,detail in self.editors} if self.pending_append else {}
        if saved:
            report.setdefault('editor_history',[]).append([{'url':k[0],'original':k[1],'selected':v[0],'heading':v[1],'detail':v[2]} for k,v in saved.items()])
        self.pending_append=False
        self.recommended_urls=[]
        self._clear_candidates()
        for cb in self.review_checks.values():cb.blockSignals(True);cb.setChecked(False);cb.blockSignals(False)
        for record in report.get('source_records',[]):
            metadata=self.discovery_metadata.get(record['url'])
            if metadata:record['discovery_title']=metadata['title']
        self.report=report
        self.refresh_gap_status()
        successes=len(report.get('source_records',[]));failures=len(report.get('errors',[]))
        parts=[f'공식자료 {successes}곳 읽음 · 문장 후보 {len(report.get("candidates",[]))}개 · 오류 {failures}곳',
               '※ 자동 사실검증 결과가 아닙니다. 각 후보의 전체 원문과 최신 조건을 검토하세요.']
        from .research_support import failure_info
        for err in report.get('errors',[]):
            info=failure_info(err['error']);err['failure_info']=info
            parts.append('실패 ['+info['code']+'] '+err['url']+': '+info['message']+'\n'+info['advice'])
        if report.get('candidate_diagnostics'):
            for diag in report['candidate_diagnostics']:
                counts=sorted(diag.get('rejection_counts',{}).items(),key=lambda row:-row[1])
                summary=', '.join(f'{reason} {count}' for reason,count in counts[:4]) or '품질 필터 탈락 없음'
                parts.append(f"후보 진단 {diag.get('source_id','')}: 검토 {diag.get('excerpts_examined',0)}개 · 적합 {diag.get('eligible_before_merge',0)}개 · 최종 {diag.get('returned',0)}개 · 장문 구간 {diag.get('overlong_sections',0)}개\n주요 제외: {summary}")
            if any(d.get('html_structure_preserved') for d in report['candidate_diagnostics']):
                parts.append('※ HTML 문단·목록 경계를 추가로 활용했습니다. 오래된 혜택·누락된 조건은 자동 사실검증되지 않습니다.')
            else:
                parts.append('※ HTML 구조 데이터가 없어 평문 기준으로 분석했습니다.')
        if report.get('manual_source_review_required'):parts.append('브라우저 복사 원문 포함 · 원문 동일성 미검증으로 WARN 유지')
        self.status.setText('\n'.join(parts))
        if report.get('status')!='REVIEW_REQUIRED':
            self.status.setText(self.status.text()+'\n실용 정보 후보 부족: 짧은 공식 안내문이나 다른 공식 URL을 추가해 주세요.')
            return
        self.items_layout.takeAt(self.items_layout.count()-1) # remove empty stretch
        for num,c in enumerate(report['candidates'],1):
            group=QGroupBox(f'{num:02} · {c["source_id"]} · {c["source_url"]}')
            l=QVBoxLayout(group)
            cb=QCheckBox('이 원문을 카드에 반영 (게시 전 재검토)')
            l.addWidget(cb)
            l.addWidget(QLabel('카드 항목 제목'))
            heading=QLineEdit(c['heading']);l.addWidget(heading)
            l.addWidget(QLabel('본문 문장 · 140자 제한 (원문 그대로가 기본값)'))
            detail=QPlainTextEdit(c['original']);detail.setFixedHeight(72);l.addWidget(detail)
            source=QLabel('원문 문맥: '+c['parent_original'])
            source.setTextFormat(Qt.TextFormat.PlainText)
            source.setWordWrap(True);source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            source.setStyleSheet('color:#64748B;font-size:11px;')
            l.addWidget(source)
            scores=c.get('scores',{})
            info=QLabel('핵심 사실: '+c.get('key_fact',c['original'])+'\n실제 행동 안내(원문): '+c.get('action_guidance',c['original'])+
                        '\n규칙 기반 평가(사실 확률 아님): '+' / '.join(label+': '+str(scores.get(key,'미평가')) for key,label in [('topic_relevance','관련성'),('actionability','실행 가능성'),('specificity','구체성'),('evidence_fidelity','원문 일치')])+
                        '\n관련성 평가: '+str(c.get('relevance_evaluation',{}))+
                        '\n'+'\n'.join(c.get('additional_checks',['추가 근거 필요: 최신성·조건 확인']))+
                        '\n통합 이유: '+' / '.join(c.get('merge_reasons',[]) or ['통합 없음']))
            info.setWordWrap(True);info.setTextFormat(Qt.TextFormat.PlainText);l.addWidget(info)
            for evidence in c.get('merged_evidence',[])[1:]:
                trace=QLabel('통합 원본: '+evidence['source_url']+'\n'+evidence['original'])
                trace.setWordWrap(True);trace.setTextFormat(Qt.TextFormat.PlainText);l.addWidget(trace)
            self.items_layout.addWidget(group)
            prior=saved.get((c['source_url'],c['original']))
            if prior:cb.setChecked(prior[0]);heading.setText(prior[1]);detail.setPlainText(prior[2])
            heading.textEdited.connect(self.invalidate_gap_review)
            detail.textChanged.connect(self.invalidate_gap_review)
            self.editors.append((c,cb,heading,detail))
        self.items_layout.addStretch()
        self.export_btn.setEnabled(True);self.create_btn.setEnabled(len(report['candidates'])>=3)
        if len(report['candidates'])<3:
            self.status.setText(self.status.text()+'\n추가 근거 필요: 1~2개 후보는 검토 자료로 저장할 수 있습니다. 카드 제작에는 기존 기준인 실용 항목 3개가 필요합니다.')

        self.refresh_gap_status()

    def invalidate_gap_review(self,*args):
        for cb in self.review_checks.values():cb.blockSignals(True);cb.setChecked(False);cb.blockSignals(False)
        self.refresh_gap_status()

    def refresh_gap_status(self,*args):
        from .evidence_gaps import analyze_gaps
        if not self.report:return
        g=analyze_gaps(self.report,{k:c.isChecked() for k,c in self.review_checks.items()})
        self.report['evidence_gap_review']=g
        self.gap_status.setText('근거 상태: '+g['status']+' · 부족/미확인: '+(', '.join(g['missing']) or '없음')+'\n'+g['note'])
        for k,cb in self.review_checks.items():cb.setEnabled(bool(g['fields'][k]['matches']))
        self.create_btn.setEnabled(g['card_ready'])

    def show_gaps(self):
        if self.thread is not None or not self.report:return
        self.refresh_gap_status()
        g=self.report['evidence_gap_review']
        text='\n\n'.join(v['label']+': '+v['state']+'\n'+'\n'.join(m['url']+'\n'+m['original'] for m in v['matches']) for v in g['fields'].values())
        QMessageBox.information(self,'부족한 근거 확인',text+'\n\n원문 단서는 완전한 요건 확인이 아닙니다. 해당 원문과 적용 기준일을 직접 확인한 항목만 체크하세요.')

    def search_extra(self,exclude_failed=False):
        if self.thread is not None or not self.report:return
        self.search_excluded_urls=[e['url'] for e in self.report.get('errors',[])] if exclude_failed else []
        self.recommended_urls=[]
        self.pending_search=True
        self.search_links()
        if self.thread is None:self.pending_search=False

    def read_extra(self):
        if self.thread is not None or not self.report:return
        if not self.recommended_urls:
            QMessageBox.information(self,'자료 선택','추가 공식자료 무료 검색에서 URL을 선택하세요.');return
        if QMessageBox.question(self,'선택 자료 읽기 승인','다음 주소만 추가 조회합니다.\n'+'\n'.join(self.recommended_urls),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.topic.setEnabled(False);self.urls.setEnabled(False);self.read_btn.setEnabled(False)
        self.examples.setEnabled(False);self.web_search.setEnabled(False)
        self.pending_append=True
        self.thread=QThread(self);self.worker=AdditionalResearchWorker(self.report,list(self.recommended_urls))
        self.worker.moveToThread(self.thread);self.thread.started.connect(self.worker.run)
        self.worker.complete.connect(self.read_complete);self.worker.failed.connect(self.read_failed)
        self.worker.finished.connect(self.thread.quit);self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater);self.thread.finished.connect(self._worker_finished)
        self.thread.start()

    def paste_browser_source(self):
        if self.thread is not None or not self.report:
            QMessageBox.information(self,'원문 조사 필요','주제와 공식 URL로 먼저 원문 조사를 진행하세요. 수집 실패 후에도 붙여넣기를 사용할 수 있습니다.');return
        dialog=QDialog(self);dialog.setWindowTitle('브라우저 원문 추가 · 출처 확인 필수');dialog.resize(720,540)
        layout=QVBoxLayout(dialog)
        note=QLabel('브라우저 주소창의 최종 공식 HTTPS URL과 안내문 본문을 복사하세요.\n로그인 정보·개인정보는 제외하세요. 복사 자료는 자동 수집 성공으로 표시하지 않습니다.')
        note.setWordWrap(True);layout.addWidget(note)
        url=QLineEdit();url.setPlaceholderText('최종 공식 HTTPS URL');layout.addWidget(url)
        errors=self.report.get('errors',[])
        if errors:url.setText(errors[-1]['url'])
        body=QPlainTextEdit();body.setPlaceholderText('브라우저에서 복사한 원문 본문 (200~120,000자)');layout.addWidget(body)
        confirm=QCheckBox('이 URL에서 직접 확인한 본문이며 출처와 복사 내용을 확인했습니다.');layout.addWidget(confirm)
        button=QPushButton('확인한 원문 추가 및 근거 재평가');layout.addWidget(button)
        def commit():
            try:
                from .evidence_gaps import append_manual_source
                report=append_manual_source(self.report,url.text().strip(),body.toPlainText(),confirmed=confirm.isChecked())
            except Exception as exc:
                QMessageBox.warning(dialog,'원문 입력 확인',str(exc));return
            self.pending_append=True;self.read_complete(report);dialog.accept()
        button.clicked.connect(commit);dialog.exec()

    def save_selected(self,create:bool):
        if self.thread is not None:return
        if self.report is None:return
        self.refresh_gap_status()
        if create:
            self.refresh_gap_status()
            if not self.report.get('evidence_gap_review',{}).get('card_ready'):
                QMessageBox.warning(self,'제작 보류','부족한 근거와 미확인 항목을 먼저 확인하세요.');return
        selected=[]
        for c,cb,heading,detail in self.editors:
            if cb.isChecked():
                selected.append({**c,'heading':heading.text().strip(),'detail':detail.toPlainText().strip()})
        if selected and not create and (len(selected)<3 or not self.report.get('evidence_gap_review',{}).get('card_ready')):
            folder=self.output_folder/'research_briefs';folder.mkdir(parents=True,exist_ok=True)
            target=folder/('pilot19_evidence_'+uuid.uuid4().hex[:10]+'.json')
            document={'format':'LIFEMONEY_RESEARCH_EVIDENCE_V1','status':'REVIEW_REQUIRED',
                      'card_brief':False,'additional_evidence_required':True,
                      'report':self.report,'selections':selected}
            target.write_text(json.dumps(document,ensure_ascii=False,indent=2),encoding='utf-8')
            QMessageBox.information(self,'검토 근거 저장 완료',str(target)+'\n카드 원고가 아닌 근거 보관 파일입니다. 추가 자료 확인 후 카드 제작을 진행하세요.')
            return
        try:
            brief=make_review_brief(self.report,selected)
            pack=build_pack_from_brief(brief)
            folder=self.output_folder/'research_briefs';folder.mkdir(parents=True,exist_ok=True)
            prefix='pilot19_'+uuid.uuid4().hex[:10]
            draft=folder/(prefix+'_review_brief.json')
            target=folder/(prefix+'_source_report.json')
            if QMessageBox.question(self,'검토 결과 저장',
                f'{len(selected)}개 실용 항목 · {len(pack["cards"])}장 카드\n'
                '선택 항목과 근거·원문 조회 기록을 새 파일로 저장합니다.\n'
                '수정한 문장의 의미·현재성·원문 일치 여부를 게시 전에 검토해야 합니다. 계속할까요?',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            draft.write_text(json.dumps(brief,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            target.write_text(json.dumps(self.report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            self.status.setText('검토용 자료팩 저장: '+str(draft)+'\n게시 승인 상태가 아닙니다.')
            if create and self.on_pack_ready:
                self.on_pack_ready(pack)
            else:
                QMessageBox.information(self,'검토용 자료팩 저장 완료',
                    str(draft)+'\n다음에 「검토한 정보 목록(JSON)」으로 불러올 수 있어요.')
        except Exception as exc:
            QMessageBox.warning(self,'자료팩 생성 실패',str(exc))

    def reject(self):
        if self.thread is not None:
            QMessageBox.information(self,'공식자료 읽는 중','읽기 작업이 끝나면 창을 닫을 수 있습니다.')
            return
        super().reject()

class AdditionalResearchWorker(OfficialResearchWorker):
    def __init__(self,report,urls):
        super().__init__(report['topic'],urls);self.report=report
    def run(self):
        try:
            from .evidence_gaps import append_sources
            self.complete.emit(append_sources(self.report,self.urls))
        except Exception as exc:self.failed.emit(str(exc))
        finally:self.finished.emit()
