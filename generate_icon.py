#!/usr/bin/env python3
import os
import shutil
import subprocess
from PySide6.QtGui import QImage, QPainter, QColor, QLinearGradient, QPainterPath, QPen
from PySide6.QtCore import Qt, QRectF

def main():
    # 1. Create a 1024x1024 transparent QImage
    size = 1024
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    
    # Grid config: 800px wide by 388px tall (aspect ratio approx 2:1)
    S = 182
    Gap = 24
    start_x = (1024 - 800) / 2
    start_y = (1024 - 388) / 2
    
    # 8 Colors in a rainbow:
    # Row 0: Red, Orange, Yellow, Green
    # Row 1: Blue, Indigo, Purple, Magenta
    colors = [
        # Row 0
        {
            "grad_start": QColor("#ff4757"), "grad_end": QColor("#ff6b81"), # Coral Red
            "bevel": QColor("#b32e3a")
        },
        {
            "grad_start": QColor("#ffa502"), "grad_end": QColor("#ff7f50"), # Orange
            "bevel": QColor("#c76200")
        },
        {
            "grad_start": QColor("#ffd32a"), "grad_end": QColor("#ffc048"), # Yellow
            "bevel": QColor("#cfa000")
        },
        {
            "grad_start": QColor("#2ed573"), "grad_end": QColor("#7bed9f"), # Green
            "bevel": QColor("#1b944c")
        },
        # Row 1
        {
            "grad_start": QColor("#1e90ff"), "grad_end": QColor("#70a1ff"), # Blue
            "bevel": QColor("#0060c2")
        },
        {
            "grad_start": QColor("#5352ed"), "grad_end": QColor("#70a1ff"), # Indigo to light blue
            "bevel": QColor("#2c2bb0")
        },
        {
            "grad_start": QColor("#9b59b6"), "grad_end": QColor("#be2edd"), # Purple
            "bevel": QColor("#6d3184")
        },
        {
            "grad_start": QColor("#fd79a8"), "grad_end": QColor("#e84393"), # Magenta/Pink
            "bevel": QColor("#b51e5e")
        }
    ]
    
    # A. Draw Drop Shadow for the entire grid first to make it a unified floating group
    for idx, c in enumerate(colors):
        row = idx // 4
        col = idx % 4
        x = start_x + col * (S + Gap)
        y = start_y + row * (S + Gap)
        
        # Outer ambient shadow (very soft, wide, offset +18)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 20))
        painter.drawRoundedRect(QRectF(x - 4, y + 18, S + 8, S + 8), 34, 34)
        
        # Core shadow (tighter, darker, offset +10)
        painter.setBrush(QColor(0, 0, 0, 45))
        painter.drawRoundedRect(QRectF(x, y + 10, S, S), 30, 30)
        
    # B. Draw Bevel & Colored Squares
    for idx, c in enumerate(colors):
        row = idx // 4
        col = idx % 4
        x = start_x + col * (S + Gap)
        y = start_y + row * (S + Gap)
        
        # Draw 3D Bevel/Extrusion
        painter.setPen(Qt.NoPen)
        painter.setBrush(c["bevel"])
        painter.drawRoundedRect(QRectF(x, y + 6, S, S), 30, 30)
        
        # Draw Front Face
        grad = QLinearGradient(x, y, x, y + S)
        grad.setColorAt(0.0, c["grad_start"])
        grad.setColorAt(1.0, c["grad_end"])
        
        painter.setBrush(grad)
        painter.drawRoundedRect(QRectF(x, y, S, S), 30, 30)
        
        # Draw glossy overlay/inner glow highlight
        # A thin semi-transparent white border on the top half
        path = QPainterPath()
        path.addRoundedRect(QRectF(x + 2, y + 2, S - 4, S - 4), 28, 28)
        
        painter.setPen(QPen(QColor(255, 255, 255, 90), 3))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        
        # Draw a soft glossy arc on the top part
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 25))
        painter.drawRoundedRect(QRectF(x + 5, y + 5, S - 10, S / 2 - 5), 25, 25)
        
    painter.end()
    
    # Save base 1024x1024 png inside icon.iconset folder
    os.makedirs("icon.iconset", exist_ok=True)
    img.save("icon.iconset/icon_512x512@2x.png")
    
    # Generate all resolutions for macOS iconset
    resolutions = {
        "icon_16x16.png": 16,
        "icon_16x16@2x.png": 32,
        "icon_32x32.png": 32,
        "icon_32x32@2x.png": 64,
        "icon_128x128.png": 128,
        "icon_128x128@2x.png": 256,
        "icon_256x256.png": 256,
        "icon_256x256@2x.png": 512,
        "icon_512x512.png": 512,
    }
    
    for filename, res in resolutions.items():
        scaled = img.scaled(res, res, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        scaled.save(f"icon.iconset/{filename}")
        
    # Compile using iconutil
    print("Compiling icon.icns using iconutil...")
    subprocess.run(["iconutil", "-c", "icns", "icon.iconset"], check=True)
    
    # Clean up iconset folder
    shutil.rmtree("icon.iconset")
    print("Successfully generated icon.icns!")

if __name__ == "__main__":
    main()
