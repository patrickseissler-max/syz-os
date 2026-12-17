#!/usr/bin/env python3
"""SyZ PDF-Viewer: PDFs öffnen, hineinschreiben, Unterschrift einfügen, drucken."""
import os
import sys
import tempfile

try:
    import pymupdf as fitz
except ImportError:  # ältere Namen
    import fitz

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import (QAction, QFont, QFontMetricsF, QImage, QKeySequence, QPageLayout, QPainter,
                         QPixmap)
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QApplication, QFileDialog, QGraphicsPixmapItem, QGraphicsScene,
                             QGraphicsTextItem, QGraphicsView, QMainWindow, QMessageBox,
                             QRubberBand, QToolBar)

SC = 2.0      # Szene-Einheiten pro PDF-Punkt (feste Renderauflösung)
GAP = 24.0    # Abstand zwischen den Seiten (Szene-Einheiten)
TEXT_PT = 12  # Standard-Schriftgröße in Punkt
SIG_PT = 160  # Standardbreite einer Unterschrift in Punkt


class TextBox(QGraphicsTextItem):
    """Text zum Verschieben (einfacher Klick) und Bearbeiten (Doppelklick)."""

    def __init__(self, text, pt=TEXT_PT):
        super().__init__(text)
        self.pt = pt
        font = QFont("Liberation Sans")
        font.setPixelSize(int(round(pt * SC)))
        self.setFont(font)
        self.document().setDocumentMargin(0)
        self.setDefaultTextColor(Qt.GlobalColor.black)
        self.setFlags(QGraphicsTextItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable
                      | QGraphicsTextItem.GraphicsItemFlag.ItemIsFocusable)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

    def edit(self):
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    def editing(self):
        return self.textInteractionFlags() != Qt.TextInteractionFlag.NoTextInteraction

    def mouseDoubleClickEvent(self, event):
        self.edit()
        super().mouseDoubleClickEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)


class ImageBox(QGraphicsPixmapItem):
    """Eine eingefügte PNG-Unterschrift."""

    def __init__(self, path):
        pix = QPixmap(path)
        super().__init__(pix)
        self.path = path
        self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.setFlags(QGraphicsPixmapItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsPixmapItem.GraphicsItemFlag.ItemIsSelectable)
        width = max(1, pix.width())
        self.setScale(SIG_PT * SC / width)

    def rect_scene(self):
        return self.sceneBoundingRect()


