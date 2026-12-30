"""Integrated desktop workflow. Reuses the established research approval UI."""
from pathlib import Path
import json,threading
from PySide6.QtCore import QThread,Signal,Slot,QUrl,Qt
from PySide6.QtGui import QDesktopServices,QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
 QPlainTextEdit,QCheckBox,QMessageBox,QFileDialog,QProgressBar,QScrollArea,QWidget)
from .workflow import Workflow,IDEAS,draft_plan

class RenderWorker(QThread):
    """One owned thread; Qt emits finished() when run() returns."""
    progress=Signal(str);complete=Signal(str);failed=Signal(str)
    def __init__(self,workflow,options,parent=None):
        super().__init__(parent);self.workflow=workflow;self.options=options
    def run(self):
        try:self.complete.emit(str(self.workflow.render(progress=self.progress.emit,**self.options)))
        except Exception as exc:self.failed.emit(str(exc))

class WorkflowDialog(QDialog):
    def __init__(self,parent,project,user_data,on_output):
        super().__init__(parent);self.project=Path(project);self.user_data=Path(user_data);self.on_output=on_output
        self.workflow=Workflow(self.user_data/'integrated_sessions',self.project)
        self.thread=None;self.worker=None;self.cancel=threading.Event()
        self.setWindowTitle('LifeMoney · 통합 제작 및 검수');self.resize(840,580)
        self.setSizeGripEnabled(True)
        outer=QVBoxLayout(self)
        self.status=QLabel('주제 발굴 → 공식자료 검토 → 원고 → 카드·쇼츠 → 결과 검수');self.status.setWordWrap(True);outer.addWidget(self.status)
        scroll=QScrollArea();scroll.setWidgetResizable(True);inner=QWidget();form=QVBoxLayout(inner);scroll.setWidget(inner);outer.addWidget(scroll,1)
        form.addWidget(QLabel('① 주제 아이디어 · 실시간 인기/사실 검증 결과가 아닙니다'))
        self.topic=QComboBox();self.topic.setEditable(True);self.topic.addItems(IDEAS);form.addWidget(self.topic)
        row=QHBoxLayout();self.research=QPushButton('공식자료 검색·근거 검토·원고 구성');self.research.clicked.connect(self.open_research);row.addWidget(self.research)
        self.sample=QPushButton('승인 LifeMoney 001 원고 불러오기');self.sample.clicked.connect(self.load_sample);row.addWidget(self.sample);form.addLayout(row)
        self.resume=QPushButton('이전 통합 작업 이어서 열기');self.resume.clicked.connect(self.open_session);form.addWidget(self.resume)
        self.script=QPlainTextEdit();self.script.setReadOnly(True);self.script.setMinimumHeight(120);form.addWidget(self.script)
        self.approve=QCheckBox('출처·적용 조건·기준일과 표시된 음성 원고를 검토했습니다. 검토용 제작에 동의합니다.');form.addWidget(self.approve)
        note=QLabel('새 원고는 공식자료 검토창에서 편집합니다. 원고 변경 시 제작 승인을 다시 확인합니다.\n승인 001은 기존 5장 그대로 유지합니다. 다른 주제는 근거 항목 수에 맞춰 기존 2~6장 템플릿을 사용합니다.');note.setWordWrap(True);form.addWidget(note)
        self.voice=QComboBox();self.voice.addItem('무음 검토본 · 무료','silent');self.voice.addItem('Windows 로컬 SAPI','sapi');self.voice.addItem('Google Neural2-A 여성 · 매 실행 비용 승인','google_neural2_a');form.addWidget(self.voice)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setMaximumHeight(110);form.addWidget(self.log)
        self.preview_cards=QPushButton('카드 5장/전체 미리보기');self.preview_cards.clicked.connect(self.show_cards);form.addWidget(self.preview_cards)
        self.play_video=QPushButton('쇼츠 재생 · 기본 동영상 플레이어');self.play_video.clicked.connect(self.play_output);form.addWidget(self.play_video)
        self.visual=QCheckBox('결과 화면·자막·카드 내용을 확인했습니다.');self.audio=QCheckBox('실제 음성을 끝까지 듣고 누락·발음·종료 시점을 확인했습니다.');form.addWidget(self.visual);form.addWidget(self.audio)
        self.review=QPushButton('최종 검수 기록 저장 · 게시하지 않음');self.review.clicked.connect(self.save_review);form.addWidget(self.review)
        self.bar=QProgressBar();self.bar.setTextVisible(False);self.bar.setRange(0,1);self.bar.setValue(0);outer.addWidget(self.bar)
        row=QHBoxLayout();self.render=QPushButton('카드뉴스 + 쇼츠 통합 제작');self.render.setMinimumHeight(44);self.render.clicked.connect(self.start);row.addWidget(self.render)
        self.stop=QPushButton('작업 중지');self.stop.clicked.connect(self.cancel.set);self.stop.setEnabled(False);row.addWidget(self.stop)
        self.open_result=QPushButton('결과 폴더 열기');self.open_result.clicked.connect(self.open_output);row.addWidget(self.open_result);outer.addLayout(row)
        self.refresh()
        from .compact_ui import enable_compact_window
        enable_compact_window(self,(840,580))
    def refresh(self):
        s=self.workflow.state;labels={'IDEA':'주제 선택','DRAFT_REVIEW':'원고 검토','READY':'제작 준비','RUNNING':'제작 중','INTERRUPTED':'이전 작업 중단','FAILED':'제작 실패','CANCELLED':'작업 취소','OUTPUT_REVIEW':'최종 검수 대기','REVIEWED_NOT_PUBLISHED':'검수 기록 완료 · 미게시'};self.status.setText('단계: '+labels.get(s['phase'],s['phase'])+' / 근거: '+s.get('evidence_status','BLOCK')+' / 자동 게시 없음')
        script=s.get('script',{});self.script.setPlainText('\n\n'.join(f"{i+1}. {v['headline']}\n{v['narration']}" for i,v in enumerate(script.get('scenes',[]))))
        self.preview_cards.setEnabled(bool(s.get('output')));self.play_video.setEnabled(bool(s.get('output')));self.open_result.setEnabled(bool(s.get('output')));self.review.setEnabled(s['phase']=='OUTPUT_REVIEW')
        self.approve.setChecked(False);self.visual.setChecked(False);self.audio.setChecked(False)
        if s.get('error'):self.log.appendPlainText(s['error'])
    def load_sample(self):
        try:
            pack=json.loads((self.project/'quality_examples/lifemoney_001_subscription.json').read_text(encoding='utf-8'))
            self.workflow.set_pack(pack,evidence_status='DEMO');self.topic.setCurrentText(pack['topic']);self.refresh()
        except Exception as e:QMessageBox.warning(self,'원고 불러오기 실패',str(e))
    def open_session(self):
        path,_=QFileDialog.getOpenFileName(self,'통합 작업 기록',str(self.user_data/'integrated_sessions'),'JSON (*.json)')
        if not path:return
        try:
            self.workflow=Workflow(self.user_data/'integrated_sessions',self.project,path)
            self.topic.setCurrentText(self.workflow.state.get('topic',''));self.refresh()
        except Exception as e:QMessageBox.warning(self,'작업 기록 오류',str(e))
    def open_research(self):
        from .topic_research_ui import TopicResearchDialog
        def receive(pack):
            report=d.report
            if not report or report.get('evidence_gap_review',{}).get('status')!='PASS':raise ValueError('근거 검토가 아직 완료되지 않았습니다.')
            self.workflow.set_pack(pack,evidence_status='PASS',report=report);self.refresh();d.accept()
        d=TopicResearchDialog(self,output_folder=self.user_data,on_pack_ready=receive)
        d.create_btn.setText('선택 원고 → 통합 제작으로 전달')
        d.topic.setText(self.topic.currentText())
        old=self.workflow.state.get('report')
        if old and old.get('topic')==self.topic.currentText():d.read_complete(old)
        d.exec()
        if d.report:
            self.workflow.state['report']=d.report;self.workflow.save()
    def set_running(self,value):
        for w in (self.topic,self.research,self.sample,self.resume,self.render,self.voice,self.approve,self.review):w.setEnabled(not value)
        self.stop.setEnabled(value);self.bar.setRange(0,0 if value else 1)
        self.parent().set_busy(value)
    def start(self):
        if self.thread is not None:return
        try:
            if not self.approve.isChecked():raise ValueError('먼저 원고와 근거 검토 체크박스를 확인하세요.')
            self.workflow.approve_draft()
            mode=self.voice.currentData();parent=self.parent();opts={'mode':mode,'cancel':self.cancel,'user_data':self.user_data}
            if mode=='google_neural2_a':
                from .cloud_tts import build_request,spending_this_month,ledger_file
                from .video import _wrap_subtitle
                from decimal import Decimal
                spec=build_request(draft_plan(self.workflow.state['pack']).scenes,_wrap_subtitle,voice='ko-KR-Neural2-A',speaking_rate=1.0)
                budget=parent.budget.value();project=parent.project_id.text().strip();used=spending_this_month(ledger_file(self.user_data))
                if not project or budget<=0:raise ValueError('기존 메인 화면에서 Google 프로젝트 ID와 월 한도를 설정하세요.')
                if used+Decimal(spec['estimated_max_usd'])>Decimal(str(budget)):raise ValueError('설정한 월간 비용 한도를 초과합니다.')
                message=f"Google Neural2-A 요청 {spec['calls']}회 / 최대 추정 ${spec['estimated_max_usd']}\n이번 달 예약액 ${used} / 월 한도 ${budget}\n음성 길이가 기준을 벗어나면 영상이 중단될 수 있습니다. 자동 재시도하지 않습니다.\n이번 유료 API 요청을 승인하시겠습니까?"
                if QMessageBox.question(self,'유료 음성 호출 승인',message,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
                opts.update(google_project=project,budget=budget,cloud_approved=True)
            self.cancel.clear()
            self.worker=RenderWorker(self.workflow,opts,self)
            self.thread=self.worker
            self.worker.progress.connect(self.log.appendPlainText)
            self.worker.complete.connect(self.completed)
            self.worker.failed.connect(self.failed)
            # QDialog already has finished(int). Never shadow it with a method
            # or connect QThread.finished() to that incompatible signal.
            self.thread.finished.connect(self._on_render_thread_finished)
            self.thread.finished.connect(self.thread.deleteLater)
            self.set_running(True);self.status.setText('제작 중 · 단계별 상태 표시')
            self.thread.start()
        except Exception as exc:
            self._recover_start_failure(exc)
            QMessageBox.warning(self,'제작 보류',str(exc))
    def _recover_start_failure(self,exc):
        thread=self.thread
        if thread is None:return  # Validation/price approval failed before startup.
        if thread.isRunning():
            self.cancel.set()  # Normal finished handler owns cleanup of live work.
            self.log.appendPlainText('중지 요청: '+str(exc));return
        # All signal connections precede start(). An unstarted QThread belongs
        # to the GUI thread, so it can be disposed without a stranded worker.
        self.thread=None;self.worker=None;thread.deleteLater()
        message='제작 시작 실패: '+str(exc)
        self.workflow.state.update(phase='FAILED',error=message)
        try:self.workflow.save()
        except OSError as error:self.log.appendPlainText('작업 기록 저장 실패: '+str(error))
        finally:
            self.set_running(False);self.refresh()
    @Slot(str)
    def completed(self,path):
        try:self.on_output(Path(path))
        except Exception as e:self.log.appendPlainText('작업 기록/미리보기 경고: '+str(e))
    @Slot(str)
    def failed(self,message):self.log.appendPlainText('제작 미완료: '+message)
    @Slot()
    def _on_render_thread_finished(self):
        self.thread=None;self.worker=None;self.set_running(False);self.refresh()
    def open_output(self):
        output=self.workflow.state.get('output')
        if output:QDesktopServices.openUrl(QUrl.fromLocalFile(output))
    def play_output(self):
        output=self.workflow.state.get('output')
        if output:
            paths=list(Path(output).glob('youtube_shorts_*.mp4'))
            if paths:QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0])))
    def show_cards(self):
        output=self.workflow.state.get('output')
        if not output:return
        paths=sorted((Path(output)/'instagram').glob('carousel_*.png'))
        if not paths:return
        d=QDialog(self);d.setWindowTitle('카드 결과 검수');d.resize(470,670)
        layout=QVBoxLayout(d);select=QComboBox();select.addItems([p.name for p in paths]);layout.addWidget(select)
        picture=QLabel();picture.setAlignment(Qt.AlignmentFlag.AlignCenter);layout.addWidget(picture,1)
        def show(index):picture.setPixmap(QPixmap(str(paths[index])).scaled(420,560,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        select.currentIndexChanged.connect(show);show(0);d.exec()
    def save_review(self):
        try:self.workflow.review_output(self.visual.isChecked(),self.audio.isChecked());self.refresh()
        except Exception as e:QMessageBox.warning(self,'검수 확인',str(e))
    def reject(self):
        if self.thread is not None:
            self.cancel.set();self.status.setText('중지 요청 중 · 작업이 종료되면 창을 닫을 수 있습니다.');return
        super().reject()
    def closeEvent(self,event):
        if self.thread is not None:self.cancel.set();event.ignore()
        else:event.accept()
