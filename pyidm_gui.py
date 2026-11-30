# -*- coding: utf-8 -*-
"""PyIDM desktop app (PySide6 / Qt). Entry point of pyidm.exe.
Run with no arguments: opens the window. With arguments (tools, get, serve ...): behaves like idm.py."""
import os, sys, time, traceback

def _log_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "PyIDM"); os.makedirs(d, exist_ok=True)
    return os.path.join(d, "error.log")

def _fatal(title, text):
    try:
        with open(_log_path(), "a", encoding="utf-8") as f:
            f.write("[%s]\n%s\n\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError: pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, "%s\n\nLog: %s" % (text[-1500:], _log_path()), title, 0x10)
    except Exception:
        print(title, text, file=sys.stderr)

def fmt_size(b):
    if b is None: return "?"
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or u == "TB": return "\u200e" + (("%d %s" % (b, u)) if u == "B" else ("%.1f %s" % (b, u)))
        b /= 1024.0

def fmt_eta(s):
    if s is None: return "-"
    s = int(s); h, r = divmod(s, 3600); m, sec = divmod(r, 60)
    return "%d:%02d:%02d" % (h, m, sec) if h else "%d:%02d" % (m, sec)

STATUS_AR = {"queued": "بالانتظار", "downloading": "يحمّل", "paused": "متوقف", "completed": "مكتمل", "error": "خطأ"}

QSS = """
* { font-family: "Segoe UI", "Tahoma", "Noto Sans Arabic", sans-serif; font-size: 10pt; }
QMainWindow, QDialog, QWidget#root { background: #11151c; }
QToolBar::separator { background: #2b3446; width: 1px; margin: 6px 6px; }
QToolBar { background: #171c26; border: 0; border-bottom: 1px solid #252c3a; spacing: 4px; padding: 6px; }
QToolButton { color: #e6e9ef; background: transparent; border: 0; border-radius: 8px; padding: 6px 12px; }
QToolButton:hover { background: #242c3d; } QToolButton:pressed { background: #2d3750; }
QToolButton:disabled { color: #566074; }
QToolButton#primary { background: #2f7cf6; color: white; font-weight: 600; } QToolButton#primary:hover { background: #4a90ff; }
QListWidget { background: #141922; border: 0; border-left: 1px solid #252c3a; padding: 8px 4px; color: #c8cfdb; outline: 0; }
QListWidget::item { padding: 9px 12px; border-radius: 8px; margin: 1px 4px; }
QListWidget::item:selected { background: #22304d; color: #ffffff; } QListWidget::item:hover:!selected { background: #1b2230; }
QTableView { background: #11151c; alternate-background-color: #141922; color: #e6e9ef; border: 0; gridline-color: transparent;
  selection-background-color: #22304d; selection-color: #ffffff; outline: 0; }
QTableView::item { padding: 4px 8px; border: 0; }
QHeaderView::section { background: #171c26; color: #8f9bb0; border: 0; border-bottom: 1px solid #252c3a; padding: 8px; font-weight: 600; }
QStatusBar { background: #171c26; color: #8f9bb0; border-top: 1px solid #252c3a; } QStatusBar::item { border: 0; }
QLineEdit, QSpinBox, QComboBox, QDateTimeEdit { background: #0d1117; color: #e6e9ef; border: 1px solid #2b3446; border-radius: 8px; padding: 7px 10px; }
QLineEdit:focus, QSpinBox:focus, QDateTimeEdit:focus { border: 1px solid #2f7cf6; }
QPushButton { background: #242c3d; color: #e6e9ef; border: 0; border-radius: 8px; padding: 8px 18px; }
QPushButton:hover { background: #2d3750; } QPushButton#ok { background: #2f7cf6; color: white; font-weight: 600; } QPushButton#ok:hover { background: #4a90ff; }
QLabel { color: #c8cfdb; } QCheckBox { color: #c8cfdb; spacing: 8px; }
QMenu { background: #1b2230; color: #e6e9ef; border: 1px solid #2b3446; padding: 6px; } QMenu::item { padding: 7px 22px; border-radius: 6px; } QMenu::item:selected { background: #2f7cf6; }
QScrollBar:vertical { background: transparent; width: 10px; } QScrollBar::handle:vertical { background: #2b3446; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""

def run_gui():
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt
    import idm

    class Model(QtCore.QAbstractTableModel):
        HEAD = ["الاسم", "الحجم", "التقدم", "السرعة", "المتبقي", "الحالة"]
        def __init__(self): super().__init__(); self.rows = []
        def set_rows(self, rows):
            if [r["id"] for r in rows] != [r["id"] for r in self.rows]:
                self.beginResetModel(); self.rows = rows; self.endResetModel()
            else:
                self.rows = rows
                if rows: self.dataChanged.emit(self.index(0, 0), self.index(len(rows) - 1, 5))
        def rowCount(self, p=QtCore.QModelIndex()): return len(self.rows)
        def columnCount(self, p=QtCore.QModelIndex()): return 6
        def headerData(self, s, o, role=Qt.DisplayRole):
            if o == Qt.Horizontal and role == Qt.DisplayRole: return self.HEAD[s]
        def pct(self, r): return int(r["done"] * 100 / r["size"]) if r["size"] else (100 if r["status"] == "completed" else 0)
        def data(self, ix, role=Qt.DisplayRole):
            r = self.rows[ix.row()]; c = ix.column()
            if role == Qt.DisplayRole:
                if c == 0: return r["name"]
                if c == 1: return fmt_size(r["size"])
                if c == 2: return self.pct(r)
                if c == 3: return (fmt_size(r["speed"]) + "/s") if r["speed"] and r["status"] == "downloading" else "-"
                if c == 4: return fmt_eta(r["eta"]) if r["status"] == "downloading" else "-"
                if c == 5:
                    t = STATUS_AR.get(r["status"], r["status"])
                    if r["status"] == "queued" and r.get("start_at", 0) > time.time(): t = "مجدول " + time.strftime("%H:%M", time.localtime(r["start_at"]))
                    return t
            if role == Qt.ToolTipRole: return r["error"] or r["url"]
            if role == Qt.ForegroundRole and c == 5:
                return QtGui.QColor({"completed": "#3ecf6e", "error": "#ff6b6b", "downloading": "#4ea1ff", "paused": "#e0b341"}.get(r["status"], "#8f9bb0"))
            if role == Qt.TextAlignmentRole and c in (1, 3, 4): return int(Qt.AlignCenter)
            if role == Qt.UserRole: return r

    class BarDelegate(QtWidgets.QStyledItemDelegate):
        def paint(self, p, opt, ix):
            r = ix.data(Qt.UserRole); v = ix.data(Qt.DisplayRole)
            if ix.column() != 2:
                return super().paint(p, opt, ix)
            if opt.state & QtWidgets.QStyle.State_Selected: p.fillRect(opt.rect, QtGui.QColor("#22304d"))
            rc = opt.rect.adjusted(8, 11, -8, -11)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.setPen(Qt.NoPen); p.setBrush(QtGui.QColor("#232a38")); p.drawRoundedRect(rc, 5, 5)
            col = {"completed": "#3ecf6e", "error": "#ff6b6b", "paused": "#e0b341"}.get(r["status"], "#2f7cf6")
            w = int(rc.width() * v / 100.0)
            if w > 0:
                p.setBrush(QtGui.QColor(col)); p.drawRoundedRect(QtCore.QRect(rc.x(), rc.y(), max(w, 10), rc.height()), 5, 5)
            p.setPen(QtGui.QColor("#ffffff")); f = p.font(); f.setPointSize(8); f.setBold(True); p.setFont(f)
            p.drawText(rc, Qt.AlignCenter, "%d%%" % v)

    class AddDialog(QtWidgets.QDialog):
        def __init__(self, parent, url=""):
            super().__init__(parent); self.setWindowTitle("إضافة تحميل"); self.setMinimumWidth(520)
            lay = QtWidgets.QVBoxLayout(self); lay.setSpacing(12); lay.setContentsMargins(20, 18, 20, 18)
            lay.addWidget(QtWidgets.QLabel("رابط التحميل (http / https / ftp):"))
            self.url = QtWidgets.QLineEdit(url); self.url.setLayoutDirection(Qt.LeftToRight); self.url.setPlaceholderText("https://example.com/file.zip")
            lay.addWidget(self.url)
            row = QtWidgets.QHBoxLayout(); row.addWidget(QtWidgets.QLabel("عدد الاتصالات:"))
            self.conns = QtWidgets.QSpinBox(); self.conns.setRange(1, 32); self.conns.setValue(8); row.addWidget(self.conns); row.addStretch()
            lay.addLayout(row)
            self.video = QtWidgets.QCheckBox("فيديو (يوتيوب وغيره) - عبر yt-dlp"); lay.addWidget(self.video)
            self.sched = QtWidgets.QCheckBox("جدولة التحميل"); lay.addWidget(self.sched)
            self.when = QtWidgets.QDateTimeEdit(QtCore.QDateTime.currentDateTime().addSecs(3600)); self.when.setCalendarPopup(True); self.when.setEnabled(False)
            self.sched.toggled.connect(self.when.setEnabled); lay.addWidget(self.when)
            bb = QtWidgets.QHBoxLayout(); bb.addStretch()
            c = QtWidgets.QPushButton("إلغاء"); c.clicked.connect(self.reject)
            ok = QtWidgets.QPushButton("ابدأ التحميل"); ok.setObjectName("ok"); ok.setDefault(True); ok.clicked.connect(self.accept)
            bb.addWidget(c); bb.addWidget(ok); lay.addLayout(bb)

    class Win(QtWidgets.QMainWindow):
        FILTERS = [("كل التحميلات", None), ("قيد التحميل", ("downloading", "queued")), ("مكتملة", ("completed",)), ("متوقفة", ("paused",)), ("أخطاء", ("error",))]
        def __init__(self, mgr):
            super().__init__(); self.mgr = mgr; self.setWindowTitle("PyIDM - مدير التحميل"); self.resize(1100, 640)
            self.setLayoutDirection(Qt.RightToLeft)
            root = QtWidgets.QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
            h = QtWidgets.QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
            self.side = QtWidgets.QListWidget(); self.side.setFixedWidth(180)
            for t, _ in self.FILTERS: self.side.addItem(t)
            self.side.setCurrentRow(0); self.side.currentRowChanged.connect(lambda _: self.refresh()); h.addWidget(self.side)
            self.model = Model(); self.table = QtWidgets.QTableView(); self.table.setModel(self.model)
            self.table.setItemDelegate(BarDelegate(self.table)); self.table.setAlternatingRowColors(True)
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows); self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
            self.table.verticalHeader().hide(); self.table.verticalHeader().setDefaultSectionSize(40); self.table.setShowGrid(False)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers); self.table.setContextMenuPolicy(Qt.CustomContextMenu)
            hd = self.table.horizontalHeader(); hd.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
            for c, w in ((1, 90), (2, 190), (3, 100), (4, 80), (5, 100)): hd.setSectionResizeMode(c, QtWidgets.QHeaderView.Fixed); self.table.setColumnWidth(c, w)
            self.table.customContextMenuRequested.connect(self.menu); self.table.doubleClicked.connect(self.open_file)
            self.table.selectionModel().selectionChanged.connect(lambda *_: self.buttons())
            h.addWidget(self.table, 1)
            tb = self.addToolBar("main"); tb.setMovable(False); tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
            self.a_add = self.act(tb, "＋ إضافة رابط", self.add, "primary", "Ctrl+N")
            tb.addSeparator()
            self.a_pause = self.act(tb, "إيقاف مؤقت", lambda: self.each(self.mgr.pause))
            self.a_resume = self.act(tb, "استئناف", lambda: self.each(self.mgr.resume))
            self.a_remove = self.act(tb, "حذف", self.remove, shortcut="Del")
            tb.addSeparator()
            self.act(tb, "فتح المجلد", self.open_dir)
            self.act(tb, "حد السرعة", self.speed_limit)
            self.act(tb, "إضافة من الحافظة", self.from_clip, shortcut="Ctrl+V")
            self.lbl = QtWidgets.QLabel(""); self.statusBar().addWidget(self.lbl, 1)
            self.statusBar().addPermanentWidget(QtWidgets.QLabel("المجلد: " + mgr.dest))
            self.tm = QtCore.QTimer(self); self.tm.timeout.connect(self.refresh); self.tm.start(500)
            self.setAcceptDrops(True); self.last_clip = ""; self.refresh()
        def act(self, tb, text, fn, name=None, shortcut=None):
            a = QtGui.QAction(text, self); a.triggered.connect(lambda *_: fn())
            if shortcut: a.setShortcut(shortcut)
            tb.addAction(a); b = tb.widgetForAction(a)
            if name and b: b.setObjectName(name)
            return a
        def sel_ids(self): return [self.model.rows[i.row()]["id"] for i in self.table.selectionModel().selectedRows()]
        def each(self, fn):
            for i in self.sel_ids():
                try: fn(i)
                except KeyError: pass
        def buttons(self):
            rs = [self.model.rows[i.row()] for i in self.table.selectionModel().selectedRows()]
            self.a_pause.setEnabled(any(r["status"] in ("downloading", "queued") for r in rs))
            self.a_resume.setEnabled(any(r["status"] in ("paused", "error") for r in rs)); self.a_remove.setEnabled(bool(rs))
        def refresh(self):
            rows = self.mgr.list(); f = self.FILTERS[max(self.side.currentRow(), 0)][1]
            ids = self.sel_ids()
            if f: rows = [r for r in rows if r["status"] in f]
            self.model.set_rows(rows)
            for k, r in enumerate(rows):
                if r["id"] in ids: self.table.selectRow(k)
            tot = sum(r["speed"] for r in rows if r["status"] == "downloading")
            n = sum(1 for r in rows if r["status"] == "downloading")
            self.lbl.setText("%d قيد التحميل  |  السرعة الكلية: %s/s" % (n, fmt_size(tot)) if n else "جاهز")
            self.buttons()
            for r in rows:
                if r["status"] == "error" and r["id"] not in getattr(self, "_shown", set()):
                    self._shown = getattr(self, "_shown", set()) | {r["id"]}
        def add(self, url=""):
            d = AddDialog(self, url)
            if d.exec() != QtWidgets.QDialog.Accepted: return
            try:
                st = d.when.dateTime().toSecsSinceEpoch() if d.sched.isChecked() else None
                self.mgr.add(d.url.text(), d.conns.value(), mode="video" if d.video.isChecked() else None, start_at=st)
            except Exception as e: QtWidgets.QMessageBox.warning(self, "PyIDM", str(e))
        def from_clip(self):
            t = QtWidgets.QApplication.clipboard().text().strip()
            self.add(t if t.lower().startswith(("http://", "https://", "ftp://")) else "")
        def remove(self):
            ids = self.sel_ids()
            if not ids: return
            b = QtWidgets.QMessageBox(self); b.setWindowTitle("حذف"); b.setText("حذف %d تحميل؟" % len(ids))
            keep = b.addButton("حذف من القائمة فقط", QtWidgets.QMessageBox.AcceptRole); both = b.addButton("حذف مع الملف", QtWidgets.QMessageBox.DestructiveRole)
            b.addButton("إلغاء", QtWidgets.QMessageBox.RejectRole); b.exec(); c = b.clickedButton()
            if c in (keep, both):
                for i in ids:
                    try: self.mgr.remove(i, delete_files=(c is both))
                    except KeyError: pass
        def open_file(self, ix):
            r = self.model.rows[ix.row()]
            if r["status"] == "completed" and r["path"] and os.path.exists(r["path"]): QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(r["path"]))
        def open_dir(self): QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self.mgr.dest))
        def speed_limit(self):
            v, ok = QtWidgets.QInputDialog.getInt(self, "حد السرعة", "الحد الأقصى بالـ KB/s (0 = بدون حد):", self.mgr.limit // 1024, 0, 10**7)
            if ok: self.mgr.set_limit(v * 1024)
        def menu(self, pos):
            m = QtWidgets.QMenu(self)
            for t, fn in (("استئناف", lambda: self.each(self.mgr.resume)), ("إيقاف مؤقت", lambda: self.each(self.mgr.pause)), ("حذف", self.remove)):
                m.addAction(t).triggered.connect(lambda _=False, f=fn: f())
            m.addSeparator(); m.addAction("نسخ الرابط").triggered.connect(self.copy_url); m.exec(self.table.viewport().mapToGlobal(pos))
        def copy_url(self):
            rs = [self.model.rows[i.row()]["url"] for i in self.table.selectionModel().selectedRows()]
            QtWidgets.QApplication.clipboard().setText("\n".join(rs))
        def dragEnterEvent(self, e):
            if e.mimeData().hasText() or e.mimeData().hasUrls(): e.acceptProposedAction()
        def dropEvent(self, e): self.add(e.mimeData().text().strip())
        def closeEvent(self, e):
            if any(r["status"] == "downloading" for r in self.mgr.list()):
                if QtWidgets.QMessageBox.question(self, "PyIDM", "في تحميلات شغالة. بتتوقف وبتكمل لما تفتح البرنامج. تسكّر؟") != QtWidgets.QMessageBox.Yes:
                    e.ignore(); return
                for r in self.mgr.list(): self.mgr.pause(r["id"])
                time.sleep(0.5)
            try: self.mgr.save_state()
            except OSError: pass
            e.accept()

    app = QtWidgets.QApplication(sys.argv); app.setStyle("Fusion")
    ico = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "icon.ico")
    if os.path.exists(ico): app.setWindowIcon(QtGui.QIcon(ico)); app.setStyleSheet(QSS); app.setApplicationName("PyIDM")
    dest = os.path.join(os.path.expanduser("~"), "Downloads")
    mgr = idm.Manager(dest, 3)
    w = Win(mgr); w.show()
    return app, w, app.exec

def main():
    if len(sys.argv) > 1:
        import idm; return idm.main()
    try:
        app, w, ex = run_gui(); sys.exit(ex())
    except SystemExit: raise
    except BaseException:
        _fatal("PyIDM - startup error", traceback.format_exc()); sys.exit(1)

if __name__ == "__main__": main()
