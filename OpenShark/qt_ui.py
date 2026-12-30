"""Qt desktop UI with painted gradients, light and geometry from the supplied reference."""
from copy import deepcopy
from dataclasses import replace
import math
import os
from pathlib import Path
import sys
import json
from queue import Queue, Empty
from threading import Thread

from PySide6.QtCore import Qt, QEvent, QObject, QRectF, QPointF, QTimer, Signal
from PySide6.QtGui import (QColor, QPainter, QPen, QBrush, QLinearGradient,
                           QRadialGradient, QPixmap, QFont, QPainterPath, QIcon, QIntValidator, QCursor)
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QGridLayout, QComboBox, QSpinBox, QSlider,
    QStackedWidget, QScrollArea, QCheckBox, QInputDialog, QFileDialog,
    QMessageBox, QMenu, QPlainTextEdit, QLineEdit, QDialog, QDialogButtonBox, QSizeGrip)
from .alerts import BatteryStepAlert
from .battery import format_duration
from .overlay import Toast
from .profiles import (ProfileStore, BUTTON_ACTIONS, DPI_STEP, MAX_DPI, MAX_SLEEP,
                       default_profile, validate_profile)
from .autostart import is_autostart_enabled, set_autostart
from .preferences import BATTERY_NOTICE_STEPS, DEFAULTS, save as save_preferences
from .memory import trim_working_set
from . import updates

ORANGE = "#ff790d"
COLORS = ("#ff3c3f", "#ff8213", "#e1df00", "#00e167", "#00caf4", "#974bff")
CHEVRON = (Path(getattr(sys,"_MEIPASS",Path(__file__).parent.parent))/"OpenShark/assets/chevron.svg").as_posix()
STYLE = '''
QWidget { color:#eef2f7; font-family:'Segoe UI'; font-size:13px; background:transparent; }
QDialog { background:#101922; }
QToolTip { background:#101a23; color:#eef2f7; border:1px solid #354758; padding:5px; }
QLabel { border:0; background:transparent; }
QPushButton,QComboBox,QSpinBox,QPlainTextEdit,QLineEdit {
 background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #15212b,stop:.45 #0d151c,stop:1 #090f14);
 border:1px solid #293a47; border-radius:10px; padding:8px 12px; }
QPushButton:hover,QComboBox:hover { border-color:#617383; background:#202c36; }
QPushButton:pressed { background:#382317; border-color:#ff790d; }
QPushButton:checked,QPushButton[accent="true"] {
 border-color:#ff790d; background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #422715,stop:.45 #1c1511,stop:1 #0c1014); }
QPushButton:disabled {color:#5b6875;border-color:#24303a;}
QComboBox { padding-right:25px; }
QComboBox::drop-down { border:0; width:24px; }
QComboBox::down-arrow {image:url("CHEVRON");width:14px;height:10px;}
QComboBox QAbstractItemView {background:#101a23;border:1px solid #354758;outline:0;selection-background-color:#422715;selection-color:#eef2f7;}
QSpinBox {padding:5px;border-radius:7px;selection-background-color:#85410c;}
QSpinBox QLineEdit {border:0;padding:0;margin:0;background:transparent;min-width:24px;}
QSpinBox::up-button,QSpinBox::down-button {width:0;}
QCheckBox { spacing:8px; color:#b7c4d2; }
QCheckBox::indicator {width:34px;height:18px;border-radius:9px;border:1px solid #485461;
 background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #34414c,stop:1 #111820);}
QCheckBox::indicator:checked {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #ff5a00,stop:1 #ffa24b);border-color:#ff8a26;}
QSlider::groove:horizontal {height:6px;border-radius:3px;background:#26333e;}
QSlider::sub-page:horizontal {border-radius:3px;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #ff5a00,stop:1 #ff9b45);}
QSlider::handle:horizontal {width:14px;height:14px;margin:-4px 0;border-radius:7px;background:#fff0e7;border:1px solid #ffb67e;}
QScrollArea { border:0; background:transparent; }
QScrollBar:vertical {width:5px;background:transparent;}
QScrollBar::handle:vertical {background:#263b49;border-radius:2px;min-height:30px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QMenu {background:#101a23;border:1px solid #354758;}
QMenu::item {padding:9px 20px;}
QMenu::item:selected {background:#593015;}
QScrollBar:horizontal {height:5px;background:transparent;}
QScrollBar::handle:horizontal {background:#263b49;border-radius:2px;min-width:30px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QAbstractScrollArea::corner {background:transparent;}
'''.replace("CHEVRON",CHEVRON)


def art_path(relative):
    start=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().parent
    bundled=Path(getattr(sys,"_MEIPASS",start))
    packaged=bundled/"OpenShark/vendor_art"/relative
    if packaged.is_file():return packaged
    for root in (start,*start.parents):
        path=root/"Attack Shark Software"/"res"/"skins"/relative
        if path.is_file():return path
    return None


def mouse_icon(index):
    pix=QPixmap(26,30);pix.fill(Qt.transparent);p=QPainter(pix);p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#8696a3"),1.2));p.setBrush(QColor("#111920"));p.drawRoundedRect(QRectF(5,2,16,25),7,7)
    if index in (0,1):
        p.setPen(Qt.NoPen);p.setBrush(QColor("#cf5d21"));p.drawRoundedRect(QRectF(6 if index==0 else 14,4,6,9),2,2)
    p.setPen(QPen(QColor("#8696a3"),1));p.drawLine(13,3,13,13);p.drawLine(6,14,20,14)
    p.setBrush(QColor("#fe8527" if index==2 else "#9ba7b0"));p.drawRoundedRect(QRectF(11,6,4,7),2,2)
    p.end();return QIcon(pix)


def label(text,size=13,color="#eef2f7",bold=False):
    w=QLabel(text)
    w.setStyleSheet(f"font-size:{size}px;color:{color};font-weight:{600 if bold else 400};")
    return w


def button(text,callback=None,accent=False):
    w=QPushButton(text)
    w.setCursor(Qt.PointingHandCursor)
    w.setProperty("accent",accent)
    w.setMinimumHeight(34)
    if callback:w.clicked.connect(callback)
    return w


class Panel(QFrame):
    def __init__(self,title=None):
        super().__init__()
        self.box=QVBoxLayout(self)
        self.box.setContentsMargins(16,13,16,14)
        self.box.setSpacing(9)
        if title:self.box.addWidget(label(title,18,bold=True))

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        rect=QRectF(self.rect()).adjusted(.6,.6,-.6,-.6)
        path=QPainterPath();path.addRoundedRect(rect,14,14)
        base=QLinearGradient(rect.topLeft(),rect.bottomRight())
        for at,color in ((0,"#19212b"),(.35,"#080e13"),(.72,"#060a0e"),(1,"#10202e")):base.setColorAt(at,QColor(color))
        p.fillPath(path,base);p.setClipPath(path)
        sheen=QRadialGradient(QPointF(rect.width()*.9,0),rect.width()*.85)
        sheen.setColorAt(0,QColor(70,109,146,58));sheen.setColorAt(1,QColor(0,0,0,0));p.fillRect(rect,sheen)
        glow=QRadialGradient(QPointF(5,rect.height()+40),180)
        glow.setColorAt(0,QColor(198,76,23,30));glow.setColorAt(1,QColor(0,0,0,0));p.fillRect(rect,glow)
        p.setClipping(False)
        pen=QLinearGradient(rect.topLeft(),rect.bottomRight());pen.setColorAt(0,QColor("#385066"));pen.setColorAt(.5,QColor("#1b2a36"));pen.setColorAt(1,QColor("#334e63"))
        p.setPen(QPen(QBrush(pen),1));p.drawPath(path)
        if self.height()>260:
            p.setClipPath(path);p.setPen(QPen(QColor(47,76,99,45),1))
            for offset in (0,17,34):
                p.drawLine(QPointF(rect.width()*.40,rect.height()-18-offset),QPointF(rect.width()*.78,rect.height()-42-offset))
                p.drawLine(QPointF(rect.width()*.78,rect.height()-42-offset),QPointF(rect.width()+15,rect.height()-120-offset))