class View(QGraphicsView):
    def __init__(self, scene, owner):
        super().__init__(scene)
        self.owner = owner
        self.band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self.origin = None
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

    def mousePressEvent(self, event):
        mode = self.owner.mode
        if event.button() == Qt.MouseButton.LeftButton and mode == "clip":
            self.origin = event.position().toPoint()
            self.band.setGeometry(QRect(self.origin, QSize()))
            self.band.show()
            return
        if event.button() == Qt.MouseButton.LeftButton and mode == "text":
            self.owner.place_text(self.mapToScene(event.position().toPoint()))
            return
        if event.button() == Qt.MouseButton.LeftButton and mode == "image":
            self.owner.place_image(self.mapToScene(event.position().toPoint()))
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.band.setGeometry(QRect(self.origin, event.position().toPoint()).normalized())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.origin is not None:
            rect = QRect(self.origin, event.position().toPoint()).normalized()
            self.origin = None
            self.band.hide()
            if rect.width() > 5 and rect.height() > 5:
                top_left = self.mapToScene(rect.topLeft())
                bottom_right = self.mapToScene(rect.bottomRight())
                self.owner.clip_chosen(QRectF(top_left, bottom_right).normalized())
            else:
                self.owner.set_mode("select")
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.owner.zoom_by(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            for item in self.scene().selectedItems():
                if isinstance(item, TextBox) and item.editing():
                    super().keyPressEvent(event)
                    return
            self.owner.delete_selected()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.owner.set_mode("select")
            return
        super().keyPressEvent(event)


class Viewer(QMainWindow):
    def __init__(self):
        super().__init__()
        self.doc = None
        self.path = None
        self.mode = "select"
        self.zoom = 0.6
        self.pages = []  # (Seitenindex, QRectF in der Szene)
        self.overlays = []
        self.sig_path = None
        self.scene = QGraphicsScene(self)
        self.view = View(self.scene, self)
        self.setCentralWidget(self.view)
        self.resize(1000, 800)
        self.build_toolbar()
        self.update_title()
        self.statusBar().showMessage("Datei öffnen, um zu starten.")

    # ---------- Oberfläche ----------
    def build_toolbar(self):
        bar = QToolBar("Werkzeuge")
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(bar)

        def act(text, fn, tip="", key=None):
            action = QAction(text, self)
            action.setToolTip(tip or text)
            if key:
                action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda _=False: fn())
            bar.addAction(action)
            return action

        act("Öffnen", self.open_dialog, "PDF öffnen", "Ctrl+O")
        act("Speichern", self.save, "Änderungen speichern", "Ctrl+S")
        act("Speichern unter", self.save_as, "Als neue Datei speichern", "Ctrl+Shift+S")
        bar.addSeparator()
        act("Text einfügen", lambda: self.set_mode("text"), "Klicke auf die Stelle, an die der Text soll")
        act("Unterschrift einfügen", self.choose_signature, "PNG-Unterschrift wählen und auf die Seite setzen")
        act("Größer", lambda: self.scale_selected(1.1), "Ausgewählte Unterschrift oder Text vergrößern", "+")
        act("Kleiner", lambda: self.scale_selected(1 / 1.1), "Ausgewählte Unterschrift oder Text verkleinern", "-")
        act("Löschen", self.delete_selected, "Ausgewähltes entfernen")
        bar.addSeparator()
        act("Drucken", self.print_all, "Alle Seiten drucken", "Ctrl+P")
        act("Ausschnitt drucken", lambda: self.set_mode("clip"), "Rahmen aufziehen, nur dieser Teil wird gedruckt")
        bar.addSeparator()
        act("Zoom –", lambda: self.zoom_by(1 / 1.2), "Verkleinern")
        act("Zoom +", lambda: self.zoom_by(1.2), "Vergrößern")
        act("Seitenbreite", self.fit_width, "An Fensterbreite anpassen")

    def update_title(self):
        name = os.path.basename(self.path) if self.path else "PDF-Viewer"
        dirty = " *" if self.overlays else ""
        self.setWindowTitle(f"{name}{dirty} – PDF-Viewer")

    def set_mode(self, mode):
        self.mode = mode
        cursors = {"select": Qt.CursorShape.ArrowCursor, "text": Qt.CursorShape.IBeamCursor,
                   "image": Qt.CursorShape.CrossCursor, "clip": Qt.CursorShape.CrossCursor}
        self.view.viewport().setCursor(cursors.get(mode, Qt.CursorShape.ArrowCursor))
        hints = {"select": "", "text": "Klicke auf die Seite, um Text zu schreiben.",
                 "image": "Klicke auf die Seite, um die Unterschrift zu setzen.",
                 "clip": "Ziehe mit der Maus einen Rahmen um den Teil, der gedruckt werden soll."}
        self.statusBar().showMessage(hints.get(mode, ""))

    # ---------- Datei ----------
    def open_dialog(self):
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "PDF öffnen", os.path.expanduser("~"),
                                              "PDF-Dateien (*.pdf)")
        if path:
            self.open_file(path)

    def open_file(self, path):
        try:
            doc = fitz.open(path)
            if doc.needs_pass:
                raise ValueError("Die Datei ist mit einem Passwort geschützt.")
        except Exception as exc:
            QMessageBox.warning(self, "PDF-Viewer", f"Die Datei konnte nicht geöffnet werden.\n{exc}")
            return False
        self.doc = doc
        self.path = os.path.abspath(path)
        self.load_pages()
        self.update_title()
        self.statusBar().showMessage("Fertig.")
        return True

    def load_pages(self):
        self.scene.clear()
        self.pages = []
        self.overlays = []
        y = 0.0
        scale = SC if self.doc.page_count <= 60 else 1.2
        for index in range(self.doc.page_count):
            page = self.doc[index]
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            item = self.scene.addPixmap(QPixmap.fromImage(image))
            item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            width = page.rect.width * SC
            height = page.rect.height * SC
            item.setScale(width / pix.width)
            item.setPos(0, y)
            item.setZValue(0)
            self.pages.append((index, QRectF(0, y, width, height)))
            y += height + GAP
        width = max((rect.width() for _, rect in self.pages), default=100)
        self.scene.setSceneRect(-10, -10, width + 20, y + 10)
        self.fit_width()

    def confirm_discard(self):
        if not self.overlays:
            return True
        answer = QMessageBox.question(self, "PDF-Viewer",
                                      "Es gibt nicht gespeicherte Änderungen. Trotzdem fortfahren?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def closeEvent(self, event):
        if self.confirm_discard():
            event.accept()
        else:
            event.ignore()

    # ---------- Zoom ----------
    def zoom_by(self, factor):
        self.zoom = max(0.1, min(6.0, self.zoom * factor))
        self.view.resetTransform()
        self.view.scale(self.zoom, self.zoom)

    def fit_width(self):
        if not self.pages:
            return
        width = max(rect.width() for _, rect in self.pages)
        avail = max(200, self.view.viewport().width() - 30)
        self.zoom = max(0.1, min(6.0, avail / width))
        self.view.resetTransform()
        self.view.scale(self.zoom, self.zoom)

    # ---------- Einfügen ----------
    def page_at(self, point):
        for index, rect in self.pages:
            if rect.adjusted(-5, -GAP / 2, 5, GAP / 2).contains(point):
                return index, rect
        return None, None

    def add_text(self, point, text="Text"):
        if not self.pages:
            return None
        index, rect = self.page_at(point)
        if index is None:
            return None
        box = TextBox(text)
        box.setZValue(10)
        self.scene.addItem(box)
        box.setPos(point)
        self.overlays.append(box)
        self.update_title()
        return box

    def place_text(self, point):
        box = self.add_text(point, "")
        self.set_mode("select")
        if box is not None:
            self.scene.clearSelection()
            box.setSelected(True)
            box.edit()

    def choose_signature(self):
        if not self.pages:
            QMessageBox.information(self, "PDF-Viewer", "Öffne zuerst eine PDF-Datei.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Unterschrift wählen (PNG)", os.path.expanduser("~"),
                                              "PNG-Bilder (*.png)")
        if path:
            self.sig_path = path
            self.set_mode("image")

    def add_image(self, point, path):
        if not self.pages:
            return None
        index, rect = self.page_at(point)
        if index is None:
            return None
        box = ImageBox(path)
        if box.pixmap().isNull():
            return None
        box.setZValue(10)
        self.scene.addItem(box)
        box.setPos(point)
        self.overlays.append(box)
        self.update_title()
        return box

    def place_image(self, point):
        box = self.add_image(point, self.sig_path)
        self.set_mode("select")
        if box is not None:
            self.scene.clearSelection()
            box.setSelected(True)

    def scale_selected(self, factor):
        for item in self.scene.selectedItems():
            if isinstance(item, ImageBox):
                item.setScale(max(0.02, item.scale() * factor))
            elif isinstance(item, TextBox):
                item.pt = max(4, min(120, item.pt * factor))
                font = item.font()
                font.setPixelSize(int(round(item.pt * SC)))
                item.setFont(font)

    def delete_selected(self):
        for item in list(self.scene.selectedItems()):
            if item in self.overlays:
                self.overlays.remove(item)
                self.scene.removeItem(item)
        self.update_title()

    # ---------- Speichern ----------
    def build_output(self):
        """Kopie des Dokuments mit allen eingefügten Texten und Bildern."""
        out = fitz.open("pdf", self.doc.tobytes())
        for item in self.overlays:
            if isinstance(item, TextBox):
                text = item.toPlainText()
                if not text.strip():
                    continue
                index, rect = self.page_at(item.sceneBoundingRect().center())
                if index is None:
                    continue
                page = out[index]
                metrics = QFontMetricsF(item.font())
                x = (item.pos().x() - rect.x()) / SC
                top = (item.pos().y() - rect.y()) / SC
                for number, line in enumerate(text.split("\n")):
                    if not line:
                        continue
                    base = top + (metrics.ascent() + number * metrics.lineSpacing()) / SC
                    safe = line.encode("latin-1", "replace").decode("latin-1")
                    page.insert_text(fitz.Point(x, base), safe, fontsize=item.pt, fontname="helv",
                                     color=(0, 0, 0))
            elif isinstance(item, ImageBox):
                index, rect = self.page_at(item.sceneBoundingRect().center())
                if index is None:
                    continue
                box = item.sceneBoundingRect()
                target = fitz.Rect((box.left() - rect.x()) / SC, (box.top() - rect.y()) / SC,
                                   (box.right() - rect.x()) / SC, (box.bottom() - rect.y()) / SC)
                out[index].insert_image(target, filename=item.path)
        return out

    def save(self):
        if not self.doc:
            return False
        if not self.path:
            return self.save_as()
        return self.write(self.path)

    def save_as(self):
        if not self.doc:
            return False
        start = self.path or os.path.expanduser("~/Dokument.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Speichern unter", start, "PDF-Dateien (*.pdf)")
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        return self.write(path)

    def write(self, path):
        try:
            out = self.build_output()
            data = out.tobytes(garbage=3, deflate=True)
            tmp = path + ".syz-tmp"
            with open(tmp, "wb") as handle:
                handle.write(data)
            os.replace(tmp, path)
        except Exception as exc:
            QMessageBox.warning(self, "PDF-Viewer", f"Speichern hat nicht geklappt.\n{exc}")
            return False
        self.doc = fitz.open("pdf", data)
        self.path = os.path.abspath(path)
        self.load_pages()
        self.update_title()
        self.statusBar().showMessage("Gespeichert.")
        return True

    # ---------- Drucken ----------
    def print_pages(self, printer, doc):
        painter = QPainter(printer)
        try:
            for number in range(doc.page_count):
                if number:
                    printer.newPage()
                page = doc[number]
                area = printer.pageRect(QPrinter.Unit.DevicePixel)
                zoom = min(area.width() / page.rect.width, area.height() / page.rect.height)
                render = min(zoom, 300 / 72)
                pix = page.get_pixmap(matrix=fitz.Matrix(render, render), alpha=False)
                image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
                width = int(page.rect.width * zoom)
                height = int(page.rect.height * zoom)
                scaled = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
                painter.drawImage(QPoint(int(area.x()), int(area.y())), scaled)
        finally:
            painter.end()

    def print_all(self):
        if not self.doc:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dialog = QPrintDialog(printer, self)
        if dialog.exec() != QPrintDialog.DialogCode.Accepted:
            return
        self.print_pages(printer, self.build_output())
        self.statusBar().showMessage("Gedruckt.")

    def print_clip(self, printer, doc, index, clip):
        """Druckt nur den Ausschnitt (PDF-Punkte), Querformat bei breitem Ausschnitt."""
        page = doc[index]
        wide = clip.width > clip.height
        printer.setPageOrientation(QPageLayout.Orientation.Landscape if wide
                                   else QPageLayout.Orientation.Portrait)
        painter = QPainter(printer)
        try:
            area = printer.pageRect(QPrinter.Unit.DevicePixel)
            zoom = min(area.width() / clip.width, area.height() / clip.height)
            render = min(zoom, 300 / 72)
            pix = page.get_pixmap(matrix=fitz.Matrix(render, render), clip=clip, alpha=False)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
            scaled = image.scaled(int(clip.width * zoom), int(clip.height * zoom),
                                  Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            painter.drawImage(QPoint(int(area.x()), int(area.y())), scaled)
        finally:
            painter.end()

    def clip_chosen(self, scene_rect):
        self.set_mode("select")
        index, rect = self.page_at(scene_rect.center())
        if index is None:
            QMessageBox.information(self, "PDF-Viewer", "Der Rahmen liegt nicht auf einer Seite.")
            return
        area = scene_rect.intersected(rect)
        clip = fitz.Rect((area.left() - rect.x()) / SC, (area.top() - rect.y()) / SC,
                         (area.right() - rect.x()) / SC, (area.bottom() - rect.y()) / SC)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        wide = clip.width > clip.height
        printer.setPageOrientation(QPageLayout.Orientation.Landscape if wide
                                   else QPageLayout.Orientation.Portrait)
        dialog = QPrintDialog(printer, self)
        if dialog.exec() != QPrintDialog.DialogCode.Accepted:
            return
        self.print_clip(printer, self.build_output(), index, clip)
        self.statusBar().showMessage("Ausschnitt gedruckt.")


def selftest(outdir):
    """Prüft ohne Bildschirm: öffnen, Text und Bild einfügen, speichern, drucken."""
    os.makedirs(outdir, exist_ok=True)
    src = os.path.join(outdir, "eingabe.pdf")
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Hallo SyZ", fontsize=20)
    doc.new_page(width=595, height=842).insert_text((72, 72), "Seite zwei", fontsize=20)
    doc.save(src)
    doc.close()

    sig = os.path.join(outdir, "unterschrift.png")
    image = QImage(200, 80, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.fillRect(10, 10, 180, 60, Qt.GlobalColor.red)
    painter.end()
    image.save(sig)

    app = QApplication.instance() or QApplication(sys.argv)
    win = Viewer()
    assert win.open_file(src), "Öffnen"
    assert len(win.pages) == 2, "Seitenzahl"
    point = QPointF(150, 200)
    assert win.add_text(point, "Test äöü ß\nZeile zwei") is not None, "Text"
    assert win.add_image(QPointF(150, 500), sig) is not None, "Bild"
    out_path = os.path.join(outdir, "ausgabe.pdf")
    assert win.write(out_path), "Speichern"
    result = fitz.open(out_path)
    text = result[0].get_text()
    assert "Hallo SyZ" in text, "Originaltext fehlt"
    assert "Test" in text and "Zeile zwei" in text, "eingefügter Text fehlt: " + repr(text)
    assert len(result[0].get_images()) == 1, "Bild fehlt"
    assert result.page_count == 2, "Seitenzahl nach Speichern"
    result.close()

    full = os.path.join(outdir, "druck.pdf")
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(full)
    win.print_pages(printer, fitz.open(out_path))
    printed = fitz.open(full)
    assert printed.page_count == 2, "Druck: Seitenzahl %d" % printed.page_count
    printed.close()

    cut = os.path.join(outdir, "ausschnitt.pdf")
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(cut)
    win.print_clip(printer, fitz.open(out_path), 0, fitz.Rect(50, 50, 450, 200))
    clipped = fitz.open(cut)
    assert clipped.page_count == 1, "Ausschnitt: Seitenzahl"
    assert clipped[0].rect.width > clipped[0].rect.height, "Ausschnitt nicht im Querformat"
    clipped.close()
    print("SELFTEST OK")
    return 0


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication(sys.argv)
        try:
            code = selftest(sys.argv[2])
        except AssertionError as exc:
            print("SELFTEST FEHLER:", exc)
            code = 1
        sys.exit(code)
    app = QApplication(sys.argv)
    app.setApplicationName("PDF-Viewer")
    win = Viewer()
    win.show()
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        win.open_file(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
