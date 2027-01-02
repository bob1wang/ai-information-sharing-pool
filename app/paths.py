"""运行路径解析：源码运行与 PyInstaller 打包运行共用。

只读资源（web / templates / kit）从 sys._MEIPASS 读；
可写数据（data/config.json、pool.db、backups）放 exe 同目录，
避免 onefile 解包到临时目录后配置与索引丢失。
"""
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, 'frozen', False) and getattr(sys, '_MEIPASS', None))
RES = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent
HOME = Path(sys.executable).resolve().parent if FROZEN else RES
DATA = HOME / 'data'