class Backdrop(QWidget):
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor("#03080c"))
        for x,y,r,c in ((.53,0,.40,(31,59,91,95)),(.5,1,.34,(12,54,88,65)),(.13,1,.25,(119,45,13,55))):
            g=QRadialGradient(QPointF(self.width()*x,self.height()*y),self.width()*r)
            g.setColorAt(0,QColor(*c));g.setColorAt(1,QColor(0,0,0,0));p.fillRect(self.rect(),g)


class MouseScene(QWidget):
    def __init__(self,model):
        super().__init__();self.model=model;self.setMinimumSize(290,440)
        self.pix=QPixmap()
        self.set_model(model)

    def set_model(self,model):
        self.model=model
        path=art_path({"R1":"ms_3","X6":"ms_1","X11":"ms_4"}[model]+"/mouse.png")
        self.pix=QPixmap(str(path)) if path else QPixmap();self.update()

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.SmoothPixmapTransform)
        w,h=self.width(),self.height();cx=w/2;cy=h*.48;r=min(w*.48,h*.43)
        halo=QRadialGradient(QPointF(cx,cy),r*1.15)
        halo.setColorAt(0,QColor(27,39,51,30));halo.setColorAt(.7,QColor(249,102,12,14));halo.setColorAt(1,QColor(0,0,0,0))
        p.fillRect(self.rect(),halo)
        p.setPen(QPen(QColor("#1a3345"),1));p.drawEllipse(QPointF(cx,cy),r,r*1.18)
        for a in range(0,360,2):
            rad=math.radians(a);length=9 if a%10==0 else 4
            p.setPen(QPen(QColor(64,98,123,100 if a<200 else 55),1))
            p.drawLine(QPointF(cx+math.cos(rad)*r,cy+math.sin(rad)*r*1.18),QPointF(cx+math.cos(rad)*(r+length),cy+math.sin(rad)*(r*1.18+length)))
        ring=QRectF(cx-r,cy-r*1.18,r*2,r*2.36)
        for width,alpha in ((13,8),(7,22),(3,230)):
            p.setPen(QPen(QColor(255,110,20,alpha),width))
            p.drawArc(ring,156*16,42*16);p.drawArc(ring,-22*16,42*16)
        p.setPen(QColor("#773b24"));p.setFont(QFont("Segoe UI",25,QFont.Bold,True));p.drawText(12,48,self.model)
        # Technical floor grid, deliberately subtle under the product.
        p.setPen(QPen(QColor(41,72,92,40),1))
        for n in range(-7,8):p.drawLine(QPointF(cx+n*25,h*.83),QPointF(cx+n*48,h))
        for n in range(7):p.drawLine(QPointF(12,h*.83+n*14),QPointF(w-12,h*.83+n*14))
        height=min(h*.82,550);width=height*(self.pix.width()/self.pix.height() if not self.pix.isNull() else .56)
        target=QRectF(cx-width/2,cy-height/2,width,height)
        if target.right()<w-85:
            p.setPen(QColor("#20384b"));p.setFont(QFont("Segoe UI",15,QFont.Bold,True));p.drawText(w-110,38,"ATTACK");p.drawText(w-93,57,"SHARK")
        warm=QRadialGradient(QPointF(cx,cy+height*.35),width*.8)
        warm.setColorAt(0,QColor(255,111,33,42));warm.setColorAt(1,QColor(0,0,0,0));p.fillRect(self.rect(),warm)
        if not self.pix.isNull():
            p.drawPixmap(target,self.pix,QRectF(self.pix.rect()))
            if self.model=="R1":
                # Repaint numbered hotspots in the reference's orange finish.
                self.hotspots(p,target,[(x/225,y/398) for x,y in ((55,74),(163,74),(110,70),(17,147),(20,211),(110,145))])
                p.setFont(QFont("Segoe UI",30,QFont.Bold,True));p.setPen(QColor("#17222b"));p.drawText(QRectF(cx-30,target.y()+height*.80,60,45),Qt.AlignCenter,"A")
        else:
            shape=QPainterPath();shape.moveTo(cx,target.top())
            shape.cubicTo(target.left()+width*.10,target.top(),target.left(),target.top()+height*.10,target.left(),target.top()+height*.25)
            shape.lineTo(target.left()+width*.035,target.top()+height*.63)
            shape.cubicTo(target.left()+width*.06,target.bottom()-height*.07,target.left()+width*.28,target.bottom(),cx,target.bottom())
            shape.cubicTo(target.right()-width*.28,target.bottom(),target.right()-width*.06,target.bottom()-height*.07,target.right()-width*.035,target.top()+height*.63)
            shape.lineTo(target.right(),target.top()+height*.25)
            shape.cubicTo(target.right(),target.top()+height*.10,target.right()-width*.10,target.top(),cx,target.top());shape.closeSubpath()
            g=QLinearGradient(target.topLeft(),target.bottomRight());g.setColorAt(0,QColor("#fffdf7"));g.setColorAt(.6,QColor("#cdd2d6"));g.setColorAt(1,QColor("#939ba1"));p.fillPath(shape,g)
            p.setPen(QPen(QColor("#39434b"),1.5));p.drawLine(QPointF(cx,target.top()+2),QPointF(cx,target.top()+height*.26))
            wheel=QRectF(cx-width*.07,target.top()+height*.09,width*.14,height*.11)
            p.setPen(QPen(QColor("#252d33"),1));p.setBrush(QColor("#252d33"));p.drawRoundedRect(wheel,5,5)
            p.setPen(QPen(QColor("#ff790d"),2));p.drawLine(QPointF(cx,wheel.top()+3),QPointF(cx,wheel.bottom()-3))
            p.setPen(QPen(QColor("#39434b"),1.4));p.drawArc(QRectF(target.left()+width*.02,target.top()+height*.21,width*.96,height*.48),190*16,160*16)
            p.setPen(QPen(QColor(255,121,13,170),2));p.drawLine(QPointF(target.left()+1,target.top()+height*.22),QPointF(target.left()+1,target.top()+height*.57))
            for sy in (.39,.52):
                side=QRectF(target.left()-width*.015,target.top()+height*sy,width*.09,height*.075)
                p.setPen(QPen(QColor("#3c454c"),1));p.setBrush(QColor("#78858d"));p.drawRoundedRect(side,4,4)
            self.hotspots(p,target,((.25,.17),(.75,.17),(.5,.145),(.03,.4275),(.03,.5575),(.5,.33)))

    def hotspots(self,p,target,points):
        """Numbers that match the list of buttons on the left."""
        for n,(x,y) in enumerate(points,1):
            point=QPointF(target.x()+x*target.width(),target.y()+y*target.height());radius=12*target.width()/225
            g=QRadialGradient(point,radius*1.7);g.setColorAt(0,QColor(255,125,18,150));g.setColorAt(1,QColor(255,80,0,0))
            p.setPen(Qt.NoPen);p.setBrush(g);p.drawEllipse(point,radius*1.7,radius*1.7)
            grad=QLinearGradient(point-QPointF(0,radius),point+QPointF(0,radius));grad.setColorAt(0,QColor("#ff9b32"));grad.setColorAt(1,QColor("#ff6000"))
            p.setBrush(grad);p.setPen(QPen(QColor("#ffe6bf"),1));p.drawEllipse(point,radius,radius)
            p.setPen(Qt.white);p.setFont(QFont("Segoe UI",11,QFont.Bold));p.drawText(QRectF(point.x()-radius,point.y()-radius,radius*2,radius*2),Qt.AlignCenter,str(n))


