from qgis.PyQt.QtWidgets import QAction
from qgis.gui import (
    QgsRubberBand,
    QgsMapCanvasItem
)
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsPointXY,
    QgsWkbTypes
)
from qgis.PyQt.QtGui import (
    QColor,
    QFont,
    QPen,
    QIcon
)
from qgis.PyQt.QtCore import (
    Qt,
    QRectF
)
import os
import math

MESH1_LAT = 40.0 / 60.0   # 40分
MESH1_LON = 1.0           # 1度

def decideMeshLevel(scale):
    if scale > 6400000:                                 # スケール：640万超過　描かない
        return 0, None, None                            
    elif scale > 800000:                                # スケール：80万超過　1次メッシュ：約80km
        return 1, MESH1_LAT, MESH1_LON                  
    elif scale > 80000:                                 # スケール：80000超過 2次メッシュ：約10㎞
        return 2, MESH1_LAT / 8.0, MESH1_LON / 8.0
    elif scale > 40000:                                 # スケール：40000超過 3次メッシュ：約1km
        return 3, MESH1_LAT / 80.0, MESH1_LON / 80.0
    elif scale > 20000:                                 # スケール：20000超過 4次メッシュ：約500m
        return 4, MESH1_LAT / 160.0, MESH1_LON / 160.0
    elif scale > 10000:                                 # スケール：10000超過 5次メッシュ：約250m
        return 5, MESH1_LAT / 320.0, MESH1_LON / 320.0
    elif scale > 2000:                                  # スケール：2000超過  6次メッシュ：約125m
        return 6, MESH1_LAT / 640.0, MESH1_LON / 640.0
    else:                                               # スケール：2000以下  描かない
        return 0, None, None

def getMeshCode(meshLevel, lon, lat):
    if meshLevel < 1 or meshLevel > 6:
        return None
    
    xVal = int((lon/MESH1_LON - 100.0)* 640.0)
    yVal = int(lat/MESH1_LAT * 640.0)

    # 日本周辺のみ表示。緯度成分30未満or70以上、あるいは経度成分20未満or50以上は表示しない
    if yVal//640 < 30 or yVal//640 >= 70 or xVal//640 < 20 or xVal//640 >= 50:
        return None

    # 1次
    code = f"{yVal//640}{xVal//640}"
    if meshLevel == 1:
        return code

    # 2次
    code += f"{(yVal%640)//80}{(xVal%640)//80}"
    if meshLevel == 2:
        return code

    # 3次
    code += f"{(yVal%80)//8}{(xVal%80)//8}"
    if meshLevel == 3:
        return code

    quarterTiles = [[1,2],[3,4]]

    # 4次
    code += f"{quarterTiles[(yVal%8)//4][(xVal%8)//4]}"
    if meshLevel == 4:
        return code

    # 5次
    code += f"{quarterTiles[(yVal%4)//2][(xVal%4)//2]}"
    if meshLevel == 5:
        return code

    # 6次
    code += f"{quarterTiles[yVal%2][xVal%2]}"
     
    return code