class WheelGuard(QObject):
    """Scrolling the page must not remap a button or change a setting."""
    def eventFilter(self,widget,event):
        if event.type()==QEvent.Wheel:event.ignore();return True
        return False


class BatteryGauge(QWidget):
    def __init__(self):
        super().__init__();self.setFixedSize(66,34);self.level=None;self.charging=False
    def set_level(self,level,charging):
        if (level,charging)!=(self.level,self.charging):self.level,self.charging=level,charging;self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        color=QColor(battery_color(self.level,self.charging));p.setPen(QPen(color,2));p.setBrush(Qt.NoBrush)
        body=QRectF(2,2,55,30);p.drawRoundedRect(body,7,7)
        p.setPen(Qt.NoPen);p.setBrush(color);p.drawRoundedRect(QRectF(59,11,5,12),2,2)
        if self.level:p.drawRoundedRect(QRectF(6,6,max(4,47*self.level/100),22),4,4)
        if self.charging:
            bolt=QPainterPath(QPointF(33,5))
            for x,y in ((20,18),(28,18),(25,29),(39,15),(31,15)):bolt.lineTo(x,y)
            bolt.closeSubpath();p.setPen(QPen(QColor("#050a0d"),2));p.setBrush(QColor("#f4f9ff"));p.drawPath(bolt)


def battery_color(level,charging=False):
    if charging:return "#71c9f8"
    if level is None:return "#5b6875"
    return "#ff5d50" if level<=10 else "#ffb84d" if level<=20 else "#1aff84"


class DpiSlider(QSlider):
    """Logarithmic: equal travel per doubling, so 800-3200 is not all at the bottom."""
    dpiChanged=Signal(int)
    TRAVEL=1000
    def __init__(self,color,maximum,step):
        super().__init__(Qt.Vertical);self.setRange(0,self.TRAVEL);self.set_limits(maximum,step)
        self.valueChanged.connect(lambda position:self.dpiChanged.emit(self.dpi_at(position)))
        self.setFixedHeight(140);self.setFixedWidth(29)
        self.setStyleSheet(f'''QSlider::groove:vertical {{width:6px;border-radius:3px;background:#364049;}}
        QSlider::add-page:vertical {{border-radius:3px;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {color},stop:1 {color});}}
        QSlider::sub-page:vertical {{border-radius:3px;background:#364049;}}
        QSlider::handle:vertical {{height:12px;width:12px;margin:0 -4px;background:#fff;border:2px solid {color};border-radius:7px;}}''')
    def set_limits(self,maximum,step):self.maximum_dpi=maximum;self.step=step
    def dpi_at(self,position):
        dpi=100*(self.maximum_dpi/100)**(position/self.TRAVEL)
        return min(self.maximum_dpi,max(100,round(dpi/self.step)*self.step))
    def set_dpi(self,dpi):
        self.blockSignals(True);self.setValue(round(self.TRAVEL*math.log(dpi/100)/math.log(self.maximum_dpi/100)));self.blockSignals(False);self._dpi=dpi
    def keyPressEvent(self,event):
        move={Qt.Key_Up:1,Qt.Key_Right:1,Qt.Key_Down:-1,Qt.Key_Left:-1,Qt.Key_PageUp:10,Qt.Key_PageDown:-10}.get(event.key())
        if move is None:return super().keyPressEvent(event)
        self.dpiChanged.emit(min(self.maximum_dpi,max(100,self._dpi+move*self.step)))


class Toggle(QCheckBox):
    def __init__(self,text):
        super().__init__(text);self.setMinimumHeight(26);self.setMinimumWidth(158);self.setCursor(Qt.PointingHandCursor)
    def hitButton(self,pos):return self.rect().contains(pos)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor("#b5c4d2"));p.drawText(QRectF(0,0,self.width()-45,self.height()),Qt.AlignVCenter,self.text())
        track=QRectF(self.width()-40,(self.height()-22)/2,39,22)
        g=QLinearGradient(track.topLeft(),track.bottomRight());g.setColorAt(0,QColor("#ff5a00" if self.isChecked() else "#46515b"));g.setColorAt(1,QColor("#ff9a32" if self.isChecked() else "#111921"))
        p.setBrush(g);p.setPen(QPen(QColor("#ff8b28" if self.isChecked() else "#4d5862"),1));p.drawRoundedRect(track,11,11)
        p.setPen(Qt.NoPen);p.setBrush(QColor("#f4f5f6"));p.drawEllipse(QPointF(track.right()-11 if self.isChecked() else track.left()+11,track.center().y()),8.5,8.5)


class DpiInput(QLineEdit):
    valueChanged=Signal(int)
    def __init__(self):
        super().__init__();self._value=100;self._maximum=26000;self._step=50
        self.setStyleSheet("padding:3px 0;border:1px solid #293a47;border-radius:7px;background:#080e13;")
        self.editingFinished.connect(lambda:self.setValue(self.value()))
    def setRange(self,minimum,maximum):self.setMaximum(maximum)
    def setMaximum(self,maximum):self._maximum=maximum;self.setValidator(QIntValidator(100,maximum,self))
    def setSingleStep(self,step):self._step=step
    def value(self):
        """Typed text, rounded to a DPI the sensor accepts."""
        try:typed=int(self.text())
        except ValueError:return self._value
        return min(self._maximum,max(100,round(typed/self._step)*self._step))
    def focusOutEvent(self,event):
        self.setValue(self.value());super().focusOutEvent(event)
    def setValue(self,n):
        n=min(self._maximum,max(100,int(n)));changed=n!=self._value;self._value=n;self.setText(str(n))
        if changed:self.valueChanged.emit(n)