class JpMeshImposer:

    def __init__(self, iface):
        self.iface = iface
        self.canvas = iface.mapCanvas()

        # 日本の標準地域メッシュ計算用
        # JGD2011 Geographic 2D (EPSG:6668)
        self.jgdCrs = QgsCoordinateReferenceSystem("EPSG:6668")
        
        self.transformFromMapToJgd = None
        self.transformFromJgdToMap = None
        
        self.rubberBand = QgsRubberBand(
            self.canvas,
            QgsWkbTypes.LineGeometry
        )
        self.rubberBand.setColor(QColor(255, 100, 100, 200))
        self.rubberBand.setWidth(2)

        self.meshOverlay = MeshCodeOverlay(self.canvas)
        
    def updateTransform(self):
        mapCrs = self.canvas.mapSettings().destinationCrs()

        # 表示上地図からJGDへの変換
        self.transformFromMapToJgd = QgsCoordinateTransform(
            mapCrs,
            self.jgdCrs,
            QgsProject.instance()
        )
        # JGDから表示地図への変換
        self.transformFromJgdToMap = QgsCoordinateTransform(
            self.jgdCrs,
            mapCrs,
            QgsProject.instance()
        )

    def onToggled(self, checked):
        self.meshOverlay.setVisible(checked)

        if checked:
            self.onExtentChanged()
        else:
            self.rubberBand.reset(QgsWkbTypes.LineGeometry)
            self.meshOverlay.clear()

        self.canvas.refresh()
            
    def initGui(self):
        self.canvas = self.iface.mapCanvas()

        iconPath = os.path.join(
            os.path.dirname(__file__),
            "icon.png"
        )
        self.action = QAction(
            QIcon(iconPath),
            "JpMeshImposer",
            self.iface.mainWindow()
        )
        self.action.setCheckable(True)
        self.action.setChecked(True)

        self.action.toggled.connect(self.onToggled)
        self.iface.addToolBarIcon(self.action)

        self.updateTransform()

        # 地図の移動・ズームを監視
        self.canvas.extentsChanged.connect(self.onExtentChanged)

        # 地図のCRS変化監視
        self.canvas.destinationCrsChanged.connect(self.onDestinationCrsChanged)

        print("JpMeshImposer loaded")

    def unload(self):

        if self.canvas:
            self.canvas.extentsChanged.disconnect(self.onExtentChanged)
            self.canvas.destinationCrsChanged.disconnect(self.onDestinationCrsChanged)
        self.iface.removeToolBarIcon(self.action)

        print("JpMeshImposer unloaded")

    def onExtentChanged(self):
        if not self.action.isChecked():
            return

        width = self.canvas.width()
        height = self.canvas.height()

        tr = self.canvas.getCoordinateTransform()

        # 画面の4隅から地図上の座標を求める
        corners = [
            tr.toMapCoordinates(0, 0),          # 左上
            tr.toMapCoordinates(width, 0),      # 右上
            tr.toMapCoordinates(width, height), # 右下
            tr.toMapCoordinates(0, height)      # 左下
        ]
     
        jgdCorners = [
            self.transformFromMapToJgd.transform(p)
            for p in corners
        ]

        xs = [p.x() for p in jgdCorners]
        ys = [p.y() for p in jgdCorners]

        # 
        xmin = max(min(xs), 120.0)
        xmax = min(max(xs), 150.0)
        ymin = max(min(ys), 20.0)
        ymax = min(max(ys), 46.666666666666)

        meshLevel, yInterval, xInterval = decideMeshLevel(self.canvas.scale())
        if meshLevel == 0:
            self.rubberBand.reset(QgsWkbTypes.LineGeometry)
            self.meshOverlay.clear()
        else:          
            lines = []
            xCount = math.ceil((xmax - xmin) / xInterval)
            for i in range(xCount):
                xVal = math.ceil(xmin/xInterval)*xInterval + xInterval*i
                p1 = self.transformFromJgdToMap.transform(QgsPointXY(xVal, ymin))
                p2 = self.transformFromJgdToMap.transform(QgsPointXY(xVal, ymax))

                lines.append([p1, p2])
            yCount = math.ceil((ymax - ymin) / yInterval)
            for i in range(yCount):
                yVal = math.ceil(ymin/yInterval)*yInterval + yInterval*i
                p1 = self.transformFromJgdToMap.transform(QgsPointXY(xmin, yVal))
                p2 = self.transformFromJgdToMap.transform(QgsPointXY(xmax, yVal))

                lines.append([p1, p2])

            multiLine = QgsGeometry.fromMultiPolylineXY(lines)
            self.rubberBand.setToGeometry(multiLine, None)

            # ラベルの用意
            self.meshOverlay.clear()
            labels = []
            # 西端・南端のメッシュラベルも描画対象に含めるため、―1から始める
            for y in range(-1, yCount):
                yVal = math.ceil(ymin/yInterval)*yInterval + yInterval*y + yInterval * 0.5
                for x in range(-1, xCount):
                    xVal = math.ceil(xmin/xInterval)*xInterval + xInterval*x + xInterval * 0.5
                    meshCode = getMeshCode(meshLevel, xVal, yVal)
                    if meshCode is not None:
                        point = QgsPointXY(xVal, yVal)
                        labels.append((self.transformFromJgdToMap.transform(point), meshCode))

            self.meshOverlay.setLabels(labels)

    def onDestinationCrsChanged(self):
        self.updateTransform()

class MeshCodeOverlay(QgsMapCanvasItem):

    def __init__(self, canvas):
        super().__init__(canvas)

        self.canvas = canvas

        # [(QgsPointXY, "64414288"), ...]
        self.labels = []

        self.font = QFont("Meiryo", 10)
        self.font.setBold(True)
        self.color = QColor(255, 0, 0)

    def setLabels(self, labels):
        self.labels = labels
        self.update()

    def clear(self):
        self.labels = []
        self.update()

    def boundingRect(self):
        return self.canvas.scene().sceneRect()

    def updatePosition(self):
        self.prepareGeometryChange()
        self.setPos(0, 0)

    def paint(self, painter, option, widget):
        painter.setFont(self.font)
        painter.setPen(QPen(self.color))
        
        for point, text in self.labels:

            if len(text) <= 8:
                br = painter.fontMetrics().boundingRect(text)
            else:
                majorPart = text[:8]
                minorPart = text[8:]
                text = f"{majorPart}\n - {minorPart}"
                br = painter.fontMetrics().boundingRect(majorPart)
                br.setHeight(br.height()*2)
        
            canvasPos = self.canvas.getCoordinateTransform().transform(point)
            rect = QRectF(
                canvasPos.x() - br.width()/2,
                canvasPos.y() - br.height()/2,
                br.width() + 2,
                br.height() + 2
            )
            # 白背景
            painter.fillRect(rect, QColor(255,255,255,196))
            painter.drawText(rect, Qt.AlignCenter, text)
        