class Dashboard(QWidget):
    def __init__(self,monitor,show_request,exit_request,on_close,set_tray_enabled=lambda enabled:None,preferences=None):
        super().__init__();self.monitor=monitor;self.show_request=show_request;self.exit_request=exit_request;self.on_close=on_close;self.set_tray_enabled=set_tray_enabled
        self.preferences={**DEFAULTS,**(preferences or {"onboarding_complete":True,"start_with_windows":is_autostart_enabled(),"battery_in_taskbar":True})}
        self.store=ProfileStore();self.minimize_to_tray=self.preferences["battery_in_taskbar"];self.last=None;self.stage_seen=0;self.busy=False;self.job=None;self.waiting={}
        self.update_queue=Queue();self.release=None;self.offer_update=False;self.normal_geometry=None
        self.wheel_guard=WheelGuard(self);self.step_alert=BatteryStepAlert()
        self.dpi_toast=Toast("center",1500);self.battery_toast=Toast("right",5000)
        self.setWindowFlags(Qt.Window|Qt.FramelessWindowHint)
        self.setWindowTitle("ATTACK SHARK — OpenShark")
        available=self.screen().availableGeometry()
        self.setMinimumSize(min(900,available.width()),min(600,available.height()))
        self.resize(min(1536,available.width()),min(980,available.height()))
        self.move(available.center()-self.rect().center())
        self.setStyleSheet(STYLE)
        icon=Path(getattr(sys,"_MEIPASS",Path(__file__).parent.parent))/"OpenShark/openshark.ico"
        self.setWindowIcon(QIcon(str(icon)))
        QApplication.instance().setWindowIcon(QIcon(str(icon)))
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0)
        self.back=Backdrop();outer.addWidget(self.back)
        root=QVBoxLayout(self.back);root.setContentsMargins(0,0,14,9);root.setSpacing(0)
        header=QHBoxLayout();header.setContentsMargins(20,12,8,8);header.setSpacing(12)
        logo=QLabel();path=art_path("logo_2.png")
        if path:
            original=QPixmap(str(path));word=original.copy(60,0,original.width()-60,original.height())
            paint=QPainter(word);paint.setCompositionMode(QPainter.CompositionMode_SourceIn);paint.fillRect(word.rect(),QColor("#f7f8fa"));paint.end()
            paint=QPainter(original);paint.drawPixmap(60,0,word);paint.end()
            logo.setPixmap(original.scaled(235,50,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        else:logo.setText("ATTACK SHARK");logo.setStyleSheet("font-size:24px;font-weight:bold;font-style:italic;")
        logo.setFixedWidth(310);header.addWidget(logo);header.addStretch()
        device=Panel();device.box.setContentsMargins(15,3,20,3)
        self.device_name=label("",15,bold=True);self.device_status=label("",12)
        device.box.addWidget(self.device_name);device.box.addWidget(self.device_status)
        device.setFixedSize(278,62);header.addWidget(device);header.addStretch()
        for text,tip,action in (("⚙","Configurações",lambda:self.navigate("Configurações")),("—","Minimizar",self.move_to_background),
                                ("□","Maximizar ou restaurar",self.toggle_maximized),("×","Fechar",self.close)):
            control=button(text,action);control.setToolTip(tip);control.setFixedWidth(42);header.addWidget(control)
        root.addLayout(header)
        row=QHBoxLayout();row.setSpacing(14)
        sidebar=QWidget();sidebar.setFixedWidth(184);nav=QVBoxLayout(sidebar);nav.setContentsMargins(12,8,0,0);nav.setSpacing(6)
        self.nav={}
        for glyph,name in (("▣","Dispositivo"),("⌘","Macros"),("⚙","Configurações")):
            b=button(name,lambda checked=False,n=name:self.navigate(n));b.setCheckable(True);b.setFixedHeight(61)
            icon_pixmap=QPixmap(20,20);icon_pixmap.fill(Qt.transparent)
            painter=QPainter(icon_pixmap);painter.setPen(QColor("#b3c0cd"));painter.setFont(QFont("Segoe UI Symbol",15))
            painter.drawText(icon_pixmap.rect(),Qt.AlignCenter,glyph);painter.end()
            b.setIcon(QIcon(icon_pixmap));b.setIconSize(icon_pixmap.size())
            b.setStyleSheet('''QPushButton{border:0;border-left:4px solid transparent;border-radius:0;text-align:left;color:#b3c0cd;padding-left:19px;background:transparent;font-size:14px;}
            QPushButton:checked{border-left-color:#ff790d;color:#ff8b25;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #54280e,stop:.2 #26170d,stop:1 #070d11);}''')
            nav.addWidget(b);self.nav[name]=b
        nav.addStretch()
        row.addWidget(sidebar)
        self.stack=QStackedWidget();row.addWidget(self.stack,1);root.addLayout(row,1)
        self.home=self.scrollable(self.build_home());self.stack.addWidget(self.home)
        self.settings=self.scrollable(self.build_settings());self.stack.addWidget(self.settings)
        self.macros=self.build_macros();self.stack.addWidget(self.macros)
        footer=QHBoxLayout();self.feedback=label("",12,"#a8bdcc");self.feedback.setContentsMargins(198,3,0,0);footer.addWidget(self.feedback,1);footer.addWidget(QSizeGrip(self),0,Qt.AlignBottom|Qt.AlignRight);root.addLayout(footer)
        self.navigate("Dispositivo");self.sync_model(self.monitor.snapshot());self.render(self.monitor.snapshot())
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(150)
        QTimer.singleShot(1000, lambda: self.check_updates(automatic=True))

    @staticmethod
    def scrollable(page):
        """Small screens scroll instead of crushing the controls."""
        area=QScrollArea();area.setWidgetResizable(True);area.setWidget(page);area.viewport().setAutoFillBackground(False);page.setAutoFillBackground(False)
        return area

    def showEvent(self,event):
        super().showEvent(event);self.last=None  # drawn again: hidden windows are not rendered
        if not self.preferences["onboarding_complete"]:QTimer.singleShot(350,self.show_onboarding)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and event.position().y()<80 and self.normal_geometry is None:self.windowHandle().startSystemMove()
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.LeftButton and event.position().y()<80:self.toggle_maximized()

    def toggle_maximized(self):
        """Frameless windows would cover the taskbar with showMaximized()."""
        if self.normal_geometry is None:self.normal_geometry=self.geometry();self.setGeometry(self.screen().availableGeometry())
        else:self.setGeometry(self.normal_geometry);self.normal_geometry=None

    def build_home(self):
        home=QWidget();layout=QHBoxLayout(home);layout.setContentsMargins(0,2,0,0);layout.setSpacing(18)
        left=QVBoxLayout();left.setSpacing(14)
        buttons=Panel("Botões");buttons.box.setSpacing(7);self.button_menus=[]
        for i,action in enumerate(self.store.current["buttons"]):
            line=QHBoxLayout();line.setSpacing(12)
            badge=label(str(i+1),16,bold=True);badge.setAlignment(Qt.AlignCenter);badge.setFixedSize(34,34)
            badge.setStyleSheet("border-radius:17px;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ffb24b,stop:.4 #ff8317,stop:1 #f95a00);color:white;font-size:16px;")
            line.addWidget(badge);combo=QComboBox()
            for name in BUTTON_ACTIONS:combo.addItem(mouse_icon(i),name)
            combo.setCurrentText(action);combo.setMinimumHeight(43)
            combo.installEventFilter(self.wheel_guard)
            combo.currentTextChanged.connect(lambda text,n=i:self.remap(n,text));line.addWidget(combo,1);buttons.box.addLayout(line);self.button_menus.append(combo)
        buttons.box.addWidget(button("Restaurar Padrão",self.reset_buttons));left.addWidget(buttons)
        self.profiles_panel=Panel();self.profile_box=self.profiles_panel.box
        self.fill_profiles();left.addWidget(self.profiles_panel,1)
        leftw=QWidget();leftw.setLayout(left);layout.addWidget(leftw,27)

        middle=QVBoxLayout();middle.setSpacing(12)
        self.scene=MouseScene(self.store.model);middle.addWidget(self.scene,1)
        view=QHBoxLayout();view.addStretch();view.addWidget(label("2D",13,ORANGE,True));view.addWidget(label("   •   2,4 GHz / USB",12,"#7d94a9"));view.addStretch();middle.addLayout(view)
        battery=Panel("Bateria")
        inner=QFrame();inner.setStyleSheet("QFrame{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #050a0d,stop:1 #090f14);border-radius:12px;}")
        batrow=QHBoxLayout(inner);batrow.setContentsMargins(16,12,16,12)
        batrow.setSpacing(14);self.battery_gauge=BatteryGauge();batrow.addWidget(self.battery_gauge)
        self.battery_text=label("—",29,bold=True);batrow.addWidget(self.battery_text);batrow.addStretch()
        batdetails=QVBoxLayout();self.battery_note=label("Aguardando leitura",12,"#a8bdcc");batdetails.addWidget(self.battery_note);self.battery_connection=label("● Wireless",12,"#18ed7c");batdetails.addWidget(self.battery_connection);batrow.addLayout(batdetails)
        battery.box.addWidget(inner)
        averages=QHBoxLayout();averages.setSpacing(10);self.battery_stats={}
        for key,title in (("discharge","Duração média"),("charge","Recarga média"),("remaining","Tempo restante")):
            cell=QVBoxLayout();cell.setSpacing(1);cell.addWidget(label(title,11,"#8295a7"));value=label("Medindo…",14,bold=True);cell.addWidget(value);averages.addLayout(cell,1);self.battery_stats[key]=value
        self.battery_stats["discharge"].setToolTip("Horas de uso de 100% a 0%, medidas neste PC.\nAparece depois que o mouse gastar um nível completo.")
        self.battery_stats["charge"].setToolTip("Tempo de 0% a 100% no cabo, medido neste PC.\nAparece depois que o mouse recarregar um nível completo.")
        battery.box.addLayout(averages);middle.addWidget(battery)
        midw=QWidget();midw.setLayout(middle);layout.addWidget(midw,35)

        right=QVBoxLayout();right.setSpacing(12)
        dpi=Panel();head=QHBoxLayout();head.addWidget(label("DPI",22,bold=True));head.addStretch();head.addWidget(label("SEIS ESTÁGIOS",10,"#8295a7"));dpi.box.addLayout(head)
        stageframe=QFrame();stageframe.setStyleSheet("QFrame{background:#050b0f;border-radius:12px;}")
        stages=QHBoxLayout(stageframe);stages.setContentsMargins(7,12,7,9);stages.setSpacing(8)
        self.dpi_values=[];self.dpi_sliders=[];self.stage_markers=[]
        maximum=MAX_DPI[self.store.model];step=DPI_STEP[self.store.model]
        self.dpi_labels=[]
        for i,value in enumerate(self.store.current["dpi"]):
            col=QVBoxLayout();col.setAlignment(Qt.AlignHCenter);col.setSpacing(8)
            title=label(str(value),14);title.setAlignment(Qt.AlignCenter);col.addWidget(title);self.dpi_labels.append(title)
            slider=DpiSlider(COLORS[i],maximum,step);slider.set_dpi(value);slider.installEventFilter(self.wheel_guard);col.addWidget(slider,0,Qt.AlignHCenter)
            marker=button("",lambda checked=False,n=i:self.choose_stage(n+1));marker.setFixedSize(14,14);marker.setToolTip(f"Usar o estágio {i+1}");col.addWidget(marker,0,Qt.AlignHCenter);self.stage_markers.append(marker)
            spin=DpiInput();spin.setRange(100,maximum);spin.setSingleStep(step);spin.setValue(value);spin.setAlignment(Qt.AlignCenter);spin.setFixedHeight(30);spin.setMinimumWidth(48)
            slider.dpiChanged.connect(spin.setValue)
            spin.valueChanged.connect(lambda n,s=slider,l=title:(s.set_dpi(n),l.setText(str(n))))
            col.addWidget(spin);self.dpi_values.append(spin);self.dpi_sliders.append(slider);stages.addLayout(col,1)
        dpi.box.addWidget(stageframe)
        actions=QHBoxLayout();self.apply_button=button("Aplicar DPI ao mouse",lambda:self.apply_dpi(),True);actions.addWidget(self.apply_button,1);actions.addWidget(button("↶",self.reset_dpi));dpi.box.addLayout(actions);right.addWidget(dpi)
        polling=Panel("Taxa de Polling (Hz)");rates=QHBoxLayout();self.poll_buttons={}
        for rate in (125,250,500,1000):
            b=button(str(rate),lambda checked=False,r=rate:self.poll(r));b.setCheckable(True);rates.addWidget(b,1);self.poll_buttons[rate]=b
        polling.box.addLayout(rates);right.addWidget(polling)
        advanced=Panel("Configurações Avançadas");advgrid=QGridLayout();advgrid.setHorizontalSpacing(12);advgrid.setVerticalSpacing(8)
        self.angle=Toggle("Ângulo Snap");self.ripple=Toggle("Controle de Ripple")
        self.angle.toggled.connect(lambda value:self.flag("angle_snap",value));self.ripple.toggled.connect(lambda value:self.flag("ripple",value))
        advgrid.addWidget(self.angle,0,0);advgrid.addWidget(self.ripple,1,0)
        advgrid.addWidget(label("Tempo de resposta",12,"#a6b9cc"),0,1)
        self.response=QComboBox();self.response.installEventFilter(self.wheel_guard);self.response.addItems([f"{v} ms" for v in range(4,51,2)]);advgrid.addWidget(self.response,0,2)
        advgrid.addWidget(button("Propriedades do Windows",lambda:os.startfile("main.cpl")),2,0,1,2)
        advgrid.addWidget(button("Aplicar",self.apply_power),2,2);advanced.box.addLayout(advgrid);right.addWidget(advanced)
        power=Panel("Gerenciamento de Energia");energyrow=QHBoxLayout();energyrow.addWidget(label("Modo de conexão",12,"#a6b9cc"));energyrow.addStretch();self.power_mode=label("Wireless",12);energyrow.addWidget(self.power_mode);power.box.addLayout(energyrow)
        self.sleep=QSlider(Qt.Horizontal);self.sleep.setRange(1,MAX_SLEEP[self.store.model]*2);self.sleep.installEventFilter(self.wheel_guard)
        sleep_row=QHBoxLayout();sleep_row.addWidget(label("Tempo para dormir",12,"#a6b9cc"));sleep_row.addWidget(self.sleep,1);self.sleep_label=label("5 min",12);sleep_row.addWidget(self.sleep_label)
        self.sleep.valueChanged.connect(lambda value:self.sleep_label.setText(f"{value/2:g} min"));self.sleep.sliderReleased.connect(self.apply_power);power.box.addLayout(sleep_row)
        deep=QHBoxLayout();deep.addWidget(label("Sono profundo",12,"#a6b9cc"));self.deep_sleep=QSpinBox();self.deep_sleep.setRange(1,60);self.deep_sleep.setFixedWidth(62);self.deep_sleep.installEventFilter(self.wheel_guard);deep.addWidget(self.deep_sleep);deep.addWidget(label("minutos",12,"#a6b9cc"));deep.addStretch();deep.addWidget(button("Aplicar energia",self.apply_power));power.box.addLayout(deep)
        right.addWidget(power);right.addStretch()
        rightw=QWidget();rightw.setLayout(right);layout.addWidget(rightw,36)
        self.load_profile();return home

    def fill_profiles(self):
        while self.profile_box.count():
            item=self.profile_box.takeAt(0)
            if item.widget():item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    child=item.layout().takeAt(0)
                    if child.widget():child.widget().deleteLater()
        heading=QWidget();row=QHBoxLayout(heading);row.setContentsMargins(0,0,0,0);row.addWidget(label("Perfil",21,bold=True));row.addStretch();row.addWidget(button("＋ Novo Perfil",self.new_profile));self.profile_box.addWidget(heading)
        for i,profile in enumerate(self.store.profiles):
            line=QWidget();r=QHBoxLayout(line);r.setContentsMargins(0,0,0,0);r.setSpacing(6)
            b=button(f"{i+1}      {profile['name']}",lambda checked=False,n=i:self.choose_profile(n),i==self.store.index);b.setMinimumHeight(47);r.addWidget(b,1)
            menu=button("⋮",lambda checked=False,n=i:self.profile_menu(n));menu.setFixedWidth(34);r.addWidget(menu);self.profile_box.addWidget(line)
        self.profile_box.addStretch()
        tools=QWidget();row=QHBoxLayout(tools);row.setContentsMargins(0,0,0,0);row.addWidget(button("Importar",self.import_profile));row.addWidget(button("Exportar",self.export_profile));self.profile_box.addWidget(tools)

    def load_profile(self):
        p=self.store.current
        maximum=MAX_DPI[self.store.model];step=DPI_STEP[self.store.model]
        for spin,slider,title,n in zip(self.dpi_values,self.dpi_sliders,self.dpi_labels,p["dpi"]):
            spin.setMaximum(maximum);spin.setSingleStep(step);slider.set_limits(maximum,step)
            spin.setValue(n);slider.set_dpi(n);title.setText(str(n))
        for combo,text in zip(self.button_menus,p["buttons"]):combo.blockSignals(True);combo.setCurrentText(text);combo.blockSignals(False)
        for check,key in ((self.angle,"angle_snap"),(self.ripple,"ripple")):
            check.blockSignals(True);check.setChecked(p[key]);check.blockSignals(False)
        self.response.clear();self.response.addItems([f"{v} ms" for v in (range(2,26) if self.store.model=="X6" else range(4,51,2))]);self.response.setCurrentText(f"{p['response']} ms")
        self.sleep.setMaximum(MAX_SLEEP[self.store.model]*2);self.sleep.setValue(int(p["sleep"]*2));self.deep_sleep.setValue(p["deep_sleep"])
        self.update_selection()

    def update_selection(self):
        for i,b in enumerate(self.stage_markers):b.setStyleSheet(f"border:2px solid {COLORS[i]};border-radius:7px;padding:0;background:{COLORS[i] if i+1==self.store.current['active_stage'] else '#080e13'};")
        for rate,b in self.poll_buttons.items():b.setChecked(rate==self.store.current["polling"])

    def select_stage(self,n):self.store.current["active_stage"]=n;self.store.save();self.update_selection()

    def choose_stage(self,n):self.apply_dpi(n)

    def apply_dpi(self,stage=None):
        p=dict(self.store.current);p["dpi"]=[s.value() for s in self.dpi_values]
        if stage:p["active_stage"]=stage
        try:self.apply("dpi",validate_profile(p),confirm=True)
        except ValueError as e:self.feedback.setText(str(e))

    def reset_dpi(self):
        for spin,n in zip(self.dpi_values,default_profile(self.store.model)["dpi"]):spin.setValue(n)

    def reset_buttons(self):
        self.store.current["buttons"]=default_profile(self.store.model)["buttons"];self.store.save();self.load_profile();self.apply("buttons")

    def remap(self,i,text):
        buttons=self.store.current["buttons"].copy();buttons[i]=text
        if "Clique esquerdo" not in buttons:
            combo=self.button_menus[i];combo.blockSignals(True);combo.setCurrentText(self.store.current["buttons"][i]);combo.blockSignals(False)
            self.feedback.setText("Mantenha pelo menos um botão como Clique esquerdo");return
        self.store.current["buttons"]=buttons;self.store.save();self.apply("buttons")
    def poll(self,rate):self.store.current["polling"]=rate;self.store.save();self.update_selection();self.apply("polling")
    def flag(self,key,value):self.store.current[key]=value;self.store.save();self.apply("dpi")

    def apply_power(self):
        self.store.current.update(response=int(self.response.currentText().split()[0]),sleep=self.sleep.value()/2,deep_sleep=self.deep_sleep.value());self.store.save();self.apply("power")

    def apply(self,section,profile=None,confirm=False):
        """Send one section, or queue it if the mouse is still answering.

        With confirm=True the profile is stored only after the mouse accepts it.
        """
        job=(section,deepcopy(profile if profile is not None else self.store.current),
             (self.store.model,self.store.index) if confirm else None)
        if self.busy:
            if section=="all":self.waiting.clear()
            self.waiting[section]=job  # only the newest change of each section matters
            self.feedback.setText("Na fila: será enviado depois do ajuste anterior")
            return True
        return self.send(job)

    def send(self,job):
        try:self.monitor.apply(job[1],job[0])
        except Exception as e:
            self.feedback.setText(str(e))
            return False
        self.job=job;self.busy=True;self.apply_button.setEnabled(False);self.feedback.setText("Enviando ajustes ao mouse…")
        return True

    def finish_job(self,result):
        job,self.job=self.job,None
        self.busy=False;self.apply_button.setEnabled(True)
        if job and job[2]:
            if result[1] and job[2]==(self.store.model,self.store.index):
                for key in ("dpi","active_stage"):self.store.current[key]=job[1][key]
                self.store.save();self.update_selection()
            message=result[2]
        else:message=result[2] if result[1] else f"Salvo no perfil, mas não aplicado: {result[2]}"
        if self.waiting:self.send(self.waiting.pop(next(iter(self.waiting))))
        else:self.feedback.setText(message)

    def choose_profile(self,i):
        self.store.select(i);self.load_profile();self.fill_profiles()
        self.feedback.setText(f"{self.store.current['name']} carregado. Para enviar ao mouse, use ⋮ › Aplicar perfil")
    def new_profile(self):
        text,ok=QInputDialog.getText(self,"Novo perfil","Nome do perfil:")
        if ok and text:
            try:self.store.add(text);self.fill_profiles();self.load_profile()
            except ValueError as e:self.feedback.setText(str(e))

    def profile_menu(self,i):
        menu=QMenu(self);rename=menu.addAction("Renomear");reset=menu.addAction("Restaurar padrão");delete=menu.addAction("Excluir");apply=menu.addAction("Aplicar perfil")
        action=menu.exec(QCursor.pos())
        if not action:return
        self.store.select(i)
        if action==rename:
            text,ok=QInputDialog.getText(self,"Renomear perfil","Nome:",text=self.store.current["name"])
            if ok:
                try:self.store.rename(text)
                except ValueError as e:self.feedback.setText(str(e))
        elif action==reset:self.store.current.update(default_profile(self.store.model,self.store.current["name"]));self.store.save()
        elif action==delete:
            try:self.store.delete()
            except ValueError as e:self.feedback.setText(str(e))
        elif action==apply:self.apply("all")
        self.load_profile();self.fill_profiles()

    def import_profile(self):
        path,_=QFileDialog.getOpenFileName(self,"Importar perfil","","JSON (*.json)")
        if path:
            try:self.store.import_file(path);self.load_profile();self.fill_profiles()
            except Exception as e:self.feedback.setText(str(e))

    def export_profile(self):
        path,_=QFileDialog.getSaveFileName(self,"Exportar perfil",self.store.current["name"]+".json","JSON (*.json)")
        if path:
            try:self.store.export_file(path);self.feedback.setText("Perfil exportado")
            except OSError as e:self.feedback.setText(f"Não foi possível exportar: {e}")

    def build_settings(self):
        page=QWidget();box=QVBoxLayout(page);box.setContentsMargins(25,20,25,20)
        box.addWidget(label("Configurações",28,bold=True))
        panel=Panel("Inicialização e bandeja")
        self.auto_start=Toggle("Iniciar com o Windows");self.auto_start.setChecked(is_autostart_enabled());self.auto_start.toggled.connect(self.set_auto_start);panel.box.addWidget(self.auto_start)
        self.taskbar_battery=Toggle("Exibir bateria na área de notificação");self.taskbar_battery.setChecked(self.preferences["battery_in_taskbar"]);self.taskbar_battery.toggled.connect(self.set_taskbar_battery);panel.box.addWidget(self.taskbar_battery)
        panel.box.addWidget(label("Se o número ficar escondido na setinha, ative o OpenShark em Outros ícones da bandeja do sistema.",13,"#a1b4c5"));panel.box.addWidget(button("Abrir configurações da barra de tarefas",lambda:os.startfile("ms-settings:taskbar")));box.addWidget(panel)
        notices=Panel("Avisos na tela")
        self.dpi_notice=Toggle("Mostrar o DPI ao trocar de estágio");self.dpi_notice.setChecked(self.preferences["dpi_notice"]);self.dpi_notice.toggled.connect(lambda value:self.set_preference("dpi_notice",value));notices.box.addWidget(self.dpi_notice)
        line=QHBoxLayout();line.addWidget(label("Avisar a bateria ao descarregar",13,"#b5c4d2"));line.addStretch();self.battery_notice=QComboBox();self.battery_notice.setMinimumWidth(170)
        for step in BATTERY_NOTICE_STEPS:self.battery_notice.addItem(f"A cada {step}%" if step else "Desativado",step)
        self.battery_notice.setCurrentIndex(self.battery_notice.findData(self.preferences["battery_notice_step"]));self.battery_notice.installEventFilter(self.wheel_guard)
        self.battery_notice.currentIndexChanged.connect(lambda i:self.set_preference("battery_notice_step",self.battery_notice.itemData(i)));line.addWidget(self.battery_notice);notices.box.addLayout(line)
        notices.box.addWidget(label("Os avisos não recebem foco nem cliques e não aparecem sobre jogos ou apps em tela cheia.",13,"#a1b4c5"));box.addWidget(notices)
        update=Panel(f"Atualizações • OpenShark {updates.VERSION}")
        self.repo=QLineEdit(updates.saved_repository());update.box.addWidget(self.repo)
        self.update_label=label("GitHub Releases",13,"#a1b4c5");update.box.addWidget(self.update_label)
        actions=QHBoxLayout();self.check_button=button("Verificar atualizações",lambda:self.check_updates());self.install_button=button("Baixar e instalar",self.install_update,True);self.install_button.setEnabled(False);actions.addWidget(self.check_button);actions.addWidget(self.install_button);update.box.addLayout(actions);box.addWidget(update)
        box.addStretch();box.addWidget(button("Sair do OpenShark",self.on_close));return page

    def save_preferences(self):
        self.preferences["onboarding_complete"]=True
        try:self.preferences=save_preferences(self.preferences)
        except OSError as e:self.feedback.setText(f"Não foi possível salvar as preferências: {e}")

    def set_preference(self,key,value):self.preferences[key]=value;self.save_preferences()

    def set_auto_start(self,enabled):
        if set_autostart(enabled):
            self.preferences["start_with_windows"]=enabled;self.save_preferences()
        else:
            self.feedback.setText("Não foi possível alterar a inicialização do Windows")
            self.auto_start.blockSignals(True);self.auto_start.setChecked(not enabled);self.auto_start.blockSignals(False)

    def set_taskbar_battery(self,enabled):
        self.preferences["battery_in_taskbar"]=enabled
        self.minimize_to_tray=enabled
        self.set_tray_enabled(enabled)
        self.save_preferences()

    def show_onboarding(self):
        if self.preferences["onboarding_complete"] or QApplication.activeModalWidget():
            return
        dialog=QDialog(self);dialog.setWindowTitle("Configuração inicial");dialog.setModal(True);dialog.setMinimumWidth(440)
        box=QVBoxLayout(dialog);box.addWidget(label("Como você quer usar o OpenShark?",22,bold=True))
        box.addWidget(label("Você poderá mudar estas opções depois em Configurações.",13,"#a1b4c5"))
        start=Toggle("Iniciar o OpenShark junto com o Windows");start.setChecked(True);box.addWidget(start)
        battery=Toggle("Exibir a bateria na área de notificação do Windows");battery.setChecked(True);box.addWidget(battery)
        buttons=QDialogButtonBox();buttons.addButton("Salvar",QDialogButtonBox.AcceptRole);buttons.accepted.connect(dialog.accept);box.addWidget(buttons)
        if dialog.exec()!=QDialog.Accepted:
            return
        self.preferences["start_with_windows"]=start.isChecked()
        self.preferences["battery_in_taskbar"]=battery.isChecked()
        if not set_autostart(start.isChecked()):
            self.preferences["start_with_windows"]=False
            self.feedback.setText("A inicialização com o Windows não pôde ser configurada")
        self.minimize_to_tray=battery.isChecked()
        self.set_tray_enabled(battery.isChecked())
        self.save_preferences()
        if hasattr(self,"auto_start"):
            self.auto_start.blockSignals(True);self.auto_start.setChecked(self.preferences["start_with_windows"]);self.auto_start.blockSignals(False)
            self.taskbar_battery.blockSignals(True);self.taskbar_battery.setChecked(self.preferences["battery_in_taskbar"]);self.taskbar_battery.blockSignals(False)

    def build_macros(self):
        page=QWidget();box=QVBoxLayout(page);box.setContentsMargins(25,20,25,20);box.addWidget(label("Macros",28,bold=True))
        box.addWidget(label("Biblioteca local do perfil • envio ao firmware indisponível",14,"#a1b4c5"))
        self.macro_name=QComboBox();self.macro_name.currentIndexChanged.connect(self.load_macro);box.addWidget(self.macro_name)
        self.macro_editor=QPlainTextEdit();self.macro_editor.setPlaceholderText("Uma ação por linha: A, 50");box.addWidget(self.macro_editor,1)
        actions=QHBoxLayout();actions.addWidget(button("Nova macro",self.new_macro));actions.addWidget(button("Salvar",self.save_macro));actions.addWidget(button("Excluir",self.delete_macro));box.addLayout(actions);return page

    def refresh_macros(self):
        self.macro_name.blockSignals(True);self.macro_name.clear();self.macro_name.addItems([m["name"] for m in self.store.current["macros"]]);self.macro_name.blockSignals(False);self.load_macro()
    def load_macro(self,*args):
        i=self.macro_name.currentIndex()
        if hasattr(self,"macro_editor"):self.macro_editor.setPlainText("\n".join(f"{a['key']}, {a['delay']}" for a in self.store.current["macros"][i]["actions"]) if i>=0 else "")
    def new_macro(self):
        text,ok=QInputDialog.getText(self,"Nova macro","Nome:")
        if ok:
            try:self.store.add_macro(text);self.refresh_macros();self.macro_name.setCurrentIndex(self.macro_name.count()-1)
            except ValueError as e:self.feedback.setText(str(e))
    def save_macro(self):
        i=self.macro_name.currentIndex()
        if i<0:return
        try:
            actions=[]
            for line in self.macro_editor.toPlainText().splitlines():
                if not line.strip():continue
                key,_,delay=line.rpartition(",")
                if not key.strip() or not delay.strip().isdecimal() or int(delay)>60000:raise ValueError(f"Linha inválida: {line.strip()[:40]} (use Tecla, milissegundos)")
                delay=int(delay)
                actions.append({"key":key.strip()[:24],"delay":delay})
            if len(actions)>256:raise ValueError("Limite de 256 ações")
            self.store.current["macros"][i]["actions"]=actions;self.store.save();self.feedback.setText("Macro salva no perfil")
        except ValueError as e:self.feedback.setText(str(e))
    def delete_macro(self):
        i=self.macro_name.currentIndex()
        if i>=0:del self.store.current["macros"][i];self.store.save();self.refresh_macros()

    def navigate(self,name):
        for n,b in self.nav.items():b.setChecked(n==name)
        self.stack.setCurrentIndex(1 if name=="Configurações" else 2 if name=="Macros" else 0)
        if self.stack.currentIndex()==0:self.scene.update()
        if name=="Macros":self.refresh_macros()
        if name=="Configurações":  # may have been changed from the tray menu
            self.auto_start.blockSignals(True);self.auto_start.setChecked(is_autostart_enabled());self.auto_start.blockSignals(False)

    def check_updates(self, automatic=False):
        repo=self.repo.text();self.check_button.setEnabled(False);self.install_button.setEnabled(False);self.update_label.setText("Consultando GitHub…")
        def work():
            try:self.update_queue.put(("automatic" if automatic else "check",True,updates.check(repo)))
            except Exception as e:self.update_queue.put(("automatic" if automatic else "check",False,str(e)))
        Thread(target=work,daemon=True).start()
    def install_update(self):
        if not self.release:return
        self.check_button.setEnabled(False);self.install_button.setEnabled(False);self.update_label.setText("Baixando e verificando SHA-256…")
        def work():
            try:self.update_queue.put(("download",True,updates.download(self.release)))
            except Exception as e:self.update_queue.put(("download",False,str(e)))
        Thread(target=work,daemon=True).start()

    def sync_model(self,state):
        if state.model and state.model!=self.store.model:
            self.store.set_model(state.model);self.load_profile();self.fill_profiles();self.scene.set_model(state.model)

    def notify(self,state):
        """Stage changes and battery notices; also runs with the panel hidden."""
        self.sync_model(state)
        if state.active_stage and state.stage_event!=self.stage_seen:
            self.stage_seen=state.stage_event;stage=state.active_stage;self.select_stage(stage)
            dpi=self.store.current["dpi"][stage-1];self.feedback.setText(f"DPI {dpi} · estágio {stage}")
            if self.preferences["dpi_notice"]:self.dpi_toast.show_message(f"{dpi} DPI",f"Estágio {stage} de 6",COLORS[stage-1],6,stage)
        if self.step_alert.should_notify(state,self.preferences["battery_notice_step"]):
            detail=f"≈ {format_duration(state.remaining_seconds/3600)} de uso restante" if state.remaining_seconds else "Bateria do mouse"
            self.battery_toast.show_message(f"{'≈ ' if state.approximate else ''}{state.level}%",detail,battery_color(state.level),fraction=state.level/100)

    def render(self,state):
        if not state.connected:name,status,color="Nenhum mouse conectado","○  Desconectado","#8a99a8"
        else:
            name=f"Attack Shark {state.model}" if state.model else "Identificando mouse…"
            status,color=(("●  Carga completa · USB" if state.full else "●  Carregando · USB"),"#71c9f8") if state.wired else ("●  Conectado · 2,4 GHz","#13e67b")
        self.device_name.setText(name);self.device_status.setText(status);self.device_status.setStyleSheet(f"font-size:12px;color:{color};")
        charging=bool(state.charging);level=state.level
        self.battery_gauge.set_level(level,charging)
        self.battery_text.setText("—" if level is None else f"{'≈ ' if state.approximate else ''}{level}%")
        self.battery_note.setText("Sem leitura" if not state.connected else "Aguardando leitura" if level is None
                                  else f"Mouse informou {state.percent}%" if state.approximate else "Leitura do mouse")
        self.battery_note.setToolTip("Este modelo só informa a bateria de 10 em 10%.\nEntre duas leituras, o OpenShark estima o valor de 1 em 1%." if state.approximate else "")
        note,color=("Desconectado","#8a99a8") if not state.connected else ("● Carga completa","#71c9f8") if state.full else ("● Carregando","#71c9f8") if charging else ("● Em uso sem fio","#18ed7c")
        self.battery_connection.setText(note);self.battery_connection.setStyleSheet(f"font-size:12px;color:{color};")
        for key,hours in (("discharge",state.discharge_hours),("charge",state.charge_hours),
                          ("remaining",state.remaining_seconds and state.remaining_seconds/3600)):
            self.battery_stats[key].setText("—" if not state.connected or (key=="remaining" and state.full) else "Medindo…" if not hours
                                            else format_duration(hours)+(" até 100%" if key=="remaining" and charging else ""))
        self.power_mode.setText("—" if not state.connected else "Cabo USB" if state.wired else "Wireless · 2,4 GHz")

    def tick(self):
        if self.exit_request.is_set():QApplication.instance().quit();return
        if self.show_request.is_set():self.show_request.clear();self.showNormal();self.raise_();self.activateWindow()
        state=self.monitor.snapshot();self.notify(state)
        if self.isVisible():
            drawn=replace(state,last_seen=None)
            if drawn!=self.last:self.render(state);self.last=drawn
        while result:=self.monitor.poll_result():self.finish_job(result)
        while True:
            try:kind,success,data=self.update_queue.get_nowait()
            except Empty:break
            if kind=="download" and success:
                try:updates.install(data);self.on_close()
                except Exception as e:self.update_label.setText(str(e));self.check_button.setEnabled(True);self.install_button.setEnabled(True)
            elif kind=="download":
                self.update_label.setText(str(data));self.check_button.setEnabled(True);self.install_button.setEnabled(bool(self.release))
            else:
                self.check_button.setEnabled(True)
                if success:
                    self.release=data;self.update_label.setText(f"Versão {data['tag']} disponível" if data else "Você está na versão mais recente");self.install_button.setEnabled(bool(data))
                    self.offer_update=kind=="automatic" and bool(data)
                else:self.update_label.setText(str(data))
        # A dialog while hidden would steal the focus from a fullscreen game.
        if self.offer_update and self.isActiveWindow() and self.preferences["onboarding_complete"] and not QApplication.activeModalWidget():
            self.offer_update=False
            if QMessageBox.question(self,"Atualização disponível",f"OpenShark {self.release['tag']} está disponível. Deseja atualizar agora?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:self.install_update()

    def move_to_background(self):
        """Hide to the tray and release dashboard pages from physical memory."""
        if self.minimize_to_tray:
            self.hide()
            QTimer.singleShot(250, trim_working_set)
        else:
            self.showMinimized()

    def closeEvent(self,event):
        if self.minimize_to_tray:
            event.ignore()
            self.move_to_background()
        else:
            self.on_close()
            event.accept()
