# -*- coding: utf-8 -*-
"""卡車播放器 (Qt 版)  —  勾選資料夾 + 播放清單 + 播放次數排行榜 + 桌布背景(面板半透明)
第一次執行會自動安裝: PySide6 + PySide6-Addons (介面 / 影片播放)、pygame (音樂播放)、keyboard (全域快捷鍵，可選)
全域快捷鍵: F9 上一首 / F10 播放暫停 / F11 下一首
資料: 同資料夾的 player_config.json 與 player_stats.db (與舊 Tk 版共用，次數會保留)
不會修改、搬動你的任何音樂檔。"""
import ast, atexit, ctypes, datetime, hashlib, importlib, importlib.util, io, json, os, random, re, shutil, sqlite3, subprocess, sys, threading, time, urllib.parse, urllib.request, zipfile
import logging, logging.handlers, unicodedata


def _setup_ssl():
    """讓所有 urllib 連線 (下載 ffmpeg / yt-dlp、天氣、更新) 同時信任「Windows 憑證庫」和 certifi 內建的憑證。
    有些電腦的 Windows 憑證庫不完整 (沒更新過、或防毒軟體換過憑證)，只靠系統憑證會出現 CERTIFICATE_VERIFY_FAILED。
    憑證驗證本身仍然開著，沒有關掉。"""
    try:
        import ssl
        ctx = ssl.create_default_context()
        try:
            import certifi
            ctx.load_verify_locations(cafile=certifi.where())
        except Exception:
            pass
        urllib.request.install_opener(urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx)))
    except Exception:
        pass


_setup_ssl()

VERSION = 53     # 版本號 (整數)。每次發新版請把這個數字加 1，自動更新就是靠它判斷有沒有新版
UPDATE_DEFAULT_FILE = "ets2_player_qt.py"     # 只填「帳號/倉庫」時，預設去倉庫抓的檔名
UPDATE_SRC_DEFAULT = ""     # 這裡請維持空白！帳號與網址放在程式旁邊的 update_source.json (不要上傳到 GitHub、不要給別人)，程式碼裡就看不到你的帳號
UPDATE_CHECK_MIN = 30       # 程式開著時，每隔幾分鐘再檢查一次有沒有新版

FROZEN = bool(getattr(sys, "frozen", False))      # True = 打包成 EXE 後執行
APP_NAME = "卡車播放器"
EXE_NAME = "TruckPlayer.exe"
INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "TruckPlayer")
GITHUB_API = os.environ.get("TRUCK_GITHUB_API", "https://api.github.com")
ASSET_NAME_HINT = ".exe"

LAST_ERR = ""


def _pip(pkg):
    global LAST_ERR
    for extra in ([], ["--user"]):
        r = subprocess.run([sys.executable, "-m", "pip", "install", pkg, *extra], capture_output=True, text=True)
        if r.returncode == 0:
            return True
        LAST_ERR = f"[{pkg}] " + (r.stdout + r.stderr).strip()[-600:]
    return False


MM_ERR = ""


def _can_import(mod):
    """真的在另一個行程 import 一次 (find_spec 只看檔案在不在，版本不合或缺 DLL 還是會失敗)"""
    r = subprocess.run([sys.executable, "-c", f"import {mod}"], capture_output=True, text=True)
    return r.returncode == 0, (r.stderr or "").strip()[-400:]


def _pyside_version():
    from importlib import metadata
    for n in ("PySide6-Essentials", "PySide6"):
        try:
            return metadata.version(n)
        except Exception:
            pass
    return ""


def ensure_multimedia():
    global MM_ERR
    ok, err = _can_import("PySide6.QtMultimedia")
    if ok:
        return
    ver = _pyside_version()
    pin = f"=={ver}" if ver else ""
    print("正在安裝 / 修復 PySide6-Addons (影片播放要用) ...")
    _pip(f"PySide6-Addons{pin}")
    ok, err = _can_import("PySide6.QtMultimedia")
    if not ok and ver:        # 還是不行: 三個套件用同一版本強制重裝
        print("版本可能不一致，正在強制重裝 PySide6 全套 ...")
        for extra in ([], ["--user"]):
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--force-reinstall",
                                f"PySide6=={ver}", f"PySide6-Essentials=={ver}", f"PySide6-Addons=={ver}", *extra],
                               capture_output=True, text=True)
            if r.returncode == 0:
                break
        ok, err = _can_import("PySide6.QtMultimedia")
    if not ok:
        MM_ERR = err


def ensure_deps():
    importlib.invalidate_caches()
    if importlib.util.find_spec("PySide6") is None:
        print("正在下載安裝 PySide6 (介面，約 100MB，請稍候) ...")
        _pip("PySide6-Essentials") or _pip("PySide6")
    ensure_multimedia()
    if importlib.util.find_spec("pygame") is None:
        print("正在下載安裝 pygame ...")
        _pip("pygame") or _pip("pygame-ce")
    if importlib.util.find_spec("mutagen") is None:
        print("正在下載安裝 mutagen (讀取歌曲長度，進度條與隱藏清單比對要用) ...")
        _pip("mutagen")
    if importlib.util.find_spec("qrcode") is None:
        print("正在下載安裝 qrcode (分享到手機的 QR code 要用) ...")
        _pip("qrcode")
    if importlib.util.find_spec("wormhole") is None:
        print("正在下載安裝 magic-wormhole (傳歌給朋友要用，檔案比較大，要等一下) ...")
        _pip("magic-wormhole")
    if importlib.util.find_spec("keyboard") is None:
        print("正在下載安裝 keyboard ...")
        _pip("keyboard")
    if importlib.util.find_spec("edge_tts") is None:
        print("正在下載安裝 edge-tts (線上女聲，可選) ...")
        _pip("edge-tts")
    importlib.invalidate_caches()
    print("Python 版本:", sys.version.split()[0])


if not FROZEN:
    ensure_deps()      # EXE 版已經把套件都包好了，不需要再安裝
try:
    from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer, QVariantAnimation, Signal
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtGui import QAction, QColor, QFont, QIcon, QImageReader, QIntValidator, QImage, QPainter, QPen, QPixmap, QPolygonF, QRadialGradient, QLinearGradient, QBrush, QCursor
    from PySide6.QtWidgets import (QApplication, QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                                   QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSizeGrip, QSlider,
                                   QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QHeaderView, QMessageBox, QStyle, QProgressBar, QGraphicsDropShadowEffect, QMenu, QSystemTrayIcon, QBoxLayout, QSizePolicy, QInputDialog)
except ImportError as e:
    print("PySide6 安裝失敗:", e, "\n", LAST_ERR)
    input("按 Enter 結束")
    sys.exit(1)
try:
    import pygame
except ImportError:
    pygame = None
try:                                    # 影片解碼後端: 要在載入 QtMultimedia 之前就決定，所以直接先讀設定檔 (影片清單旁的「🎞 解碼」按鈕可以切換)
    with open(os.path.join(os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__)), "player_config.json"), encoding="utf-8") as _f:
        _vb = json.load(_f).get("v_backend", "")
    if _vb in ("ffmpeg", "windows") and not os.environ.get("QT_MEDIA_BACKEND"):
        os.environ["QT_MEDIA_BACKEND"] = _vb
except Exception:
    pass
try:                                    # 影片播放: Qt 的 QtMultimedia (在 PySide6-Addons 裡，ensure_deps 會自動安裝)
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    VIDEO_OK = True
except Exception as _e:
    VIDEO_OK = False
    MM_ERR = MM_ERR or str(_e)

SCRIPT = os.path.abspath(sys.executable if FROZEN else __file__)     # EXE 版: 這個 EXE 本身
HERE = os.path.dirname(SCRIPT)
CFG = os.path.join(HERE, "player_config.json")
DB = os.path.join(HERE, "player_stats.db")
EXTS = (".mp3", ".flac", ".wav", ".ogg", ".m4a")
VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v",
              ".ts", ".m2ts", ".mts", ".mpg", ".mpeg", ".3gp", ".ogv", ".vob", ".asf", ".divx", ".rmvb")
COUNT_AFTER_S = 30
SKIP_BEFORE_S = 10
COLD_SORT = "冷門榜(次數少→多)"
WP_MODES = ["每首歌換一張", "每 30 分鐘換一張", "每 1 小時換一張", "不換 (維持目前這張)"]
WP_INTERVAL = {"每 30 分鐘換一張": 1800, "每 1 小時換一張": 3600}
RECENT_SORT = "最近新增(7天)"
RECENT_DAYS = 7
FAV_SORT = "⭐ 最愛"                                  # 只看標了 ★ 的歌
PICK_SORT = "🔥 主打(我挑的)"                          # 只看標了 🔥 的歌 (🔥 一定也是 ★，是最愛裡面「最近主打」的小集合)
TOP_SORTS = {"🔥 主打(常聽前20)": 20, "🔥 主打(常聽前50)": 50}     # 自動主打: 累計播放次數最多的前 N 首，不用自己標
SORTS = ["常聽榜", FAV_SORT, PICK_SORT, *TOP_SORTS, "近期熱門(30天)", "最近播放", RECENT_SORT, "從沒聽過", "跳過最多", COLD_SORT, "資料夾順序"]
V_SORTS = [("name", "名稱 (預設)"), ("size_desc", "檔案大小：大 → 小"), ("size_asc", "檔案大小：小 → 大"),
           ("ctime_desc", "建立日期：新 → 舊"), ("ctime_asc", "建立日期：舊 → 新")]     # 影片清單的排序方式


MARK_KEEP_DAYS = 30       # 「記住位置」最多保留幾天 (從最後一次更新算起)


def human_size(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{int(n)} B" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


# ---------------- 記錄檔 ----------------
LOG_DIR = os.path.join(HERE, "logs")
LOG_FILE = os.path.join(LOG_DIR, "player.log")
LOG = logging.getLogger("truck")


def setup_logging():
    """記錄檔: logs/player.log。超過 1MB 自動換新檔，只保留最近 5 份舊檔 (最多約 6MB)，UTF-8 編碼。
    原則: 只記「發生了什麼事」(啟動、下載結果、錯誤)，不記密碼、Cookie、完整網址。
    如果資料夾寫不進去 (唯讀、被防毒擋)，就安靜略過，絕不影響播放器本身。"""
    if LOG.handlers:
        return
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s [%(threadName)s] %(message)s", "%Y-%m-%d %H:%M:%S"))
        LOG.addHandler(h)
    except Exception:
        LOG.addHandler(logging.NullHandler())
        return

    def _hook(t, v, tb):
        LOG.critical("未處理的錯誤", exc_info=(t, v, tb))
        try:
            sys.__excepthook__(t, v, tb)
        except Exception:
            pass
    sys.excepthook = _hook
    if hasattr(threading, "excepthook"):
        def _thook(a):
            LOG.critical("背景執行緒 %s 發生未處理的錯誤", getattr(a.thread, "name", "?"),
                         exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
        threading.excepthook = _thook
    LOG.info("==== 啟動 v%s  Python %s  %s ====", VERSION, sys.version.split()[0], "EXE" if FROZEN else "原始碼")


setup_logging()
try:                                                   # 版本資訊寫進記錄檔: 別人回報「影片比較暗 / 卡」時，一眼看出他用哪一版 Qt
    import platform
    import PySide6
    from PySide6.QtCore import qVersion
    LOG.info("版本: PySide6 %s｜Qt %s｜%s｜QT_MEDIA_BACKEND=%s", PySide6.__version__, qVersion(), platform.platform(),
             os.environ.get("QT_MEDIA_BACKEND", "(預設)"))
except Exception as _e:
    LOG.info("版本資訊讀取失敗: %s", _e)


class _Lap:
    """量一段流程每一步花了幾毫秒，結束時寫一行到記錄檔 (查「為什麼卡」用)"""
    def __init__(self, tag):
        self.tag, self.t0, self.last, self.parts = tag, time.perf_counter(), time.perf_counter(), []

    def mark(self, name):
        now = time.perf_counter()
        self.parts.append(f"{name} {int((now - self.last) * 1000)}ms")
        self.last = now

    def done(self):
        LOG.info("%s 共 %d ms｜%s", self.tag, int((time.perf_counter() - self.t0) * 1000), " | ".join(self.parts))

# tint = 面板底色(RGB)；text = 文字色；accent = 強調色；base = 沒有桌布時的背景色
THEMES = {
    "Discord 深色": dict(tint=(30, 31, 34), text="#f2f3f5", sub="#b5bac1", accent="#5865f2", base=(49, 51, 56)),
    "純黑":        dict(tint=(0, 0, 0), text="#f0f0f0", sub="#a0a0a0", accent="#e5a00d", base=(16, 16, 16)),
    "深藍":        dict(tint=(8, 16, 40), text="#e8eefc", sub="#9db0d8", accent="#fca311", base=(20, 33, 61)),
    "森林綠":      dict(tint=(12, 30, 20), text="#e6f2ea", sub="#a3bdaa", accent="#57cc99", base=(31, 45, 36)),
    "星空黑":      dict(tint=(6, 8, 28), text="#eef0ff", sub="#9aa5d8", accent="#8b6cff", base=(7, 10, 26), stars=True),
    "淺色":        dict(tint=(245, 245, 247), text="#1c1c1e", sub="#555560", accent="#2b6cb0", base=(230, 230, 235)),
}


# ---------------- 圖示 (播放鍵) ----------------
def draw_icon_pixmap(size):
    """程式自己畫的圖示: 圓角深色底 + 紫色漸層圓 + 白色播放鍵。視窗、工作列、系統匣、EXE 檔案圖示都用它。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    p.setPen(Qt.NoPen)
    bg = QLinearGradient(0, 0, 0, s)
    bg.setColorAt(0, QColor(54, 56, 66))
    bg.setColorAt(1, QColor(24, 25, 30))
    p.setBrush(QBrush(bg))
    p.drawRoundedRect(QRect(0, 0, size, size), s * 0.22, s * 0.22)
    g = QLinearGradient(s * 0.2, s * 0.15, s * 0.8, s * 0.85)
    g.setColorAt(0, QColor(139, 108, 255))
    g.setColorAt(1, QColor(88, 101, 242))
    p.setBrush(QBrush(g))
    m = s * 0.16
    p.drawEllipse(QRect(int(m), int(m), int(s - 2 * m), int(s - 2 * m)))
    p.setBrush(QColor(255, 255, 255))
    cx, cy, h = s * 0.5, s * 0.5, s * 0.17
    p.drawPolygon(QPolygonF([QPointF(cx - h * 0.62, cy - h), QPointF(cx - h * 0.62, cy + h), QPointF(cx + h * 1.1, cy)]))
    p.end()
    return pm


def app_icon():
    ic = QIcon()
    for n in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(draw_icon_pixmap(n))
    return ic


# ---------------- EXE 自我安裝 (資料夾 + 桌面捷徑) ----------------
def _ps_quote(t):
    return "'" + str(t).replace("'", "''") + "'"


def shortcut_script(target, workdir, name=APP_NAME):
    """產生 PowerShell 指令: 在桌面與開始功能表各建一個捷徑 (桌面位置被 OneDrive 搬走也能抓對)。"""
    return (
        "$ErrorActionPreference='Stop';"
        "$w=New-Object -ComObject WScript.Shell;"
        f"foreach($d in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){{"
        f"if(-not $d){{continue}};"
        f"$s=$w.CreateShortcut((Join-Path $d ({_ps_quote(name)}+'.lnk')));"
        f"$s.TargetPath={_ps_quote(target)};$s.WorkingDirectory={_ps_quote(workdir)};"
        f"$s.IconLocation=({_ps_quote(target)}+',0');$s.Description={_ps_quote(name)};$s.Save()}}"
    )


def make_shortcuts(target, workdir):
    import base64
    enc = base64.b64encode(shortcut_script(target, workdir).encode("utf-16-le")).decode()
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                       capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=60)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "PowerShell 失敗").strip()[-300:])


def spawn_clean(exe, args=()):
    """啟動另一個 EXE。PyInstaller 單檔版要清掉環境標記，新程式才會自己重新解壓縮，不會誤用舊的暫存資料夾。"""
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env["TRUCK_RESTART"] = "1"          # 新程式要等舊程式離開，不要誤以為「已經有一個在跑」
    for k in [k for k in env if k.startswith("_PYI") or k == "_MEIPASS2"]:
        env.pop(k, None)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([exe, *args], env=env, cwd=os.path.dirname(exe), close_fds=True, creationflags=flags)


def swap_file(new_path, target):
    """把 new_path 換成 target。Windows 不能覆蓋執行中的 EXE，但可以改名: 舊的先改成 .old，新的放到原名。失敗會還原。"""
    old = target + ".old"
    had = os.path.exists(target)
    if os.path.exists(old):
        try:
            os.remove(old)
        except OSError:
            os.replace(old, old + str(int(time.time())))
    if had:
        os.replace(target, old)
    try:
        os.replace(new_path, target)
    except Exception:
        if had:
            os.replace(old, target)
        raise


def cleanup_old():
    """啟動時順手刪掉上一次更新留下的 .old。"""
    if not FROZEN:
        return
    try:
        for n in os.listdir(HERE):
            if n.startswith(EXE_NAME) and (n.endswith(".old") or ".old" in n or n.endswith(".new")):
                try:
                    os.remove(os.path.join(HERE, n))
                except OSError:
                    pass
    except OSError:
        pass


def _flag(d, name):
    return os.path.exists(os.path.join(d, name))


def _write_flag(d, name):
    try:
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write("1")
    except OSError:
        pass


def install_self_if_needed():
    """EXE 第一次執行時詢問: 安裝到預設資料夾 / 自己選資料夾 / 不安裝直接在原地執行。
    選過之後 (資料夾裡會有標記檔) 就不會再問。回傳 True 表示已改由新位置啟動，這個行程要結束。"""
    if not FROZEN or os.environ.get("TRUCKPLAYER_NOINSTALL"):
        return False
    if _flag(HERE, "installed.flag") or _flag(HERE, "no_install.flag"):
        return False
    if os.path.normcase(os.path.abspath(HERE)) == os.path.normcase(os.path.abspath(INSTALL_DIR)):
        return False
    box = QMessageBox(QMessageBox.Question, APP_NAME, f"要把「{APP_NAME}」安裝起來嗎？\n\n"
                      f"・預設位置: {INSTALL_DIR}\n・也可以自己選資料夾 (例如 D 槽)\n"
                      "・會在桌面與開始功能表放上捷徑，之後更新會自動更新那一份\n・不會動你的任何音樂檔")
    b_def = box.addButton("安裝到預設位置", QMessageBox.AcceptRole)
    b_pick = box.addButton("選擇其他資料夾…", QMessageBox.AcceptRole)
    b_here = box.addButton("不安裝，就在目前這個資料夾執行", QMessageBox.RejectRole)
    box.setWindowIcon(app_icon())
    box.exec()
    clicked = box.clickedButton()
    if clicked is b_here:
        _write_flag(HERE, "no_install.flag")        # 之後不再詢問；設定檔、資料都放在這個 EXE 旁邊
        return False
    dest = INSTALL_DIR
    if clicked is b_pick:
        d = QFileDialog.getExistingDirectory(None, "選擇要安裝到哪個資料夾 (會在裡面建立 TruckPlayer 資料夾)")
        if not d:
            return False                              # 取消: 這次直接執行，下次再問
        dest = os.path.join(os.path.normpath(d), "TruckPlayer")
    elif clicked is not b_def:
        return False
    target = os.path.join(dest, EXE_NAME)
    try:
        os.makedirs(dest, exist_ok=True)
        tmp = target + ".new"
        shutil.copy2(SCRIPT, tmp)
        swap_file(tmp, target)
        _write_flag(dest, "installed.flag")
        try:
            make_shortcuts(target, dest)
        except Exception as e:
            QMessageBox.warning(None, APP_NAME, f"程式已安裝，但桌面捷徑沒建成功:\n{e}\n\n可以到 {dest} 自己對 {EXE_NAME} 按右鍵建立捷徑。")
        spawn_clean(target)
        return True
    except Exception as e:
        QMessageBox.critical(None, APP_NAME, f"安裝失敗，改為直接執行:\n{e}")
        return False


# ---------------- 資料庫 ----------------
class Stats:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS songs(
            fid TEXT PRIMARY KEY, path TEXT, plays INTEGER DEFAULT 0,
            skips INTEGER DEFAULT 0, last_played REAL DEFAULT 0)""")
        self.db.execute("CREATE TABLE IF NOT EXISTS play_log(fid TEXT, ts REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS favs(fid TEXT PRIMARY KEY, added REAL)")        # ★ 最愛
        self.db.execute("CREATE TABLE IF NOT EXISTS picks(fid TEXT PRIMARY KEY, added REAL)")       # 🔥 主打 (我挑的)，一定也在最愛裡
        self.db.commit()
        self.favs = {r[0] for r in self.db.execute("SELECT fid FROM favs")}                         # 放在記憶體裡，畫清單時查起來很快
        self.picks = {r[0] for r in self.db.execute("SELECT fid FROM picks")}

    def toggle_fav(self, fid):
        """★ 加入 / 移出最愛。移出最愛時，主打也一起拿掉。回傳現在是不是最愛"""
        if fid in self.favs:
            self.favs.discard(fid)
            self.picks.discard(fid)
            self.db.execute("DELETE FROM favs WHERE fid=?", (fid,))
            self.db.execute("DELETE FROM picks WHERE fid=?", (fid,))
            on = False
        else:
            self.favs.add(fid)
            self.db.execute("INSERT OR REPLACE INTO favs VALUES(?,?)", (fid, time.time()))
            on = True
        self.db.commit()
        return on

    def toggle_pick(self, fid):
        """🔥 設為 / 取消主打。設為主打時，沒有 ★ 的會順便標上 ★。回傳現在是不是主打"""
        if fid in self.picks:
            self.picks.discard(fid)
            self.db.execute("DELETE FROM picks WHERE fid=?", (fid,))
            on = False
        else:
            self.picks.add(fid)
            self.db.execute("INSERT OR REPLACE INTO picks VALUES(?,?)", (fid, time.time()))
            if fid not in self.favs:
                self.favs.add(fid)
                self.db.execute("INSERT OR REPLACE INTO favs VALUES(?,?)", (fid, time.time()))
            on = True
        self.db.commit()
        return on

    def clear_picks(self):
        self.picks.clear()
        self.db.execute("DELETE FROM picks")
        self.db.commit()

    def top_fids(self, present, n):
        """累計播放次數最多的前 n 首 (只算現在清單裡還在的歌，次數一樣就比較近播過的)"""
        out = set()
        for (fid,) in self.db.execute("SELECT fid FROM songs WHERE plays>0 ORDER BY plays DESC, last_played DESC"):
            if fid in present:
                out.add(fid)
                if len(out) >= n:
                    break
        return out

    _FID_CACHE = {}          # (路徑, 大小, 修改時間) -> 辨識值。同一個檔案沒變，重掃時就不用再讀 64KB (外接硬碟特別有感)

    @staticmethod
    def fid(path):
        try:
            st = os.stat(path)
            key = (path, st.st_size, st.st_mtime_ns)
            v = Stats._FID_CACHE.get(key)
            if v:
                return v
            with open(path, "rb") as f:
                head = f.read(65536)
            v = Stats._FID_CACHE[key] = hashlib.md5(head + str(st.st_size).encode()).hexdigest()
            return v
        except OSError:
            return hashlib.md5(path.encode("utf-8", "ignore")).hexdigest()

    def touch(self, fid, path):
        self.db.execute("INSERT OR IGNORE INTO songs(fid,path) VALUES(?,?)", (fid, path))
        self.db.execute("UPDATE songs SET path=? WHERE fid=?", (path, fid))

    def add_play(self, fid):
        now = time.time()
        self.db.execute("UPDATE songs SET plays=plays+1,last_played=? WHERE fid=?", (now, fid))
        self.db.execute("INSERT INTO play_log VALUES(?,?)", (fid, now))
        self.db.commit()

    def add_skip(self, fid):
        self.db.execute("UPDATE songs SET skips=skips+1 WHERE fid=?", (fid,))
        self.db.commit()

    def info(self, fid):
        return self.db.execute("SELECT plays,skips,last_played FROM songs WHERE fid=?", (fid,)).fetchone() or (0, 0, 0)

    def recent_count(self, fid, days=30):
        since = time.time() - days * 86400
        return self.db.execute("SELECT COUNT(*) FROM play_log WHERE fid=? AND ts>=?", (fid, since)).fetchone()[0]


def load_cfg():
    try:
        with open(CFG, encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    c.setdefault("folders", {})
    c.setdefault("volume", 70)
    c.setdefault("sort", "常聽榜")
    c.setdefault("theme", "Discord 深色")
    c.setdefault("panel_alpha", 45)        # 面板深度 0~100 (越小越透明，桌布越明顯)
    c.setdefault("wallpaper", "")
    c.setdefault("frameless", False)
    c.setdefault("wp_slide", False)        # 桌布幻燈片是否啟用
    c.setdefault("wp_dir", "")             # 幻燈片圖片資料夾
    c.setdefault("wp_source", "folder")    # 圖片來源: folder=整個資料夾 / picked=自己一張一張挑
    c.setdefault("wp_files", [])           # 自己挑的圖片 (依序)
    c.setdefault("wp_mode", WP_MODES[1])   # 換圖時機
    if c["wp_mode"] not in WP_MODES:
        c["wp_mode"] = WP_MODES[1]
    c.setdefault("wp_shuffle", False)      # 隨機換圖
    c.setdefault("wp_fade", True)          # 淡入淡出
    c.setdefault("dl_ack", False)          # 第一次開下載功能時，是否已按過「繼續」(進階功能警告)
    c.setdefault("dl_dir", "")             # 下載位置
    c.setdefault("dl_br", "192")
    c.setdefault("dl_seg", "8")
    c.setdefault("dl_playlist", True)
    c.setdefault("dl_aria2", True)
    c.setdefault("shuffle", False)         # 亂跳(隨機)模式是否開啟
    c.setdefault("video_marks", {})        # 「記住位置」的影片: {影片編號: {"pos": 秒, "ts": 最後更新時間, "name": 檔名}}，超過 30 天沒動就自動清掉
    c.setdefault("preload_audio", True)    # 播放前先把整首歌讀進記憶體 (≤100MB)，避免硬碟忙的時候音樂頓；想關掉就改成 false
    c.setdefault("shuffle_mode", "even")   # 亂跳怎麼抽: even=每首一樣 / hot=常聽的較常抽到 / cold=不常聽的較常抽到
    c.setdefault("update_src", "")         # 更新來源: GitHub 檔案網址 或 帳號/倉庫
    c.setdefault("update_auto", True)      # 啟動時自動檢查更新
    c.setdefault("update_skip", 0)         # 使用者按「稍後」略過的版本號 (不再自動提示這一版)
    c.setdefault("hidden_paths", [])       # 使用者選擇從清單隱藏的重複檔案 (不會刪檔)
    c.setdefault("drawer_open", False)     # 右側「定時/報時」抽屜是否展開
    c.setdefault("chime_hour", True)       # 整點報時
    c.setdefault("chime_half", True)       # 半點報時
    c.setdefault("chime_ampm", True)       # 報時加上「上午/下午」
    c.setdefault("weather_name", "")       # 報時時唸的地區名稱
    c.setdefault("weather_lat", None)      # 天氣地點座標
    c.setdefault("weather_lon", None)
    c.setdefault("chime_weather", True)    # 報時時一併報氣溫
    c.setdefault("chime_weather_extra", False)   # 也報天氣狀況與降雨機率
    c.setdefault("wx_daily", False)        # 每天早上7點、中午12點、晚上7點固定報天氣與降雨機率
    c.setdefault("close_to_tray", False)   # 按 ✕ 時是否縮到系統匣
    c.setdefault("tray_tip_shown", False)  # 第一次縮到系統匣時的說明氣泡是否已顯示
    c.setdefault("voice", "")              # 報時女聲 (空白 = 自動)
    c.setdefault("voice_rate", 0)          # 語速 -5 (慢) ~ +5 (快)
    c.setdefault("folders_open", True)     # 左側資料夾面板是否展開
    c.setdefault("tools_open", True)       # 資料夾清單下面那一排按鈕是否展開 (可收成一條橫桿，讓清單變高)
    c.setdefault("repeat", 0)              # 0=不循環 1=全部循環 2=單曲循環
    if c["repeat"] not in (0, 1, 2):
        c["repeat"] = 0
    c.setdefault("mode", "music")          # music = 音樂播放器 / video = 影片播放器
    c.setdefault("video_folders", [])      # 影片模式: 拖進來 / 加入的資料夾
    c.setdefault("video_files", [])        # 影片模式: 單獨加入的影片檔
    c.setdefault("video_off", [])          # 影片模式: 沒有勾選的影片 (預設全部勾選)
    c.setdefault("dl_vdir", "")            # 下載影片的存放位置
    c.setdefault("dl_vq", "1080p")         # 下載影片的畫質上限
    c.setdefault("search_open", True)      # 搜尋列是否展開 (可收成一個 🔍 按鈕)
    c.setdefault("auto_pause", True)       # 影片模式: 切到別的視窗就自動暫停
    c.setdefault("video_tools_open", True) # 影片清單下面的小抽屜 (下載影片…) 是否展開
    c.setdefault("lock", {})               # 資料夾鎖: 密碼雜湊、被鎖的資料夾、鎖之前硬碟上的隱藏狀態
    if not isinstance(c["lock"], dict):
        c["lock"] = {}
    c["lock"].setdefault("salt", "")
    c["lock"].setdefault("hash", "")
    c["lock"].setdefault("folders", [])
    c["lock"].setdefault("orig", {})
    c.setdefault("friend_dest", "")           # 傳歌給朋友: 收到的歌放哪 (空白 = 音樂資料夾裡的「朋友傳來的歌」)
    c.setdefault("friend_scope", 0)           # 傳歌給朋友: 上次提供給朋友挑的範圍
    c.setdefault("friend_rendezvous", "")     # 進階: 自己架的配對伺服器網址 (空白 = 預設的公開伺服器)
    c.setdefault("friend_relay", "")          # 進階: 自己架的中繼伺服器 tcp:主機:埠 (空白 = 預設)
    c["lock"].setdefault("open_until", 0)     # 臨時開放中: 到這個時間 (epoch 秒) 要藏回去；0 = 沒在開放。程式當機 / 被關掉時靠它，下次開啟才知道要立刻藏回去
    c.setdefault("lock_open_min", 15)         # 臨時開放的分鐘數 (上次選的)
    c.setdefault("video_list_on", True)    # 影片模式: 右邊的播放清單是否顯示
    c.setdefault("video_open", None)       # 影片模式: 展開中的資料夾 (None = 第一次，頂層資料夾預設展開)
    c.setdefault("v_backend", "")           # 影片解碼後端: "" = Qt 預設 / ffmpeg / windows (Windows 內建)，改了要重開程式
    c.setdefault("video_sort", "name")     # 影片模式: 清單排序 name=名稱 / size_desc=大→小 / size_asc=小→大
    if c["mode"] not in ("music", "video"):
        c["mode"] = "music"
    if not isinstance(c["video_marks"], dict):
        c["video_marks"] = {}
    _cut = time.time() - MARK_KEEP_DAYS * 86400
    c["video_marks"] = {k: v for k, v in c["video_marks"].items() if isinstance(v, dict) and v.get("ts", 0) >= _cut}
    if c["shuffle_mode"] not in ("even", "hot", "cold", "explore"):
        c["shuffle_mode"] = "even"
    if c["video_sort"] not in [k for k, _ in V_SORTS]:
        c["video_sort"] = "name"
    if c["theme"] not in THEMES:
        c["theme"] = "Discord 深色"
    return c


def save_cfg(c):
    try:
        with open(CFG, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def added_time(path):
    """檔案是什麼時候「加進電腦」的: 用檔案建立時間 (Windows 上複製 / 下載進來的檔案，建立時間就是那一刻)"""
    try:
        st = os.stat(path)
        return float(getattr(st, "st_birthtime", st.st_ctime))
    except OSError:
        return 0.0


HIDE_BITS = 0x2 | 0x4          # Windows 檔案屬性: 隱藏 (H) + 系統 (S)


def _win_attr_api():
    k = ctypes.windll.kernel32
    k.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
    k.GetFileAttributesW.restype = ctypes.c_uint32
    k.SetFileAttributesW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
    k.SetFileAttributesW.restype = ctypes.c_int
    return k


def hide_on_disk(path):
    """把資料夾在硬碟上設成「隱藏 + 系統」(檔案總管預設看不到，檔案內容不動)。回傳 (成功?, 原本的隱藏位元)"""
    if not IS_WIN:
        return False, 0
    try:
        k = _win_attr_api()
        a = k.GetFileAttributesW(str(path))
        if a == 0xFFFFFFFF:
            return False, 0
        return bool(k.SetFileAttributesW(str(path), a | HIDE_BITS)), a & HIDE_BITS
    except Exception:
        return False, 0


def restore_on_disk(path, orig_bits=0):
    """解除鎖定時，把硬碟上的隱藏狀態恢復成鎖之前的樣子"""
    if not IS_WIN:
        return False
    try:
        k = _win_attr_api()
        a = k.GetFileAttributesW(str(path))
        if a == 0xFFFFFFFF:
            return False
        return bool(k.SetFileAttributesW(str(path), (a & ~HIDE_BITS) | (int(orig_bits) & HIDE_BITS)))
    except Exception:
        return False


def _pw_hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 200000).hex()


def scan(folder, exts=EXTS):
    out = []
    for root, _, files in os.walk(folder):
        for n in files:
            if n.lower().endswith(exts):
                out.append(os.path.join(root, n))
    return out


def norm_title(path):
    """歌名正規化: 去掉括號內容、開頭曲序、複製字樣、標點空白，用來找「名稱相似」的重複"""
    n = os.path.splitext(os.path.basename(path))[0].lower().replace("_", " ")
    n = re.sub(r"[\(\[（【\{].*?[\)\]）】\}]", "", n)
    n = re.sub(r"^\s*\d{1,3}\s*[\.\-、\s]\s*", "", n)
    n = re.sub(r"[\s\-]*(copy|複製|副本)\s*\d*$", "", n)
    return re.sub(r"[^\w]", "", n)


def build_groups(tracks):
    """把 (fid, path) 清單分成重複群組: 內容相同(fid 相同) 或 正規化歌名相同 的歸同一組"""
    parent = list(range(len(tracks)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        parent[find(a)] = find(b)

    seen_fid, seen_name = {}, {}
    for i, (fid, p) in enumerate(tracks):
        if fid in seen_fid:
            union(i, seen_fid[fid])
        seen_fid[fid] = i
        nm = norm_title(p)
        if len(nm) >= 2:
            if nm in seen_name:
                union(i, seen_name[nm])
            seen_name[nm] = i
    g = {}
    for i, t in enumerate(tracks):
        g.setdefault(find(i), []).append(t)
    return [v for v in g.values() if len(v) >= 2]


class DupDialog(QDialog):
    """找重複歌曲: 勾選的檔案會從播放清單隱藏 (只是隱藏，不會刪除或搬動任何檔案)"""
    def __init__(self, parent, tracks, hidden, stats):
        super().__init__(parent)
        self.setWindowTitle("找重複歌曲")
        self.resize(1000, 620)
        self.stats = stats
        self.groups = build_groups(tracks)
        self.size = {}
        v = QVBoxLayout(self)
        self.info = QLabel("")
        v.addWidget(self.info)
        tip = QLabel("勾選 = 從播放清單隱藏。只是隱藏，不會刪除或搬動檔案；之後隨時可以回來取消勾選。")
        tip.setObjectName("sub")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["檔案 (勾選=隱藏)", "大小", "次數", "位置"])
        hd = self.tree.header()
        hd.setSectionResizeMode(0, QHeaderView.Stretch)
        hd.setSectionResizeMode(1, QHeaderView.Fixed)
        hd.setSectionResizeMode(2, QHeaderView.Fixed)
        hd.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tree.setColumnWidth(1, 90)
        self.tree.setColumnWidth(2, 60)
        self.tree.setRootIsDecorated(False)
        v.addWidget(self.tree, 1)
        self.items = {}      # path -> item
        for grp in self.groups:
            best = self._best(grp)
            same = len({f for f, _ in grp}) == 1
            title = os.path.splitext(os.path.basename(best[1]))[0]
            kind = "內容完全相同" if same else "名稱相似，內容不同 (可能是不同音質/版本，也可能只是同名)"
            gi = QTreeWidgetItem([f"{title}  —  {len(grp)} 個檔案，{kind}"])
            f = gi.font(0); f.setBold(True); gi.setFont(0, f)
            gi.setFlags(Qt.ItemIsEnabled)
            self.tree.addTopLevelItem(gi)
            gi.setFirstColumnSpanned(True)
            gi.setExpanded(True)
            for fid, path in sorted(grp, key=lambda t: self._rank(t)):
                mb = self._size(path) / 1048576
                it = QTreeWidgetItem([os.path.basename(path), f"{mb:.1f} MB", str(stats.info(fid)[0]), os.path.dirname(path)])
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked if path in hidden else Qt.Unchecked)
                it.setData(0, Qt.UserRole, path)
                it.setData(0, Qt.UserRole + 1, fid)
                it.setTextAlignment(1, Qt.AlignCenter)
                it.setTextAlignment(2, Qt.AlignCenter)
                gi.addChild(it)
                self.items[path] = it
        self.tree.itemChanged.connect(lambda *_: self._summary())

        row = QHBoxLayout()
        for txt, fn in (("勾選「內容完全相同」的多餘檔案", self.pick_same), ("每組只留一個 (勾選其餘)", self.pick_one),
                        ("全部取消勾選", self.pick_none), ("開啟檔案位置", self.open_loc)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        ok, no = QPushButton("套用"), QPushButton("取消")
        ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        row2.addWidget(ok)
        row2.addWidget(no)
        v.addLayout(row2)
        self._summary()

    def _size(self, path):
        if path not in self.size:
            try:
                self.size[path] = os.path.getsize(path)
            except OSError:
                self.size[path] = 0
        return self.size[path]

    def _rank(self, t):
        """排序/保留依據: 次數多 > 檔案大(通常音質好) > 路徑短"""
        return (-self.stats.info(t[0])[0], -self._size(t[1]), len(t[1]))

    def _best(self, grp):
        return min(grp, key=self._rank)

    def _set(self, path, on):
        self.items[path].setCheckState(0, Qt.Checked if on else Qt.Unchecked)

    def pick_same(self):
        self.tree.blockSignals(True)
        for grp in self.groups:
            by = {}
            for t in grp:
                by.setdefault(t[0], []).append(t)
            for same in by.values():
                if len(same) >= 2:
                    keep = self._best(same)
                    for t in same:
                        self._set(t[1], t is not keep)
        self.tree.blockSignals(False)
        self._summary()

    def pick_one(self):
        self.tree.blockSignals(True)
        for grp in self.groups:
            keep = self._best(grp)
            for t in grp:
                self._set(t[1], t is not keep)
        self.tree.blockSignals(False)
        self._summary()

    def pick_none(self):
        self.tree.blockSignals(True)
        for p in self.items:
            self._set(p, False)
        self.tree.blockSignals(False)
        self._summary()

    def open_loc(self):
        it = self.tree.currentItem()
        path = it.data(0, Qt.UserRole) if it else None
        if not path:
            return
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path)])
        except Exception:
            pass

    def checked(self):
        return [p for p, it in self.items.items() if it.checkState(0) == Qt.Checked]

    def _summary(self):
        n = sum(len(g) for g in self.groups)
        self.info.setText(f"找到 {len(self.groups)} 組疑似重複，共 {n} 個檔案；目前勾選 {len(self.checked())} 個要隱藏。")


def move_to_trash(path):
    """移到 Windows 資源回收筒 (可從回收筒還原)。失敗回傳 False，絕不會改成永久刪除。"""
    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        class OP(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        op = OP()
        op.wFunc = 3                                  # FO_DELETE
        op.pFrom = os.path.normpath(path) + "\0\0"
        op.fFlags = 0x40 | 0x10 | 0x4 | 0x400         # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
        r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return r == 0 and not op.fAnyOperationsAborted and not os.path.exists(path)
    except Exception:
        return False


def audio_length(path):
    try:
        import mutagen
        m = mutagen.File(path)
        return float(m.info.length) if m is not None and m.info is not None else None   # 沒有標籤的檔案 m 會是空的 (為假)，所以要用 is not None
    except Exception:
        return None


def compare_hidden(hidden, visible):
    """比對每個隱藏檔案在播放清單(未隱藏)裡有沒有同一首。
    回傳 {path: (等級, 說明, 對照檔路徑)}  等級 0=內容完全相同 1=名稱同且長度相近 2=名稱同但長度不同/無法比對 3=清單裡沒有保留版本"""
    vis_fid, vis_name = {}, {}
    for fid, p in visible:
        vis_fid.setdefault(fid, p)
        nm = norm_title(p)
        if len(nm) >= 2:
            vis_name.setdefault(nm, []).append(p)
    out = {}
    for fid, p in hidden:
        if fid in vis_fid:
            m = vis_fid[fid]
            out[p] = (0, f"✅ 與「{os.path.basename(m)}」內容完全相同", m)
            continue
        cands = vis_name.get(norm_title(p), [])
        if not cands:
            out[p] = (3, "🔴 清單裡沒有保留版本 (刪了就沒有這首了)", "")
            continue
        l0 = audio_length(p)
        best = None
        for c in cands:
            l1 = audio_length(c)
            d = abs(l0 - l1) if (l0 is not None and l1 is not None) else None
            if best is None or (d is not None and (best[1] is None or d < best[1])):
                best = (c, d)
        c, d = best
        name = os.path.basename(c)
        if d is None:
            out[p] = (2, f"🟠 名稱同「{name}」，但無法比對長度", c)
        elif d <= 3:
            out[p] = (1, f"🟡 疑似與「{name}」同一首 (長度只差 {d:.1f} 秒)", c)
        else:
            out[p] = (2, f"🟠 名稱同「{name}」，但長度差 {d:.0f} 秒，可能是不同版本", c)
    return out


class HiddenDialog(QDialog):
    """隱藏清單: 檢視被隱藏的歌、比對是否和清單裡的某首是同一首、取消隱藏，或移到資源回收筒"""
    def __init__(self, pl):
        super().__init__(pl)
        self.pl = pl
        self.setWindowTitle("隱藏清單")
        self.resize(1080, 620)
        v = QVBoxLayout(self)
        self.info = QLabel("")
        v.addWidget(self.info)
        tip = QLabel("這裡可以比對隱藏的歌跟播放清單裡的是不是同一首。刪除會移到「資源回收筒」，可以從回收筒還原。")
        tip.setObjectName("sub")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["隱藏的檔案", "比對結果 (和播放清單中的歌比)", "大小", "次數", "位置"])
        hd = self.tree.header()
        hd.setSectionResizeMode(0, QHeaderView.Interactive)
        hd.setSectionResizeMode(1, QHeaderView.Stretch)
        hd.setSectionResizeMode(2, QHeaderView.Fixed)
        hd.setSectionResizeMode(3, QHeaderView.Fixed)
        hd.setSectionResizeMode(4, QHeaderView.Interactive)
        self.tree.setColumnWidth(0, 230)
        self.tree.setColumnWidth(4, 200)
        self.tree.setColumnWidth(2, 80)
        self.tree.setColumnWidth(3, 56)
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        v.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for txt, fn in (("選取所有 ✅完全相同", self.sel_same), ("取消隱藏選取的歌", self.unhide), ("開啟檔案位置", self.open_loc)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        self.del_btn = QPushButton("🗑 刪除選取的檔案…")
        self.del_btn.clicked.connect(self.delete_sel)
        row.addWidget(self.del_btn)
        close = QPushButton("關閉")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)
        self._fill()

    def _fill(self):
        pl = self.pl
        hidden = set(pl.cfg["hidden_paths"])
        hid = [t for t in pl.all_tracks if t[1] in hidden]
        vis = [t for t in pl.all_tracks if t[1] not in hidden]
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = compare_hidden(hid, vis)
        finally:
            QApplication.restoreOverrideCursor()
        self.tree.clear()
        for fid, path in sorted(hid, key=lambda t: (res[t[1]][0], os.path.basename(t[1]).lower())):
            lv, txt, match = res[path]
            try:
                mb = os.path.getsize(path) / 1048576
            except OSError:
                mb = 0
            it = QTreeWidgetItem([os.path.basename(path), txt, f"{mb:.1f} MB", str(pl.stats.info(fid)[0]), os.path.dirname(path)])
            it.setData(0, Qt.UserRole, path)
            it.setData(0, Qt.UserRole + 1, lv)
            if match:
                it.setToolTip(1, "對照的檔案:\n" + match)
            it.setTextAlignment(2, Qt.AlignCenter)
            it.setTextAlignment(3, Qt.AlignCenter)
            self.tree.addTopLevelItem(it)
        n = len(hid)
        self.info.setText(f"隱藏了 {n} 首。" if n else "目前沒有隱藏的歌曲。")
        self.del_btn.setEnabled(n > 0)

    def _selected(self):
        return [(it.data(0, Qt.UserRole), it.data(0, Qt.UserRole + 1)) for it in self.tree.selectedItems()]

    def sel_same(self):
        self.tree.clearSelection()
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, Qt.UserRole + 1) == 0:
                it.setSelected(True)

    def unhide(self):
        sel = {p for p, _ in self._selected()}
        if not sel:
            return
        self.pl.cfg["hidden_paths"] = [p for p in self.pl.cfg["hidden_paths"] if p not in sel]
        save_cfg(self.pl.cfg)
        self.pl._filter_tracks()
        self._fill()

    def open_loc(self):
        it = self.tree.currentItem()
        path = it.data(0, Qt.UserRole) if it else None
        if not path:
            return
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path)])
        except Exception:
            pass

    def delete_sel(self):
        sel = self._selected()
        if not sel:
            QMessageBox.information(self, "刪除", "請先在清單中選取要刪除的檔案 (可按住 Ctrl 或 Shift 多選)。")
            return
        playing = self.pl.cur[1] if self.pl.cur else None
        if playing and any(p == playing for p, _ in sel):
            QMessageBox.warning(self, "刪除", "選取的檔案裡有正在播放的歌，請先停止播放再刪除。")
            return
        risky = sum(1 for _, lv in sel if lv == 3)
        unsure = sum(1 for _, lv in sel if lv in (1, 2))
        msg = f"要把選取的 {len(sel)} 個檔案移到資源回收筒嗎？(可從回收筒還原)"
        if unsure:
            msg += f"\n\n其中 {unsure} 個只是「名稱相似」，不一定是同一首。"
        if risky:
            msg += f"\n\n⚠ 其中 {risky} 個在播放清單裡沒有保留版本，刪除後播放器裡就沒有這些歌了。"
        if QMessageBox.question(self, "確認刪除", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        done, failed = set(), 0
        for path, _ in sel:
            if move_to_trash(path):
                done.add(path)
            else:
                failed += 1
        if done:
            pl = self.pl
            pl.all_tracks = [t for t in pl.all_tracks if t[1] not in done]
            pl.cfg["hidden_paths"] = [p for p in pl.cfg["hidden_paths"] if p not in done]
            save_cfg(pl.cfg)
            pl._filter_tracks()
            self._fill()
        if failed:
            QMessageBox.warning(self, "刪除", f"有 {failed} 個檔案沒能刪除 (可能正被其他程式使用，或沒有權限)，已保留原樣。")


# ---------------- 自動更新 (GitHub) ----------------
def file_update_src():
    """讀程式旁邊的 update_source.json: {"source": "帳號/倉庫"} (也可填完整檔案網址)。沒有這個檔就回傳空字串。"""
    try:
        with open(os.path.join(HERE, "update_source.json"), encoding="utf-8") as f:
            return str(json.load(f).get("source", "")).strip()
    except Exception:
        return ""


def default_src():
    return UPDATE_SRC_DEFAULT.strip() or file_update_src()


def parse_update_source(text):
    """把使用者貼的網址轉成要嘗試的 raw 網址清單。支援:
    1) https://github.com/帳號/倉庫/blob/分支/檔案.py   2) https://raw.githubusercontent.com/帳號/倉庫/分支/檔案.py
    3) https://github.com/帳號/倉庫  或  帳號/倉庫  (預設抓 main、master 分支的 UPDATE_DEFAULT_FILE)"""
    t = re.sub(r"[?#].*$", "", (text or "").strip()).rstrip("/")
    t = re.sub(r"^https?://", "", t)
    m = re.match(r"^raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$", t)
    if m:
        return ["https://raw.githubusercontent.com/%s/%s/%s/%s" % m.groups()]
    m = re.match(r"^(?:www\.)?github\.com/([^/]+)/([^/]+)/(?:blob|raw)/([^/]+)/(.+)$", t)
    if m:
        return ["https://raw.githubusercontent.com/%s/%s/%s/%s" % m.groups()]
    m = re.match(r"^(?:(?:www\.)?github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?$", t)
    if m:
        u, r = m.groups()
        return [f"https://raw.githubusercontent.com/{u}/{r}/{b}/{UPDATE_DEFAULT_FILE}" for b in ("main", "master")]
    return []


def fetch_text(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "ets2-player-updater", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(3 * 1024 * 1024 + 1)
    if len(data) > 3 * 1024 * 1024:
        raise ValueError("檔案異常大")
    return data.decode("utf-8")


def read_version(text):
    m = re.search(r"^VERSION\s*=\s*(\d+)", text, re.M)
    return int(m.group(1)) if m else None


def parse_repo(src):
    """從任何寫法 (網址或 帳號/倉庫) 取出 (帳號, 倉庫)。"""
    t = re.sub(r"[?#].*$", "", (src or "").strip()).rstrip("/")
    t = re.sub(r"^https?://", "", t)
    m = re.match(r"^raw\.githubusercontent\.com/([^/]+)/([^/]+)/", t)
    if not m:
        m = re.match(r"^(?:www\.)?github\.com/([^/]+)/([^/]+)", t)
    if not m:
        m = re.match(r"^([\w.-]+)/([\w.-]+?)(?:\.git)?$", t)
    return (m.group(1), re.sub(r"\.git$", "", m.group(2))) if m else None


def check_release(src):
    """EXE 版: 去 GitHub Releases 查最新版 (版本號取自標籤，例如 v13 → 13)，回傳 exe 的下載網址。"""
    rp = parse_repo(src)
    if not rp:
        return {"ok": False, "error": "沒有設定更新來源。"}
    try:
        req = urllib.request.Request(f"{GITHUB_API}/repos/{rp[0]}/{rp[1]}/releases/latest",
                                     headers={"User-Agent": "truck-player-updater", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read(2 * 1024 * 1024).decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"連不上 GitHub 或還沒有發佈任何版本 ({e})"}
    m = re.search(r"(\d+)", str(data.get("tag_name", "")))
    asset = next((a for a in data.get("assets", []) if str(a.get("name", "")).lower().endswith(ASSET_NAME_HINT)), None)
    if not m or not asset:
        return {"ok": False, "error": "最新的發佈裡找不到版本號或 .exe 檔。"}
    return {"ok": True, "version": int(m.group(1)), "url": asset["browser_download_url"], "exe": True,
            "size": int(asset.get("size") or 0), "digest": str(asset.get("digest") or "")}


def check_remote(src):
    """回傳 dict: ok, version, text, url 或 error"""
    if FROZEN:
        return check_release(src)
    urls = parse_update_source(src)
    if not urls:
        return {"ok": False, "error": "看不懂這個網址。請貼 GitHub 上檔案的網址，或「帳號/倉庫」。"}
    last = ""
    for u in urls:
        try:
            text = fetch_text(u)
        except Exception as e:
            last = f"{e}"
            continue
        v = read_version(text)
        if v is None:
            return {"ok": False, "error": "抓到了檔案，但裡面找不到 VERSION = 數字，可能不是這個播放器的檔案。"}
        return {"ok": True, "version": v, "text": text, "url": u}
    return {"ok": False, "error": f"連不上或找不到檔案 ({last})。請確認倉庫是公開的、網址和檔名正確。"}


class Updater(QObject):
    result = Signal(str, object)       # (tag, 結果 dict)

    def check(self, src, tag):
        threading.Thread(target=lambda: self.result.emit(tag, check_remote(src)), daemon=True).start()


class UpdateDialog(QDialog):
    def __init__(self, pl):
        super().__init__(pl)
        self.pl = pl
        self.res = None
        self.setWindowTitle("檢查更新")
        self.resize(640, 360)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"目前版本：v{VERSION}"))
        v.addWidget(QLabel("更新來源 (GitHub 檔案網址，或 帳號/倉庫):"))
        self.src = QLineEdit(pl.cfg["update_src"] or default_src())
        self.src.setPlaceholderText("例如 https://github.com/帳號/倉庫/blob/main/ets2_player_qt.py")
        v.addWidget(self.src)
        hint = QLabel(f"只填「帳號/倉庫」時，會抓 main (或 master) 分支裡的 {UPDATE_DEFAULT_FILE}。倉庫需要是公開的。")
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.auto = QCheckBox(f"自動檢查更新 (啟動時，以及每 {UPDATE_CHECK_MIN} 分鐘)")
        self.auto.setChecked(pl.cfg["update_auto"])
        v.addWidget(self.auto)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status, 1)
        row = QHBoxLayout()
        self.chk = QPushButton("檢查更新")
        self.chk.clicked.connect(self.check)
        row.addWidget(self.chk)
        self.go = QPushButton("下載並更新")
        self.go.clicked.connect(self.install)
        self.go.hide()
        row.addWidget(self.go)
        row.addStretch(1)
        close = QPushButton("關閉")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)

    def _save(self):
        self.pl.cfg["update_src"] = self.src.text().strip()
        self.pl.cfg["update_auto"] = self.auto.isChecked()
        save_cfg(self.pl.cfg)

    def check(self):
        self._save()
        self.go.hide()
        self.status.setText("檢查中…")
        self.chk.setEnabled(False)
        self.pl.updater.check(self.pl.cfg["update_src"] or default_src(), "manual")

    def on_result(self, res):
        self.chk.setEnabled(True)
        self.res = res
        if not res["ok"]:
            self.status.setText("⚠ " + res["error"])
        elif res["version"] > VERSION:
            self.status.setText(f"發現新版本 v{res['version']} (目前 v{VERSION})。\n按「下載並更新」會下載、換掉目前的程式檔，然後自動重新啟動。\n" +
                                ("舊版會暫時改名保留；" if FROZEN else "舊版會備份成同名的 .bak 檔；") + "設定、播放次數都不會變。")
            self.go.setText(f"下載並更新到 v{res['version']}")
            self.go.show()
        elif res["version"] == VERSION:
            self.status.setText(f"✅ 已經是最新版 (v{VERSION})。")
        else:
            self.status.setText(f"GitHub 上的版本 (v{res['version']}) 比你現在的 (v{VERSION}) 還舊，不更新。")

    def install(self):
        if self.res and self.res.get("ok"):
            self.pl.install_update(self.res, self)


class SeekSlider(QSlider):
    """播放進度條: 點哪裡就跳到哪裡，也可拖曳；放開時發出 seeked。"""
    seeked = Signal(int)

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setRange(0, 1000)
        self.dragging = False

    def _val_at(self, x):
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(x), max(1, self.width()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.dragging = True
            self.setValue(self._val_at(e.position().x()))
            e.accept()

    def mouseMoveEvent(self, e):
        if self.dragging:
            self.setValue(self._val_at(e.position().x()))
            e.accept()

    def mouseReleaseEvent(self, e):
        if self.dragging:
            self.dragging = False
            self.setValue(self._val_at(e.position().x()))
            self.seeked.emit(self.value())
            e.accept()


def fmt(s):
    s = int(max(0, s))
    if s >= 3600:                                      # 滿一小時: 1:05:09 (時:分:秒)；不到一小時維持 5:09
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def track_length(path):
    """歌曲長度(秒)。優先 mutagen (audio_length)，不行再用 pygame 載入量長度 (大檔案不嘗試)。失敗回 0"""
    n = audio_length(path)
    if n:
        return n
    try:
        if os.path.getsize(path) < 60 * 1024 * 1024:
            return float(pygame.mixer.Sound(path).get_length())
    except Exception:
        pass
    return 0.0


def fetch_stream(url, cb, timeout=20):
    """分段下載並回報進度 cb(已下載位元組, 總位元組或0)。回傳文字。"""
    req = urllib.request.Request(url, headers={"User-Agent": "ets2-player-updater", "Cache-Control": "no-cache"})
    buf = bytearray()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        total = int(r.headers.get("Content-Length") or 0)
        while True:
            chunk = r.read(8192)
            if not chunk:
                break
            buf += chunk
            if len(buf) > 3 * 1024 * 1024:
                raise ValueError("檔案異常大")
            cb(len(buf), total)
    return bytes(buf).decode("utf-8")


class UpdateWorker(QObject):
    progress = Signal(int, str)        # (目標百分比, 目前步驟文字)
    done = Signal(bool, str)           # (成功與否, 訊息)

    def __init__(self, res):
        super().__init__()
        self.res = res

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        res = self.res
        if res.get("exe"):
            return self._run_exe(res)
        try:
            self.progress.emit(2, "正在連線到 GitHub …")

            def cb(got, total):
                pct = 5 + int(65 * got / total) if total else 40
                self.progress.emit(min(pct, 70), f"下載最新版 … {got // 1024} KB")
            text = fetch_stream(res["url"], cb)
            self.progress.emit(75, "檢查檔案是否完整 …")
            ast.parse(text)                                   # 語法檢查: 壞掉的檔案絕不換上去
            if "class Player" not in text or read_version(text) != res["version"]:
                raise ValueError("下載到的檔案內容不對")
            self.progress.emit(85, "備份目前的版本 …")
            tmp = SCRIPT + ".new"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            shutil.copy2(SCRIPT, SCRIPT + ".bak")
            self.progress.emit(95, "安裝新版 …")
            os.replace(tmp, SCRIPT)
            self.progress.emit(100, "更新完成！")
            self.done.emit(True, "")
        except Exception as e:
            self.done.emit(False, str(e))


def _worker_run_exe(self, res):
    """EXE 版更新: 下載新的 exe → 核對 → 舊的改名成 .old → 新的放到原名。失敗會還原，目前版本不受影響。"""
    tmp = SCRIPT + ".new"
    try:
        self.progress.emit(2, "正在連線到 GitHub …")
        req = urllib.request.Request(res["url"], headers={"User-Agent": "truck-player-updater"})
        h = hashlib.sha256()
        got = 0
        with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or res.get("size") or 0)
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                pct = 5 + int(80 * got / total) if total else 40
                self.progress.emit(min(pct, 85), f"下載最新版 … {got / 1048576:.1f} MB" + (f" / {total / 1048576:.1f} MB" if total else ""))
        self.progress.emit(88, "檢查檔案是否完整 …")
        with open(tmp, "rb") as f:
            if f.read(2) != b"MZ" or got < 1_000_000:
                raise ValueError("下載到的不是正常的程式檔")
        dg = res.get("digest", "")
        if dg.startswith("sha256:") and dg[7:].lower() != h.hexdigest().lower():
            raise ValueError("檔案核對碼不符，可能下載不完整")
        self.progress.emit(94, "安裝新版 …")
        swap_file(tmp, SCRIPT)
        self.progress.emit(100, "更新完成！")
        self.done.emit(True, "")
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        self.done.emit(False, str(e))


UpdateWorker._run_exe = _worker_run_exe


class UpdateProgress(QDialog):
    """更新進度視窗: 圓角卡片、漸層進度條、百分比、步驟文字。"""
    def __init__(self, pl, res):
        super().__init__(pl)
        self.pl = pl
        self.res = res
        self.ok = False
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        th = pl.th
        r, g, b = th["tint"]
        acc, txt, sub = th["accent"], th["text"], th["sub"]
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        card = QFrame()
        card.setObjectName("upcard")
        outer.addWidget(card)
        sh = QGraphicsDropShadowEffect(self)
        sh.setBlurRadius(40)
        sh.setOffset(0, 8)
        sh.setColor(QColor(0, 0, 0, 170))
        card.setGraphicsEffect(sh)
        self.setStyleSheet(f"""
            QFrame#upcard {{ background-color: rgb({min(255,r+16)},{min(255,g+16)},{min(255,b+16)}); border: 1px solid rgba(255,255,255,45); border-radius: 18px; }}
            QLabel {{ background: transparent; color: {txt}; font-family: "Microsoft JhengHei UI", "Noto Sans CJK TC", sans-serif; }}
            QLabel#uptitle {{ font-size: 22px; font-weight: bold; }}
            QLabel#upver {{ font-size: 15px; color: {acc}; font-weight: bold; }}
            QLabel#upstep {{ font-size: 13px; color: {sub}; }}
            QLabel#uppct {{ font-size: 40px; font-weight: bold; color: {txt}; }}
            QLabel#upicon {{ font-size: 34px; }}
            QProgressBar {{ background-color: rgba(255,255,255,30); border: none; border-radius: 7px; height: 14px; }}
            QProgressBar::chunk {{ border-radius: 7px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {acc}, stop:1 #ffffff); }}
            QPushButton {{ background-color: rgba(255,255,255,34); border: none; border-radius: 9px; padding: 8px 22px; color: {txt}; font-size: 13px; }}
            QPushButton:hover {{ background-color: {acc}; color: #ffffff; }}
        """)
        v = QVBoxLayout(card)
        v.setContentsMargins(32, 26, 32, 26)
        v.setSpacing(10)
        top = QHBoxLayout()
        ic = QLabel("🚚")
        ic.setObjectName("upicon")
        top.addWidget(ic)
        tt = QVBoxLayout()
        tt.setSpacing(2)
        self.title = QLabel("正在更新播放器")
        self.title.setObjectName("uptitle")
        tt.addWidget(self.title)
        ver = QLabel(f"v{VERSION}   →   v{res['version']}")
        ver.setObjectName("upver")
        tt.addWidget(ver)
        top.addLayout(tt, 1)
        self.pct = QLabel("0%")
        self.pct.setObjectName("uppct")
        top.addWidget(self.pct)
        v.addLayout(top)
        v.addSpacing(8)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(14)
        v.addWidget(self.bar)
        self.step = QLabel("準備中 …")
        self.step.setObjectName("upstep")
        self.step.setWordWrap(True)
        v.addWidget(self.step)
        self.btnrow = QHBoxLayout()
        self.btnrow.addStretch(1)
        self.close_btn = QPushButton("關閉")
        self.close_btn.clicked.connect(self.reject)
        self.close_btn.hide()
        self.btnrow.addWidget(self.close_btn)
        v.addLayout(self.btnrow)
        self.setFixedSize(520, 260)

        # 進度條平滑動畫: 目標值由工作執行緒給，畫面上緩緩追上去 (下載很快時也看得清楚)
        self.target = 0
        self.shown = 0.0
        self.smooth = QTimer(self)
        self.smooth.timeout.connect(self._anim)
        self.smooth.start(16)
        self.worker = UpdateWorker(res)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        QTimer.singleShot(250, self.worker.start)

    def _on_progress(self, pct, text):
        self.target = max(self.target, pct)
        self.step.setText(text)

    def _anim(self):
        if self.shown < self.target:
            self.shown = min(self.target, self.shown + max(0.35, (self.target - self.shown) * 0.08))
            v = int(self.shown)
            self.bar.setValue(v)
            self.pct.setText(f"{v}%")
        if self.ok and self.shown >= 100:
            self.smooth.stop()
            self.title.setText("更新完成")
            self.step.setText("正在重新啟動播放器 …")
            QTimer.singleShot(900, self.accept)

    def _on_done(self, ok, msg):
        if ok:
            self.ok = True
            self.target = 100
        else:
            self.smooth.stop()
            self.title.setText("更新失敗")
            self.step.setText(f"目前版本不受影響。\n原因: {msg}")
            self.close_btn.show()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and not self.ok and self.close_btn.isVisible():
            self.reject()


class UpdateToast(QFrame):
    """左下角的小提示框: 有新版時浮在畫面上，不擋住操作。"""
    def __init__(self, pl):
        super().__init__(pl)
        self.pl = pl
        self.res = None
        self.setObjectName("toast")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(8)
        self.lbl = QLabel("")
        self.lbl.setObjectName("toasttxt")
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        row = QHBoxLayout()
        self.yes = QPushButton("是，現在更新")
        self.no = QPushButton("稍後")
        self.yes.clicked.connect(self._yes)
        self.no.clicked.connect(self._no)
        row.addWidget(self.yes)
        row.addWidget(self.no)
        row.addStretch(1)
        v.addLayout(row)
        self.setFixedWidth(300)
        self.hide()

    def show_for(self, res):
        self.res = res
        self.lbl.setText(f"發現新版本 v{res['version']} (目前 v{VERSION})\n要更新嗎？更新後會自動重新啟動。")
        self.yes.setEnabled(True)
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()

    def place(self):
        self.adjustSize()
        top = self.pl.bottom_panel.mapTo(self.pl, QPoint(0, 0)).y()      # 放在下方控制面板的上緣，不蓋住按鈕
        self.move(26, max(8, top - self.height() - 8))

    def _yes(self):
        self.yes.setEnabled(False)
        self.lbl.setText("更新中，請稍候…")
        QApplication.processEvents()
        self.pl.install_update(self.res, self.pl, quiet=True)
        if self.pl.isVisible():              # 成功的話程式已重新啟動並關閉；還在代表失敗，把提示框放回來
            self.show_for(self.res)

    def _no(self):
        self.pl.cfg["update_skip"] = self.res["version"]      # 這一版不再自動提示，仍可手動檢查
        save_cfg(self.pl.cfg)
        self.hide()


# ---------------- 下載工具 (yt-dlp / ffmpeg 自動準備) ----------------
IS_WIN = os.name == "nt"
TOOLS_DIR = os.path.join(HERE, "tools")
YTDLP_DIR = os.path.join(TOOLS_DIR, "yt_dlp_update")        # 自動下載的 yt-dlp 放這裡 (優先於系統內建的)
FFMPEG_EXE = os.path.join(TOOLS_DIR, "ffmpeg.exe")
FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
IMG_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


class DownloadStop(Exception):
    pass


def _tools_path():
    if os.path.isdir(YTDLP_DIR) and YTDLP_DIR not in sys.path:
        sys.path.insert(0, YTDLP_DIR)


def have_ytdlp():
    """真的載入一次才算「有」: 檔案在但壞掉(載入失敗)也算沒有，這樣會自動重新下載修復"""
    try:
        get_ytdlp()
        return True
    except Exception:
        return False


def get_ytdlp():
    _tools_path()
    import yt_dlp          # 一定要在函式裡 import，重新下載後才會拿到新載入的版本
    return yt_dlp


def reload_ytdlp():
    """重新下載 yt-dlp 後，不用重開程式: 把舊的模組從記憶體清掉再載入新的"""
    for k in [k for k in sys.modules if k == "yt_dlp" or k.startswith("yt_dlp.")]:
        del sys.modules[k]
    importlib.invalidate_caches()
    _tools_path()
    import yt_dlp
    return yt_dlp


def ytdlp_version():
    try:
        get_ytdlp()
        import yt_dlp.version as v
        return v.__version__
    except Exception:
        return ""


def ffmpeg_path():
    for p in (FFMPEG_EXE, os.path.join(HERE, "ffmpeg.exe")):
        if os.path.exists(p):
            return p
    return shutil.which("ffmpeg") or ""


def aria2c_path():
    p = os.path.join(TOOLS_DIR, "aria2c.exe")
    return p if os.path.exists(p) else (shutil.which("aria2c") or "")


def install_ytdlp(cb=None):
    """從 PyPI 下載最新版 yt-dlp (.whl 其實就是 zip)，核對雜湊值後解壓到 tools/yt_dlp_update。
    先解壓到暫存資料夾，成功了才換掉舊版，所以失敗時舊版不會被弄壞。回傳 (成功?, 版本或錯誤訊息)"""
    cb = cb or (lambda m: None)
    new = YTDLP_DIR + ".new"
    try:
        cb("連線 PyPI 查詢最新版本...")
        with urllib.request.urlopen("https://pypi.org/pypi/yt-dlp/json", timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        ver = data["info"]["version"]
        files = data.get("urls") or data.get("releases", {}).get(ver, [])
        whl = next((f for f in files if f.get("filename", "").endswith(".whl")), None)
        if not whl:
            return False, "在 PyPI 上找不到 yt-dlp 的安裝檔 (.whl)"
        cb(f"下載 yt-dlp {ver} 中...")
        with urllib.request.urlopen(whl["url"], timeout=90) as r:
            blob = r.read()
        want = (whl.get("digests") or {}).get("sha256")
        if want and hashlib.sha256(blob).hexdigest() != want:
            return False, "下載的檔案雜湊值對不上 (檔案可能損毀)，已取消安裝"
        cb("安裝新版中...")
        shutil.rmtree(new, ignore_errors=True)
        os.makedirs(new, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            z.extractall(new)
        shutil.rmtree(YTDLP_DIR, ignore_errors=True)
        os.replace(new, YTDLP_DIR)
        return True, ver
    except Exception as e:
        shutil.rmtree(new, ignore_errors=True)
        return False, str(e)


def install_ffmpeg(cb=None):
    """下載 Windows 版 ffmpeg (BtbN 官方靜態編譯)，只取出 ffmpeg.exe 放到 tools 資料夾"""
    cb = cb or (lambda m: None)
    if not IS_WIN:
        return False, "自動下載 ffmpeg 目前只支援 Windows，請自行安裝 ffmpeg 並加入 PATH"
    tmp = os.path.join(TOOLS_DIR, "ffmpeg_download.tmp")
    part = FFMPEG_EXE + ".part"
    try:
        os.makedirs(TOOLS_DIR, exist_ok=True)
        cb("下載 ffmpeg 中 (檔案較大，請耐心等候)...")
        req = urllib.request.Request(FFMPEG_URL, headers={"User-Agent": "ets2-player"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                cb(f"下載 ffmpeg 中... {got / 1048576:.0f}" + (f" / {total / 1048576:.0f} MB ({got * 100 // total}%)" if total else " MB"))
        cb("解壓縮 ffmpeg.exe ...")
        with zipfile.ZipFile(tmp) as z:
            name = next((n for n in z.namelist() if n.replace("\\", "/").endswith("bin/ffmpeg.exe")), None)
            if not name:
                return False, "壓縮檔裡找不到 ffmpeg.exe，來源檔案格式可能變了"
            with z.open(name) as src, open(part, "wb") as dst:
                shutil.copyfileobj(src, dst)
        os.replace(part, FFMPEG_EXE)
        return True, "ffmpeg 已安裝完成"
    except Exception as e:
        return False, str(e)
    finally:
        for p in (tmp, part):
            try:
                os.remove(p)
            except OSError:
                pass


def sanitize_folder_name(name):
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    name = re.sub(r"_+", "_", name)
    return name.strip("_ ")


# ---------------- 縮短 YouTube 標題 (只用在畫面顯示，檔名與下載記錄不受影響) ----------------
DL_TITLE_W = 44          # 下載視窗清單裡，歌名最多顯示幾格寬 (中文字算 2 格、英文算 1 格)
_NOISE_WORDS = ["official", "mv", "m/v", "music video", "lyric", "lyrics", "audio", "video", "hd", "hq", "4k", "8k",
                "1080p", "720p", "remastered", "visualizer", "官方", "歌詞", "歌词", "動態歌詞", "动态歌词", "完整版",
                "高音質", "高音质", "字幕", "中字", "音樂", "音乐", "純享", "纯享", "無損", "无损", "mp3", "downloads?"]
_NOISE = "|".join(_NOISE_WORDS)
_BRACKETS = [("(", ")"), ("[", "]"), ("【", "】"), ("（", "）"), ("「", "」"), ("『", "』"), ("<", ">"), ("《", "》")]


def _char_w(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def truncate_width(s, max_width, ellipsis="…"):
    """依顯示寬度截斷 (中日韓字寬 2)，太長就加「…」。"""
    if sum(_char_w(c) for c in s) <= max_width:
        return s
    room, out, used = max_width - _char_w(ellipsis), [], 0
    for c in s:
        w = _char_w(c)
        if used + w > room:
            break
        out.append(c)
        used += w
    return "".join(out).rstrip(" -–—|,，、") + ellipsis


def short_title(title, max_width=DL_TITLE_W):
    """YouTube 標題 → 重點: 刪掉 (Official MV)、【歌詞】、4K 這類雜訊，只留 ' | ' 前面的主體，太長再截斷。"""
    if not title:
        return ""
    s = title.strip()
    for lo, hi in _BRACKETS:
        lo_e, hi_e = re.escape(lo), re.escape(hi)
        inner = "[^" + lo_e + hi_e + "]*?"
        s = re.compile(lo_e + inner + "(?:" + _NOISE + ")" + inner + hi_e, re.I).sub(" ", s)
    head = re.split(r"\s+[|｜]\s+", s)[0]
    if head.strip():
        s = head
    pat = re.compile(r"[\s\-–—|:：]*\b(?:" + _NOISE + r")\b[\w\s]*$", re.I)
    prev = None
    while prev != s:
        prev, s = s, pat.sub("", s)
    s = re.sub(r"[\s\-–—|:：]*(?:官方MV|官方版|官方音訊|歌詞版|完整版|高音質|動態歌詞)\s*$", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -–—|:：,，、")
    if not s:
        s = re.sub(r"\s+", " ", title).strip()
    return truncate_width(s, max_width)


FOLDER_MAX_W = 50        # 合集資料夾名稱最多幾格寬 (中文字算 2 格、英文算 1 格，50 格 ≈ 25 個中文字)


def pick_folder_name(base, full_name):
    """合集資料夾名稱 = YouTube 清單標題。名稱太長 (超過 FOLDER_MAX_W 格寬) 才縮短成重點。
    如果舊版已經用完整的長名字建過資料夾，就繼續用它，這樣裡面的下載記錄才接得上，不會整份重新下載。"""
    if os.path.isdir(os.path.join(base, full_name)):
        return full_name
    if sum(_char_w(c) for c in full_name) <= FOLDER_MAX_W:
        return full_name
    return sanitize_folder_name(short_title(full_name, FOLDER_MAX_W)) or full_name


def load_archive(history_file):
    ids = set()
    if os.path.exists(history_file):
        with open(history_file, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    ids.add(line.strip())
    return ids


def save_to_archive(history_file, vid):
    with open(history_file, "a", encoding="utf-8") as f:
        f.write(f"youtube {vid}\n")


def in_archive(archived, vid):
    return f"youtube {vid}" in archived


SCAN_BATCH_SIZE = 100     # 掃描播放清單時，每批掃幾首
MAX_RETRY_PER_GAP = 5     # 疑似分頁中斷時，同一個卡點最多重試幾次
MAX_STALL = 3             # 整批請求失敗時，最多連續重試幾次


def scan_playlist_all(yt, url, is_playlist, status_cb, from_index=1, stop=lambda: False):
    """掃描播放清單，回傳 (資料夾名稱, 歌曲清單)。
    YouTube 大型清單的分頁有時會中途斷掉，這裡用清單總數判斷是否真的到底，不夠就換起點重試。"""
    if not is_playlist:
        status_cb("🔍 解析單首中...", "blue")
        opts = {"quiet": True, "extract_flat": True, "noplaylist": True, "ignoreerrors": True}
        with yt.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if info is None:
            return None, None
        entries = [info] if info.get("id") else []
        status_cb(f"✅ 共掃到 {len(entries)} 首", "green")
        return "單曲下載", entries

    BATCH = SCAN_BATCH_SIZE
    all_entries, folder_name, count_hint = [], None, None
    start, retry_count, stall_count, no_progress = from_index, 0, 0, 0
    while not stop():
        end = start + BATCH - 1
        status_cb(f"🔍 掃描第 {start}~{end} 首中... 已掃 {len(all_entries)} 首"
                  + (f" / 共{count_hint}首" if count_hint else ""), "blue")
        opts = {"quiet": True, "extract_flat": "in_playlist", "noplaylist": False, "ignoreerrors": True,
                "playliststart": start, "playlistend": end,
                "extractor_args": {"youtubetab": {"skip": ["webpage"]}}}
        try:
            with yt.YoutubeDL(opts) as ydl:
                res = ydl.extract_info(url, download=False)
        except Exception:
            res = None
        if res is None:
            stall_count += 1
            if stall_count >= MAX_STALL:
                break
            status_cb(f"⚠️ 第 {start}~{end} 首抓取失敗，重試中...（第{stall_count}次）", "orange")
            continue
        if folder_name is None:
            folder_name = sanitize_folder_name(res.get("title") or "YouTube下載")
        if count_hint is None:
            count_hint = res.get("playlist_count")
        batch = [e for e in (res.get("entries") or []) if e and e.get("id")]
        before = len(all_entries)
        seen = {e["id"] for e in all_entries}
        all_entries.extend(e for e in batch if e["id"] not in seen)
        total = len(all_entries)
        if len(batch) >= BATCH:                       # 這批是滿的 → 繼續下一批
            stall_count = retry_count = no_progress = 0
            start = end + 1
            continue
        # 這批不足: 可能真的到底，也可能是分頁中斷
        suspect = (total < count_hint - 2) if count_hint is not None else True
        if not suspect:
            break
        if retry_count >= MAX_RETRY_PER_GAP:
            status_cb(f"⚠️ 已重試{MAX_RETRY_PER_GAP}次仍無法繼續，目前掃到{total}首"
                      + (f"（清單共{count_hint}首）" if count_hint else "") + "，已掃到的部分仍會繼續下載", "orange")
            break
        if total == before:
            no_progress += 1
            if no_progress >= MAX_STALL:
                break
        else:
            no_progress = 0
        retry_count += 1
        start = total + 1
        status_cb(f"🔁 偵測到清單可能中斷（已掃{total}" + (f"/{count_hint}" if count_hint else "")
                  + f"首），改從第{start}首重新嘗試...（第{retry_count}次重試）", "orange")

    seen, unique = set(), []
    for e in all_entries:
        if e["id"] not in seen:
            seen.add(e["id"])
            unique.append(e)
    status_cb(f"✅ 共掃到 {len(unique)} 首，開始下載...", "green")
    return folder_name or "YouTube下載", unique


class AltPicker(QDialog):
    """下載失敗時，從搜尋到的替代版本裡選一首"""
    def __init__(self, parent, title, cands):
        super().__init__(parent)
        self.setWindowTitle(f"選擇替代版本：{title}")
        self.resize(640, 400)
        self.cands, self.url = cands, None
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"原曲下載失敗：{title}"))
        hint = QLabel("以下是搜尋到的替代版本，請選一首或按「跳過」：")
        hint.setObjectName("sub")
        v.addWidget(hint)
        self.lst = QListWidget()
        for i, c in enumerate(cands):
            d = int(c["dur"] or 0)
            self.lst.addItem(f"{i + 1}. {c['title']}  [{fmt(d)}]")
        v.addWidget(self.lst, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, sk = QPushButton("✅ 下載這首"), QPushButton("⏭ 跳過")
        ok.clicked.connect(self._pick)
        sk.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(sk)
        v.addLayout(row)

    def _pick(self):
        r = self.lst.currentRow()
        if r < 0:
            QMessageBox.warning(self, "提示", "請先點選一首歌！")
            return
        self.url = self.cands[r]["url"]
        self.accept()


class DownloadDialog(QDialog):
    """下載音樂 (YouTube 等網站，使用 yt-dlp)。下載完的歌自動加進播放器清單。"""
    ui = Signal(object)          # 背景執行緒用: 丟一個函式回主執行緒執行

    def __init__(self, pl, kind="music"):
        super().__init__(pl)
        self.pl = pl
        self.setWindowTitle("下載音樂")
        self.resize(800, 760)
        self.ui.connect(lambda fn: fn())
        self.running = self.tools_busy = False
        self._stop = False
        self._job_kind = "music"
        self.paths = {}
        self.stats = {"ok": 0, "skip": 0, "fail": 0, "total": 0}
        c = pl.cfg
        v = QVBoxLayout(self)
        self.title_lbl = QLabel("⬇ 下載音樂")
        self.title_lbl.setObjectName("dtitle")
        v.addWidget(self.title_lbl)
        r = QHBoxLayout()
        r.addWidget(QLabel("類型:"))
        self.kind_cb = QComboBox()
        self.kind_cb.addItems(["🎵 音樂 (mp3)", "🎬 影片 (mp4)"])
        r.addWidget(self.kind_cb)
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(QLabel("連結（單首或合輯/播放清單皆可）:"))
        r = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("貼上 YouTube 等網站的連結")
        r.addWidget(self.url, 1)
        pb = QPushButton("貼上")
        pb.clicked.connect(lambda: self.url.setText(QApplication.clipboard().text().strip()))
        r.addWidget(pb)
        v.addLayout(r)

        r = QHBoxLayout()
        self.br_lbl = QLabel("音質(kbps):")
        r.addWidget(self.br_lbl)
        self.br = QComboBox(); self.br.addItems(["320", "256", "192", "128"]); self.br.setCurrentText(str(c["dl_br"]))
        r.addWidget(self.br)
        self.vq_lbl = QLabel("畫質:")
        r.addWidget(self.vq_lbl)
        self.vq = QComboBox(); self.vq.addItems(["最高", "1080p", "720p", "480p"]); self.vq.setCurrentText(str(c["dl_vq"]))
        self.vq.setToolTip("影片畫質上限 (實際會挑不超過這個的最高畫質)")
        r.addWidget(self.vq)
        r.addSpacing(10)
        r.addWidget(QLabel("多段下載:"))
        self.seg = QComboBox(); self.seg.addItems(["1", "4", "8", "16"]); self.seg.setCurrentText(str(c["dl_seg"]))
        self.seg.setToolTip("同時抓幾個片段 (對分片式串流有效)，1 = 不使用多段")
        r.addWidget(self.seg)
        r.addSpacing(10)
        self.pl_cb = QCheckBox("合輯 / 播放清單模式")
        self.pl_cb.setChecked(c["dl_playlist"])
        r.addWidget(self.pl_cb)
        r.addSpacing(10)
        r.addWidget(QLabel("從第幾首開始:"))
        self.start = NumBox(1, 1, 99999)
        self.start.setToolTip("前段已下載時填入，例如填 109 從第109首繼續")
        r.addWidget(self.start)
        r.addStretch(1)
        v.addLayout(r)

        r = QHBoxLayout()
        self.aria_cb = QCheckBox("aria2c 多線程 (單檔 16 條連線)")
        self.aria_lbl = QLabel("")
        self.aria_lbl.setObjectName("sub")
        r.addWidget(self.aria_cb)
        r.addWidget(self.aria_lbl, 1)
        v.addLayout(r)

        r = QHBoxLayout()
        r.addWidget(QLabel("存到:"))
        first = next((f for f, on in c["folders"].items() if on), "")
        self.dst = QLineEdit(c["dl_dir"] or first or os.path.join(HERE, "下載"))
        self._dsts = {"music": self.dst.text(),
                      "video": c["dl_vdir"] or (c["video_folders"][0] if c["video_folders"] else os.path.join(HERE, "下載影片"))}
        r.addWidget(self.dst, 1)
        db = QPushButton("選擇資料夾…")
        db.clicked.connect(self._pick_dst)
        r.addWidget(db)
        v.addLayout(r)

        r = QHBoxLayout()
        self.tools_lbl = QLabel("")
        r.addWidget(self.tools_lbl, 1)
        self.fix_y = QPushButton("🔧 重新下載 yt-dlp")
        self.fix_y.setToolTip("yt-dlp 壞掉或過期時按這個，只會重抓 yt-dlp，不用動其他東西")
        self.fix_y.clicked.connect(self.repair_ytdlp)
        self.fix_f = QPushButton("⬇ 重新安裝 ffmpeg")
        self.fix_f.clicked.connect(self.repair_ffmpeg)
        r.addWidget(self.fix_y)
        r.addWidget(self.fix_f)
        v.addLayout(r)
        self.tool_bar = QProgressBar()
        self.tool_bar.setRange(0, 0)
        self.tool_bar.setTextVisible(False)
        self.tool_bar.hide()
        v.addWidget(self.tool_bar)

        self.list_lbl = QLabel("歌曲清單（雙擊可在資料夾中定位檔案）:")
        v.addWidget(self.list_lbl)
        self.listw = QListWidget()
        self.listw.itemDoubleClicked.connect(self._open_loc)
        v.addWidget(self.listw, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        self.status = QLabel("準備就緒")
        v.addWidget(self.status)
        self.summary = QLabel("")
        self.summary.setObjectName("sub")
        v.addWidget(self.summary)
        tip = QLabel("每個合輯資料夾都有獨立的 download_history.txt，重複的歌會自動跳過。請只下載你有權下載的內容，並遵守網站規定。")
        tip.setObjectName("sub")
        tip.setWordWrap(True)
        v.addWidget(tip)

        r = QHBoxLayout()
        self.go = QPushButton("🚀 開始下載（自動跳過已有）")
        self.go.clicked.connect(self.start_download)
        self.stop_btn = QPushButton("⏹ 停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._do_stop)
        self.hist_btn = QPushButton("🔧 修復下載記錄")
        self.hist_btn.setToolTip("資料夾裡已經有檔案、但沒有記錄時，用原本的清單網址把記錄補齊")
        self.hist_btn.clicked.connect(self.fix_history)
        close = QPushButton("關閉")
        close.clicked.connect(self.hide)
        for b in (self.go, self.stop_btn, self.hist_btn):
            r.addWidget(b)
        r.addStretch(1)
        r.addWidget(close)
        v.addLayout(r)
        self._summary()
        self._vid_prev = False
        self.kind_cb.setCurrentIndex(1 if kind == "video" else 0)
        self._kind_changed()
        self.kind_cb.currentIndexChanged.connect(self._kind_changed)
        self.refresh_tools()

    # ---- 音樂 / 影片 ----
    def set_kind(self, kind):
        if self.running:
            return
        self.kind_cb.setCurrentIndex(1 if kind == "video" else 0)
        self._kind_changed()

    def _kind_changed(self, *_):
        vid = self.kind_cb.currentIndex() == 1
        if vid != self._vid_prev:                      # 音樂和影片各記各的存放位置
            self._dsts["video" if self._vid_prev else "music"] = self.dst.text()
            self.dst.setText(self._dsts["video" if vid else "music"])
            self._vid_prev = vid
        for w in (self.br_lbl, self.br):
            w.setVisible(not vid)
        for w in (self.vq_lbl, self.vq):
            w.setVisible(vid)
        self.title_lbl.setText("⬇ 下載影片" if vid else "⬇ 下載音樂")
        self.setWindowTitle("下載影片" if vid else "下載音樂")
        self.list_lbl.setText(("影片" if vid else "歌曲") + "清單（雙擊可在資料夾中定位檔案）:")

    # ---- 小工具 ----
    def _pick_dst(self):
        d = QFileDialog.getExistingDirectory(self, "選擇下載位置", self.dst.text())
        if d:
            self.dst.setText(os.path.normpath(d))

    def _row(self, i, text):
        it = self.listw.item(i)
        if it:
            it.setText(text)
            self.listw.scrollToItem(it)

    def _summary(self):
        s = self.stats
        self.summary.setText(f"✅ 新下載: {s['ok']}  |  ⏭️ 已有跳過: {s['skip']}  |  ⚠️ 無法下載: {s['fail']}  |  共: {s['total']}")

    def _ask(self, fn):
        """背景執行緒要問使用者時: 在主執行緒執行 fn，等結果回來"""
        box, ev = {}, threading.Event()

        def run():
            try:
                box["r"] = fn()
            finally:
                ev.set()
        self.ui.emit(run)
        ev.wait()
        return box.get("r")

    def _open_loc(self, item):
        p = self.paths.get(self.listw.row(item))
        if p and os.path.exists(p):
            try:
                if IS_WIN:
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
                else:
                    subprocess.Popen(["xdg-open", os.path.dirname(p)])
            except Exception:
                pass
        else:
            QMessageBox.information(self, "提示", "找不到這首歌的實際檔案。可能還沒下載完成、下載失敗被跳過，或檔案之後被移動/刪除了。")

    def _do_stop(self):
        self._stop = True
        self.status.setText("⏹ 停止中...")

    # ---- 元件 (yt-dlp / ffmpeg) ----
    def refresh_tools(self):
        has_y = have_ytdlp()
        v = ytdlp_version() if has_y else ""
        ff = ffmpeg_path()
        self.tools_lbl.setText(f"yt-dlp: {('✅ ' + v) if has_y else '❌ 未安裝或壞掉'}　　ffmpeg: {'✅ 已就緒' if ff else '❌ 未安裝'}")
        a = aria2c_path()
        self.aria_cb.setEnabled(bool(a))
        self.aria_cb.setChecked(bool(a) and self.pl.cfg["dl_aria2"])
        self.aria_lbl.setText("✅ 已偵測到 aria2c" if a else "未偵測到 aria2c (把 aria2c.exe 放進 tools 資料夾即可啟用)")
        busy = self.running or self.tools_busy
        self.go.setEnabled(has_y and bool(ff) and not busy)
        self.fix_y.setEnabled(not busy)
        self.fix_f.setEnabled(not busy)
        self.hist_btn.setEnabled(has_y and not busy)

    def ensure_tools(self):
        """打開視窗時檢查: 缺什麼就自動下載什麼"""
        if self.tools_busy or self.running:
            return
        need_y, need_f = not have_ytdlp(), not ffmpeg_path()
        if need_y or need_f:
            self._run_tools(need_y, need_f)

    def repair_ytdlp(self):
        if self.running:
            QMessageBox.information(self, "提示", "下載進行中，請先按「停止」再重新下載 yt-dlp。")
            return
        self._run_tools(True, False)

    def repair_ffmpeg(self):
        if self.running:
            QMessageBox.information(self, "提示", "下載進行中，請先按「停止」再重新安裝 ffmpeg。")
            return
        self._run_tools(False, True)

    def _run_tools(self, do_y, do_f):
        self.tools_busy = True
        self.tool_bar.show()
        self.refresh_tools()

        def cb(m):
            self.ui.emit(lambda: self.status.setText("🔄 " + m))

        def work():
            msgs = []
            if do_y:
                ok, info = install_ytdlp(cb)
                if ok:
                    try:
                        reload_ytdlp()
                    except Exception as e:
                        msgs.append(f"yt-dlp 安裝了，但載入失敗: {e}")
                else:
                    msgs.append(f"yt-dlp: {info}")
            if do_f:
                ok, info = install_ffmpeg(cb)
                if not ok:
                    msgs.append(f"ffmpeg: {info}")
            self.ui.emit(lambda: self._tools_done(msgs))
        threading.Thread(target=work, daemon=True).start()

    def _tools_done(self, msgs):
        self.tools_busy = False
        self.tool_bar.hide()
        self.status.setText("準備就緒" if not msgs else "⚠️ 元件安裝失敗")
        self.refresh_tools()
        if msgs:
            tip = "\n\n請檢查網路連線，再按上方的「重新下載」按鈕重試。"
            if any("CERTIFICATE" in m or "SSL" in m for m in msgs):
                tip = ("\n\n這是電腦上的憑證不完整造成的。可以試試:\n"
                       "1. 先到 Windows Update 更新、重新開機，再按「重新下載」\n"
                       "2. 暫時關閉防毒軟體的「HTTPS / 網頁防護掃描」，再按「重新下載」\n"
                       "3. 自己下載 ffmpeg，把 ffmpeg.exe 放進這個資料夾:\n" + TOOLS_DIR)
            QMessageBox.warning(self, "元件安裝失敗", "\n".join(msgs) + tip)

    # ---- 下載 ----
    def start_download(self):
        url = self.url.text().strip()
        base = self.dst.text().strip()
        if not url:
            QMessageBox.warning(self, "提示", "請貼上網址！")
            return
        if not base:
            QMessageBox.warning(self, "提示", "請選擇下載位置！")
            return
        try:
            os.makedirs(base, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "提示", f"無法建立資料夾:\n{e}")
            return
        o = {"br": self.br.currentText(), "seg": int(self.seg.currentText()), "playlist": self.pl_cb.isChecked(),
             "start": self.start.value(), "aria": self.aria_cb.isChecked(),
             "kind": "video" if self.kind_cb.currentIndex() == 1 else "music", "vq": self.vq.currentText()}
        c = self.pl.cfg
        c.update(dl_seg=o["seg"], dl_playlist=o["playlist"], dl_aria2=o["aria"])
        if o["kind"] == "video":
            c.update(dl_vdir=base, dl_vq=o["vq"])
        else:
            c.update(dl_dir=base, dl_br=o["br"])
        save_cfg(c)
        self._job_kind = o["kind"]
        self.kind_cb.setEnabled(False)
        self.running, self._stop = True, False
        self.go.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.hist_btn.setEnabled(False)
        self.fix_y.setEnabled(False)
        self.fix_f.setEnabled(False)
        self.listw.clear()
        self.paths.clear()
        self.stats.update(ok=0, skip=0, fail=0, total=0)
        self._summary()
        threading.Thread(target=self._run_job, args=(url, base, o), daemon=True).start()

    def _job_done(self, save_path):
        self.running = False
        self.stop_btn.setEnabled(False)
        self.kind_cb.setEnabled(True)
        self.status.setText("準備就緒")
        self.bar.setValue(0)
        self.refresh_tools()
        if save_path and os.path.isdir(save_path):
            self.pl.after_download(save_path, self._job_kind)

    def _run_job(self, url, base, o):
        st = self.stats
        save_path = None
        try:
            yt = get_ytdlp()
            LOG.info("下載工作開始：%s｜網站=%s｜整份清單=%s｜起點=%s｜音質=%s｜同時片段=%s｜aria2=%s｜yt-dlp %s",
                     o["kind"], urllib.parse.urlsplit(url).netloc or "?", o["playlist"], o["start"], o["br"], o["seg"],
                     o["aria"], ytdlp_version() or "?")

            def status_cb(text, color=None):
                if color == "orange":                     # 掃描清單時的警告 (分頁中斷、重試) 也記下來，查原因很有用
                    LOG.warning("掃描：%s", text)
                self.ui.emit(lambda: self.status.setText(text))
            folder_name, entries = scan_playlist_all(yt, url, o["playlist"], status_cb, o["start"], lambda: self._stop)
            if self._stop:
                LOG.info("使用者在掃描階段按了停止")
                return
            if folder_name is None:
                LOG.error("無法解析連結")
                self._ask(lambda: QMessageBox.critical(self, "失敗", "無法解析連結，請確認網址是否正確。"))
                return
            if not entries:
                LOG.error("掃描結果為空 (資料夾「%s」)", folder_name)
                self._ask(lambda: QMessageBox.critical(self, "失敗", "掃描結果為空，請確認連結或網路狀態。"))
                return
            LOG.info("掃描完成：資料夾「%s」，共 %d 首", folder_name, len(entries))
            full_folder = folder_name
            folder_name = pick_folder_name(base, full_folder)         # 資料夾名稱 = YouTube 清單標題，太長才縮短
            if folder_name != full_folder:
                LOG.info("資料夾名稱太長，已縮短：「%s」→「%s」", full_folder, folder_name)
            save_path = os.path.join(base, folder_name)
            os.makedirs(save_path, exist_ok=True)
            history_file = os.path.join(save_path, "download_history_video.txt" if o["kind"] == "video" else "download_history.txt")
            archived = load_archive(history_file)
            st["total"] = len(entries)
            for i, e in enumerate(entries):
                title = short_title(e.get("title") or f"(未知 {i + 1})")      # 清單只顯示重點，檔名仍是完整標題
                if in_archive(archived, e.get("id", "")):
                    st["skip"] += 1
                    txt = f"⏭️ [{i + 1}] {title}  (已有)"
                else:
                    txt = f"⏳ [{i + 1}] {title}"
                self.ui.emit(lambda t=txt: self.listw.addItem(t))
            self.ui.emit(self._summary)

            opts = {
                "outtmpl": os.path.join(save_path, "%(title).80s.%(ext)s"),   # 標題截 80 字，避免超過 Windows 260 字元路徑限制
                "windowsfilenames": True,
                "ffmpeg_location": ffmpeg_path(),
                "noplaylist": True, "continuedl": True, "quiet": True, "no_warnings": True,
                "concurrent_fragment_downloads": o["seg"],
                "format": "bestaudio/best",
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": o["br"]}],
            }
            if o["kind"] == "video":                # 影片: 下載最好的影像 + 聲音，用 ffmpeg 合併成 mp4 (不轉成 mp3)
                h = {"1080p": 1080, "720p": 720, "480p": 480}.get(o["vq"])
                opts["format"] = f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b" if h else "bv*+ba/b"
                opts["format_sort"] = ["res", "vcodec:h264", "ext:mp4:m4a"]       # 同畫質時優先挑 H.264 (幾乎所有電腦都有硬體解碼，拖進度條才快；VP9 / AV1 要靠 CPU 硬解)，再優先 mp4 / m4a
                opts["merge_output_format"] = "mp4"
                opts.pop("postprocessors", None)
            aria = aria2c_path() if o["aria"] else ""
            if aria:
                os.environ["PATH"] = os.path.dirname(aria) + os.pathsep + os.environ.get("PATH", "")
                opts["external_downloader"] = "aria2c"
                opts["external_downloader_args"] = {"aria2c": ["-x16", "-s16", "-k1M"]}
            Cancel = getattr(getattr(yt, "utils", None), "DownloadCancelled", DownloadStop)
            failed, done = [], {"n": 0}

            def hooks(i, title):
                last = {"p": -1}

                def ph(d):
                    if self._stop:
                        raise Cancel()
                    if d["status"] == "downloading":
                        tot = d.get("total_bytes") or d.get("total_bytes_estimate")
                        if tot:
                            p = d.get("downloaded_bytes", 0) * 100 / tot
                            if int(p * 10) != last["p"]:
                                last["p"] = int(p * 10)
                                self.ui.emit(lambda: self._row(i, f"🚀 [{i + 1}] {title}  ({p:.1f}%)"))
                    elif d["status"] == "finished":
                        if d.get("filename"):
                            self.paths[i] = d["filename"]
                        self.ui.emit(lambda: self._row(i, f"⚙️ [{i + 1}] {title}  (轉碼中...)"))

                def pp(d):
                    if d.get("status") == "finished":          # 轉成 mp3 後，這裡拿到的才是最終檔案路徑
                        info = d.get("info_dict") or {}
                        fp = info.get("filepath") or info.get("_filename")
                        if fp:
                            self.paths[i] = fp
                return ph, pp

            def download_one(i, e):
                vid, full_title = e.get("id", ""), e.get("title") or f"未知 {i + 1}"
                title = short_title(full_title)               # 畫面顯示用的重點標題；比對檔案、搜尋替代版本、寫記錄都用完整的 full_title
                self.ui.emit(lambda: self._row(i, f"🚀 [{i + 1}] {title}  (準備中...)"))
                ph, pp = hooks(i, title)
                o2 = dict(opts, progress_hooks=[ph], postprocessor_hooks=[pp])
                ok, err, err_full = False, "", ""
                try:
                    with yt.YoutubeDL(o2) as y:
                        ok = (y.download([f"https://www.youtube.com/watch?v={vid}"]) == 0)
                except Cancel:
                    LOG.info("使用者停止下載 [%d] %s", i + 1, full_title)
                    return "stop"
                except Exception as ex:
                    err = (str(ex).strip().splitlines() or [ex.__class__.__name__])[-1][:90]
                    err_full = f"{ex.__class__.__name__}: {str(ex).strip()[:600]}"
                if self._stop:
                    return "stop"
                if not ok:                                   # 轉檔階段才出錯，但檔案其實已經產生的情況
                    exts = {".mp3", ".mp4", ".m4a", ".flac", ".wav", ".ogg", ".aac", ".opus", ".wma", ".mkv", ".webm"}
                    key = full_title.lower()[:15]
                    try:
                        ok = any(key in f.lower() for f in os.listdir(save_path) if os.path.splitext(f)[1].lower() in exts)
                    except OSError:
                        ok = False
                done["n"] += 1
                pct = int(done["n"] * 100 / max(1, st["total"]))
                self.ui.emit(lambda: self.bar.setValue(pct))
                if ok:
                    save_to_archive(history_file, vid)
                    archived.add(f"youtube {vid}")
                    st["ok"] += 1
                    LOG.info("成功 [%d/%d] %s (%s)", i + 1, st["total"], full_title, vid)
                    self.ui.emit(lambda: self._row(i, f"✅ [{i + 1}] {title}"))
                else:
                    st["fail"] += 1
                    LOG.warning("失敗 [%d/%d] %s (%s)｜%s", i + 1, st["total"], full_title, vid, err_full or "沒有錯誤訊息")
                    failed.append({"index": i, "title": full_title})
                    self.ui.emit(lambda: self._row(i, f"⚠️ [{i + 1}] {title}  (無法下載" + (f": {err}" if err else "") + ")"))
                self.ui.emit(self._summary)
                return ok

            for i, e in enumerate(entries):
                if in_archive(archived, e.get("id", "")):
                    continue
                if self._stop or download_one(i, e) == "stop":
                    break
            if self._stop:
                LOG.info("下載已停止：成功 %d / 跳過 %d / 失敗 %d / 共 %d", st["ok"], st["skip"], st["fail"], st["total"])
                self.ui.emit(lambda: self.status.setText("⏹ 已停止"))
                return
            LOG.info("下載迴圈結束：成功 %d / 跳過 %d / 失敗 %d / 共 %d", st["ok"], st["skip"], st["fail"], st["total"])

            if failed:
                go = self._ask(lambda: QMessageBox.question(
                    self, "下載完成 — 有歌曲失敗",
                    f"✅ 本次新下載：{st['ok']} 首\n⏭️ 已有自動跳過：{st['skip']} 首\n⚠️ 無法下載：{st['fail']} 首\n\n"
                    f"有 {len(failed)} 首下載失敗，要自動搜尋替代版本嗎？",
                    QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes)
                if go:
                    self._alt_search(yt, failed, opts, hooks)
            s = st
            self.ui.emit(lambda: QMessageBox.information(
                self, "全部完成",
                f"🎉 全部處理完畢！\n\n✅ 成功下載：{s['ok']} 首\n⏭️ 已有自動跳過：{s['skip']} 首\n⚠️ 無法下載：{s['fail']} 首\n"
                f"────────────────\n📋 合計掃描：{s['total']} 首\n\n新下載的{'影片' if o['kind'] == 'video' else '歌'}已加進播放清單。"))
        except Exception as err:
            LOG.exception("下載工作整個失敗")
            msg = str(err)
            self.ui.emit(lambda: QMessageBox.critical(self, "失敗", f"下載失敗！\n如果是 yt-dlp 的問題，請按「重新下載 yt-dlp」再試。\n\n錯誤：{msg}"))
        finally:
            LOG.info("下載工作結束")
            self.ui.emit(lambda: self._job_done(save_path))

    def _alt_search(self, yt, failed, opts, hooks):
        st = self.stats
        self.ui.emit(lambda: self.status.setText("🔍 搜尋替代版本中..."))

        def alt_one(song):
            i, full_title = song["index"], song["title"]
            title = short_title(full_title)                    # 畫面顯示用；搜尋替代版本要用完整標題
            self.ui.emit(lambda: self._row(i, f"🔍 [{i + 1}] {title}  (搜尋替代中...)"))
            LOG.info("搜尋替代版本 [%d] %s", i + 1, full_title)
            try:
                q = re.sub(r"[(（][^)）]*[)）]", "", full_title).strip() or full_title
                cands = []

                def fetch(query):
                    with yt.YoutubeDL({"quiet": True, "noplaylist": True, "ignoreerrors": True,
                                       "extract_flat": False, "skip_download": True}) as ydl:
                        res = ydl.extract_info(query, download=False)
                    if not res:
                        return
                    for en in (res.get("entries") or ([res] if res.get("id") else [])):
                        if not en:
                            continue
                        vid, ttl = en.get("id", ""), en.get("title", "")
                        if vid and ttl:
                            cands.append({"id": vid, "title": f"[{en.get('extractor_key', 'YouTube')}] {ttl}",
                                          "dur": en.get("duration") or 0,
                                          "url": en.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}"})
                for query in (f"ytsearch5:{q}", f"ytsearch3:{q} 歌詞", f"bilisearch5:{q}"):
                    try:
                        fetch(query)
                    except Exception:
                        pass
                seen, uniq = set(), []
                for c in cands:
                    if c["id"] not in seen:
                        seen.add(c["id"])
                        uniq.append(c)
                cands = uniq[:10]
                if not cands:
                    self.ui.emit(lambda: self._row(i, f"⚠️ [{i + 1}] {title}  (找不到替代)"))
                    return

                def pick():
                    d = AltPicker(self, full_title, cands)
                    return d.url if d.exec() else None
                url = self._ask(pick)
                if not url:
                    self.ui.emit(lambda: self._row(i, f"⏭️ [{i + 1}] {title}  (跳過)"))
                    return
                self.ui.emit(lambda: self._row(i, f"🚀 [{i + 1}] {title}  (下載替代版本...)"))
                ph, pp = hooks(i, title)
                with yt.YoutubeDL(dict(opts, progress_hooks=[ph], postprocessor_hooks=[pp])) as y:
                    ok = (y.download([url]) == 0)
                if ok:
                    st["ok"] += 1
                    st["fail"] -= 1
                    LOG.info("替代版本下載成功 [%d] %s", i + 1, full_title)
                    self.ui.emit(lambda: self._row(i, f"✅ [{i + 1}] {title}  (替代版本)"))
                    self.ui.emit(self._summary)
                else:
                    self.ui.emit(lambda: self._row(i, f"⚠️ [{i + 1}] {title}  (替代也失敗)"))
            except Exception:
                LOG.exception("替代版本失敗 [%d] %s", i + 1, full_title)
                self.ui.emit(lambda: self._row(i, f"⚠️ [{i + 1}] {title}  (替代也失敗)"))

        for song in sorted(failed, key=lambda x: x["index"]):
            if self._stop:
                return
            alt_one(song)

    # ---- 修復下載記錄 ----
    def fix_history(self):
        url = self.url.text().strip()
        if not url:
            QMessageBox.warning(self, "提示", "請先在上方貼上原本的清單網址！")
            return
        target = QFileDialog.getExistingDirectory(self, "選擇要修復記錄的下載資料夾（清單資料夾）", self.dst.text())
        if not target:
            return
        self.running = True
        self.refresh_tools()

        def work():
            try:
                yt = get_ytdlp()
                exts = {".mp3", ".mp4", ".m4a", ".flac", ".wav", ".ogg", ".aac", ".opus", ".wma", ".mkv", ".webm"}
                existing = {os.path.splitext(f)[0].lower().strip() for f in os.listdir(target) if os.path.splitext(f)[1].lower() in exts}

                def status_cb(text, color=None):
                    self.ui.emit(lambda: self.status.setText("🔧 " + text))
                _, entries = scan_playlist_all(yt, url, True, status_cb)
                if not entries:
                    self.ui.emit(lambda: QMessageBox.critical(self, "失敗", "無法解析連結！"))
                    return
                hf = os.path.join(target, "download_history.txt")
                archived, matched = load_archive(hf), 0
                for e in entries:
                    vid, title = e.get("id", ""), (e.get("title") or "").lower().strip()
                    if not vid or in_archive(archived, vid):
                        continue
                    key = title[:10] if len(title) >= 6 else title
                    if key and any(key in f for f in existing):
                        save_to_archive(hf, vid)
                        archived.add(f"youtube {vid}")
                        matched += 1
                self.ui.emit(lambda: QMessageBox.information(self, "修復完成", f"🔧 修復完成！\n\n✅ 補寫記錄：{matched} 首\n\n下次下載同一個清單，這些歌就會自動跳過了！"))
            except Exception as err:
                msg = str(err)
                self.ui.emit(lambda: QMessageBox.critical(self, "失敗", f"修復失敗！\n\n錯誤：{msg}"))
            finally:
                def fin():
                    self.running = False
                    self.status.setText("準備就緒")
                    self.refresh_tools()
                self.ui.emit(fin)
        threading.Thread(target=work, daemon=True).start()


# ---------------- 桌布幻燈片 ----------------
def scan_images(folder):
    out = []
    for root, _, files in os.walk(folder):
        for n in files:
            if n.lower().endswith(IMG_EXTS):
                out.append(os.path.join(root, n))
    return sorted(out, key=lambda p: p.lower())


def make_thumb(path, w=96, h=54):
    """縮圖 (用 QImageReader 直接讀縮小版，大圖也不會卡)"""
    r = QImageReader(path)
    sz = r.size()
    if sz.isValid() and sz.width() > 0:
        r.setScaledSize(sz.scaled(w, h, Qt.KeepAspectRatio))
    img = r.read()
    return QIcon(QPixmap.fromImage(img)) if not img.isNull() else QIcon()


class SlideshowDialog(QDialog):
    def __init__(self, pl):
        super().__init__(pl)
        self.pl = pl
        c = pl.cfg
        self.setWindowTitle("桌布幻燈片")
        self.resize(620, 560)
        v = QVBoxLayout(self)
        self.on = QCheckBox("啟用桌布幻燈片")
        self.on.setChecked(c["wp_slide"])
        v.addWidget(self.on)

        r = QHBoxLayout()
        r.addWidget(QLabel("圖片來源:"))
        self.src = QComboBox()
        self.src.addItems(["圖片資料夾 (自動抓裡面所有圖片)", "自己一張一張挑"])
        self.src.setCurrentIndex(1 if c["wp_source"] == "picked" else 0)
        r.addWidget(self.src, 1)
        v.addLayout(r)

        # --- 資料夾模式 ---
        self.folder_box = QWidget()
        fv = QVBoxLayout(self.folder_box)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.addWidget(QLabel("圖片資料夾 (會連子資料夾一起找，依檔名排序):"))
        r = QHBoxLayout()
        self.dir = QLineEdit(c["wp_dir"])
        self.dir.setReadOnly(True)
        r.addWidget(self.dir, 1)
        b = QPushButton("選擇資料夾…")
        b.clicked.connect(self._pick)
        r.addWidget(b)
        fv.addLayout(r)
        v.addWidget(self.folder_box)

        # --- 一張一張挑模式 ---
        self.pick_box = QWidget()
        pv = QVBoxLayout(self.pick_box)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.addWidget(QLabel("挑好的圖片 (「按順序」時照這裡由上到下的順序換):"))
        self.files = QListWidget()
        self.files.setIconSize(QSize(96, 54))
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        pv.addWidget(self.files, 1)
        r = QHBoxLayout()
        for txt, fn in (("＋加入圖片…", self._add_dialog), ("移除選取", self._remove), ("↑ 上移", lambda: self._move(-1)),
                        ("↓ 下移", lambda: self._move(1)), ("清空", self._clear)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            r.addWidget(b)
        r.addStretch(1)
        pv.addLayout(r)
        v.addWidget(self.pick_box, 1)
        for p in c["wp_files"]:
            self._add_item(p)

        self.count = QLabel("")
        self.count.setObjectName("sub")
        v.addWidget(self.count)
        r = QHBoxLayout()
        r.addWidget(QLabel("換圖時機:"))
        self.mode = QComboBox()
        self.mode.addItems(WP_MODES)
        self.mode.setCurrentText(c["wp_mode"])
        r.addWidget(self.mode, 1)
        v.addLayout(r)
        r = QHBoxLayout()
        r.addWidget(QLabel("順序:"))
        self.order = QComboBox()
        self.order.addItems(["按順序", "隨機"])
        self.order.setCurrentIndex(1 if c["wp_shuffle"] else 0)
        r.addWidget(self.order, 1)
        v.addLayout(r)
        self.fade = QCheckBox("換圖時淡入淡出")
        self.fade.setChecked(c["wp_fade"])
        v.addWidget(self.fade)
        r = QHBoxLayout()
        nb = QPushButton("立即換下一張")
        nb.clicked.connect(self._next)
        r.addWidget(nb)
        r.addStretch(1)
        cl = QPushButton("關閉")
        cl.clicked.connect(self.accept)
        r.addWidget(cl)
        v.addLayout(r)
        self._show_source()
        for w in (self.on, self.fade):
            w.toggled.connect(lambda *_: self._apply())
        for w in (self.mode, self.order):
            w.currentIndexChanged.connect(lambda *_: self._apply())
        self.src.currentIndexChanged.connect(lambda *_: (self._show_source(), self._apply()))
        self._count()

    def _show_source(self):
        picked = self.src.currentIndex() == 1
        self.pick_box.setVisible(picked)
        self.folder_box.setVisible(not picked)

    # ---- 一張一張挑 ----
    def _paths(self):
        return [self.files.item(i).data(Qt.UserRole) for i in range(self.files.count())]

    def _add_item(self, path):
        it = QListWidgetItem(os.path.basename(path))
        it.setData(Qt.UserRole, path)
        it.setToolTip(path)
        if os.path.isfile(path):
            it.setIcon(make_thumb(path))
        else:
            it.setText(os.path.basename(path) + "  (找不到檔案)")
        self.files.addItem(it)

    def add_files(self, paths):
        have = set(self._paths())
        added = False
        for p in paths:
            p = os.path.normpath(p)
            if p not in have and p.lower().endswith(IMG_EXTS):
                self._add_item(p)
                have.add(p)
                added = True
        if added:
            if not self.on.isChecked():
                self.on.setChecked(True)            # 挑了圖就自動啟用幻燈片，不用再另外勾
            self._apply()

    def _add_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "挑桌布圖片 (可按住 Ctrl / Shift 一次選多張)", "",
                                             "圖片 (*.jpg *.jpeg *.png *.bmp *.webp)")
        if fs:
            self.add_files(fs)

    def _remove(self):
        for it in self.files.selectedItems():
            self.files.takeItem(self.files.row(it))
        self._apply()

    def _clear(self):
        self.files.clear()
        self._apply()

    def _move(self, d):
        rows = sorted((self.files.row(i) for i in self.files.selectedItems()), reverse=(d > 0))
        if not rows:
            return
        for r in rows:
            nr = r + d
            if 0 <= nr < self.files.count() and nr not in rows:
                self.files.insertItem(nr, self.files.takeItem(r))
        for r in rows:
            n = r + d
            if 0 <= n < self.files.count():
                self.files.item(n).setSelected(True)
        self._apply()

    # ---- 共用 ----
    def _count(self):
        n = len(self.pl._wp_list)
        if self.src.currentIndex() == 1:
            miss = self.files.count() - n
            self.count.setText(f"已挑 {n} 張" + (f"（另有 {miss} 張找不到檔案，會自動略過）" if miss > 0 else "")
                               if self.files.count() else "還沒挑圖片，按「＋加入圖片…」")
        else:
            self.count.setText(f"找到 {n} 張圖片" if self.dir.text() else "還沒選擇資料夾")

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "選擇放桌布圖片的資料夾", self.dir.text())
        if d:
            self.dir.setText(os.path.normpath(d))
            self._apply()

    def _apply(self):
        c = self.pl.cfg
        c["wp_source"] = "picked" if self.src.currentIndex() == 1 else "folder"
        c["wp_files"] = self._paths()
        c["wp_dir"] = self.dir.text()
        c["wp_slide"] = self.on.isChecked()
        c["wp_mode"] = self.mode.currentText()
        c["wp_shuffle"] = self.order.currentIndex() == 1
        c["wp_fade"] = self.fade.isChecked()
        save_cfg(c)
        self.pl._slideshow_changed()
        self._count()
        if c["wp_slide"] and self.pl._wp_list and c["wallpaper"] not in self.pl._wp_list:
            self.pl.next_wallpaper()            # 剛開啟(或換了來源)時，馬上換成清單裡的圖

    def _next(self):
        if not self.pl.next_wallpaper():
            QMessageBox.information(self, "桌布幻燈片", "請先選擇圖片資料夾，或挑幾張圖片。")


# ---------------- 天氣 (中央氣象署資料，經 GitHub 自動更新；境外地點用 Open-Meteo 備援) ----------------
WX_CODE = {0: "晴天", 1: "大致晴朗", 2: "多雲", 3: "陰天", 45: "有霧", 48: "霧淞", 51: "毛毛雨", 53: "毛毛雨", 55: "濃密毛毛雨",
           56: "凍毛毛雨", 57: "凍毛毛雨", 61: "小雨", 63: "中雨", 65: "大雨", 66: "凍雨", 67: "凍雨", 71: "小雪", 73: "中雪",
           75: "大雪", 77: "雪粒", 80: "陣雨", 81: "陣雨", 82: "強陣雨", 85: "陣雪", 86: "強陣雪", 95: "雷雨",
           96: "雷雨夾小冰雹", 99: "雷雨夾大冰雹"}


def wx_text(code):
    return WX_CODE.get(code, "天氣不明") if code is not None else "天氣不明"


def wx_icon(code):
    if code is None:
        return "❔"
    if code == 0:
        return "☀️"
    if code == 1:
        return "🌤️"
    if code == 2:
        return "⛅"
    if code == 3:
        return "☁️"
    if code in (45, 48):
        return "🌫️"
    if code in (51, 53, 55, 56, 57, 80, 81, 82):
        return "🌦️"
    if code in (61, 63, 65, 66, 67):
        return "🌧️"
    if code in (71, 73, 75, 77, 85, 86):
        return "🌨️"
    if code in (95, 96, 99):
        return "⛈️"
    return "🌡️"


def link_label(prefix, url, text):
    """可點的連結標籤。顏色要用 <span> 包在連結裡才有效 (樣式表會蓋掉調色盤)，深色背景上才看得清楚。"""
    lb = QLabel(f'{prefix}<a href="{url}"><span style="color:#8ab4ff; text-decoration: underline;">{text}</span></a>')
    lb.setOpenExternalLinks(True)
    return lb


def fetch_json(url, timeout=15):
    return json.loads(fetch_text(url, timeout))


def geocode_openmeteo(name):
    """城市/鄉鎮名 → 座標清單 (Open-Meteo 地名查詢，支援中文)"""
    q = urllib.parse.quote(name.strip())
    data = fetch_json(f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=8&language=zh&format=json")
    out = []
    for r in data.get("results") or []:
        if r.get("latitude") is None or r.get("longitude") is None:
            continue
        admin = " ".join(x for x in (r.get("admin2"), r.get("admin1")) if x and x != r.get("name"))
        out.append({"name": r.get("name", ""), "admin": admin, "country": r.get("country", ""),
                    "lat": float(r["latitude"]), "lon": float(r["longitude"])})
    return out


def fetch_weather_openmeteo(lat, lon):
    """目前氣溫 + 今天起 3 天的預報 (最高/最低溫、降雨機率、天氣代碼)"""
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f"
           "&current=temperature_2m,weather_code"
           "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
           "&timezone=auto&forecast_days=3") % (lat, lon)
    d = fetch_json(url)
    cur, dy = d.get("current") or {}, d.get("daily") or {}

    def pick(key, i):
        arr = dy.get(key) or []
        return arr[i] if i < len(arr) else None
    days = [{"date": day, "tmax": pick("temperature_2m_max", i), "tmin": pick("temperature_2m_min", i),
             "pop": pick("precipitation_probability_max", i), "code": pick("weather_code", i)}
            for i, day in enumerate(dy.get("time") or [])]
    if not days:
        raise ValueError("沒有收到預報資料")
    return {"ts": time.time(), "temp": cur.get("temperature_2m"), "code": cur.get("weather_code"), "days": days}


_CWA_CACHE = {"ts": 0.0, "data": None, "etag": None}


_SRC_HINT = [""]       # 使用者在「檢查更新」裡填的來源 (程式旁沒有 update_source.json 時，天氣也用它)


def cwa_url():
    """weather.json 的網址 (由 GitHub Actions 定時更新，授權碼只存在 GitHub Secrets，不在這個程式裡)。"""
    if os.environ.get("TRUCK_WEATHER_URL"):          # 測試用
        return os.environ["TRUCK_WEATHER_URL"]
    rp = parse_repo(default_src()) or parse_repo(_SRC_HINT[0])
    if not rp:
        return ""
    return f"https://raw.githubusercontent.com/{rp[0]}/{rp[1]}/weather-data/weather.json"


def fetch_cwa_json(url, timeout=20, bust=False):
    """讀 weather.json。省流量: 要求壓縮傳輸 (約 8KB)，並帶上次的 ETag，資料沒變時伺服器只回「沒變」(幾乎 0 流量)。"""
    hdr = {"User-Agent": "ets2-player-updater", "Accept-Encoding": "gzip"}
    if bust:
        url += ("&" if "?" in url else "?") + "t=%d" % time.time()      # 手動更新: 換網址，避開 CDN 快取
    elif _CWA_CACHE.get("etag") and _CWA_CACHE["data"]:
        hdr["If-None-Match"] = _CWA_CACHE["etag"]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=timeout) as r:
            raw = r.read(3 * 1024 * 1024 + 1)
            etag, enc = r.headers.get("ETag"), (r.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as e:
        if e.code == 304 and _CWA_CACHE["data"]:
            return _CWA_CACHE["data"], _CWA_CACHE.get("etag")
        raise
    if len(raw) > 3 * 1024 * 1024:
        raise ValueError("檔案異常大")
    if enc == "gzip":
        import gzip
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8")), etag


def cwa_data(force=False):
    if not force and _CWA_CACHE["data"] and time.time() - _CWA_CACHE["ts"] < 600:
        return _CWA_CACHE["data"]
    url = cwa_url()
    if not url:
        raise ValueError("沒有設定氣象資料來源")
    d, etag = fetch_cwa_json(url, 20, bust=force)
    if not d.get("stations") or not d.get("counties"):
        raise ValueError("氣象資料內容不完整")
    _CWA_CACHE.update(ts=time.time(), data=d, etag=etag)
    return d


def _norm_place(t):
    return (t or "").replace("台", "臺").replace(" ", "").strip()


def _km(lat1, lon1, lat2, lon2):
    import math
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def _parse_t(t):
    try:
        return datetime.datetime.strptime((t or "")[:16].replace("T", " "), "%Y-%m-%d %H:%M")
    except Exception:
        return None


def period_label(p, now=None):
    """氣象署 36 小時預報的一個時段 → 「今天白天」「今晚」「明天白天」"""
    now = now or datetime.datetime.now()
    st = _parse_t(p.get("s"))
    if st is None:
        return p.get("label", "")
    day = (st.date() - now.date()).days
    if not (5 <= st.hour < 17):
        return "今晚" if day <= 0 else ("明晚" if day == 1 else "後天晚上")
    return "今天白天" if day <= 0 else ("明天白天" if day == 1 else "後天白天")


def wx_items(wx, now=None):
    """要輪流顯示的幾段預報 (最多 3 段)。有時段資料就用時段，否則退回「今天/明天/後天」。"""
    now = now or datetime.datetime.now()
    out = []
    for p in (wx.get("periods") or []):
        e = _parse_t(p.get("e"))
        if e is None or e > now:
            out.append(dict(p, label=period_label(p, now)))
    if not out:
        for i, d in enumerate((wx.get("days") or [])[:3]):
            out.append(dict(d, label=("今天", "明天", "後天")[i]))
    return out[:3]


def fetch_weather_cwa(lat, lon, force=False):
    d = cwa_data(force)
    best, bd = None, 1e9
    for st in d["stations"]:
        k = _km(lat, lon, st["la"], st["lo"])
        if k < bd:
            best, bd = st, k
    if best is None or bd > 40:
        raise ValueError("這個位置離台灣的氣象站太遠")
    cd = d["counties"].get(best["c"]) or {}
    days = cd.get("days") or []
    if not days:
        raise ValueError("沒有收到預報資料")
    d0 = days[0]
    return {"ts": time.time(), "data_ts": d.get("ts"), "periods": cd.get("periods") or [],
            "temp": best.get("temp"), "code": best.get("code") if best.get("wx") else d0.get("code"),
            "text": best.get("wx") or d0.get("text"), "days": days, "src": "cwa",
            "place": (best["c"] + best.get("t", "")) if bd <= 5 else best["c"], "updated": d.get("updated", "")}


_PLACE_SUF = ("區", "鄉", "鎮", "市", "縣")


def _strip_suf(t):
    return t[:-1] if len(t) >= 3 and t[-1] in _PLACE_SUF else t


def geocode_cwa(name):
    d = cwa_data()
    q = _norm_place(name)
    if not q:
        return []
    qs = _strip_suf(q)
    seen, out = set(), []
    for st in d["stations"]:
        key = (st["c"], st.get("t", ""))
        town = _norm_place(st.get("t", ""))
        cty = _norm_place(st["c"])
        hit = (q in town or q in cty or q in _norm_place(st["n"]) or (town and town in q) or (q.startswith(cty) and q[len(cty):] in town)
               or (qs != q and (qs in town or qs in cty or qs in _norm_place(st["n"]))))
        if hit and key not in seen:
            seen.add(key)
            out.append({"name": st.get("t") or st["c"], "admin": st["c"], "country": "台灣", "lat": st["la"], "lon": st["lo"]})
    return out[:12]


def geocode(name):
    """先用中央氣象署資料找台灣的縣市/鄉鎮；找不到或讀不到才用 Open-Meteo (可搜尋國外)。"""
    local, err = [], ""
    try:
        local = geocode_cwa(name)
    except Exception as e:
        err = str(e)
    if local:
        return local
    tries = [name.strip()]
    s2 = _strip_suf(_norm_place(name))
    if s2 and s2 not in tries:
        tries.append(s2)
    last = None
    for t in tries:
        try:
            r = geocode_openmeteo(t)
            if r:
                return r
        except Exception as e:
            last = e
    if last is not None:
        if err:
            raise RuntimeError(f"氣象資料讀取失敗 ({err})；備援查詢也失敗 ({last})")
        raise last
    return []


def _deg(x):
    return "?" if x is None else f"{round(x)}°"


def fetch_weather(lat, lon, force=False):
    """台灣地點用中央氣象署資料；境外或讀不到時用 Open-Meteo 備援。"""
    try:
        return fetch_weather_cwa(lat, lon, force)
    except Exception as e1:
        try:
            r = fetch_weather_openmeteo(lat, lon)
            r["src"] = "om"
            return r
        except Exception as e2:
            raise RuntimeError(f"{e1}；備援也失敗 ({e2})")


def locate_windows():
    """用 Windows 的定位服務取得目前位置 (緯度, 經度)。失敗丟 RuntimeError(說明)。"""
    if not IS_WIN:
        raise RuntimeError("自動定位目前只支援 Windows，請改用搜尋地區名稱。")
    ps = ("Add-Type -AssemblyName System.Device;"
          "$w=New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::Default);"
          "$w.Start();$t=0;"
          "while($w.Status -ne 'Ready' -and $w.Permission -ne 'Denied' -and $t -lt 150){Start-Sleep -Milliseconds 100;$t++};"
          "if($w.Permission -eq 'Denied'){exit 5};"
          "$l=$w.Position.Location;if($l.IsUnknown){exit 6};"
          "[string]::Format([Globalization.CultureInfo]::InvariantCulture,'{0},{1}',$l.Latitude,$l.Longitude)")
    r = _ps_run(ps, 45)
    if r.returncode == 5:
        raise RuntimeError("Windows 沒有允許定位。請到「設定 > 隱私權與安全性 > 位置」開啟位置服務，並允許桌面應用程式存取位置。")
    if r.returncode == 6:
        raise RuntimeError("抓不到位置 (電腦可能沒有 Wi-Fi 或 GPS，或位置服務沒開)。請改用搜尋地區名稱。")
    try:
        lat, lon = (float(x) for x in r.stdout.decode("utf-8", "ignore").strip().splitlines()[-1].split(","))
        return lat, lon
    except Exception:
        raise RuntimeError("定位失敗，請改用搜尋地區名稱。")


class Net(QObject):
    """背景執行緒做網路工作，結果用訊號送回主執行緒: res(標籤, ("ok", 結果) 或 ("err", 錯誤訊息))"""
    res = Signal(str, object)

    def run(self, tag, fn, *args):
        def work():
            try:
                out = ("ok", fn(*args))
            except Exception as e:
                out = ("err", str(e) or e.__class__.__name__)
            self.res.emit(tag, out)
        threading.Thread(target=work, daemon=True).start()


class WeatherDialog(QDialog):
    """天氣與定位設定"""
    def __init__(self, pl):
        super().__init__(pl)
        self.pl = pl
        c = pl.cfg
        self.setWindowTitle("天氣與定位")
        self.resize(520, 560)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("找地區 (城市、鄉鎮名都可以，中文英文皆可):"))
        r = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText("例如 二崙、台北市、Tokyo")
        self.q.returnPressed.connect(self.search)
        r.addWidget(self.q, 1)
        sb = QPushButton("🔍 搜尋")
        sb.clicked.connect(self.search)
        r.addWidget(sb)
        v.addLayout(r)
        self.results = QListWidget()
        self.results.setMaximumHeight(150)
        self.results.itemDoubleClicked.connect(lambda *_: self.choose())
        v.addWidget(self.results)
        r = QHBoxLayout()
        cb = QPushButton("✔ 用選到的地區")
        cb.clicked.connect(self.choose)
        r.addWidget(cb)
        lb = QPushButton("📍 自動定位 (Windows 定位服務)")
        lb.clicked.connect(self.locate)
        r.addWidget(lb)
        v.addLayout(r)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("sub")
        v.addWidget(self.status)

        v.addSpacing(8)
        v.addWidget(QLabel("報時時唸的地區名稱 (可以自己改，例如改成 家裡、二崙鄉):"))
        self.name = QLineEdit(c["weather_name"])
        self.name.textChanged.connect(self._name_changed)
        v.addWidget(self.name)
        self.coord = QLabel("")
        self.coord.setObjectName("sub")
        v.addWidget(self.coord)
        self.extra = QCheckBox("報氣溫時，也報天氣狀況與降雨機率 (例如「多雲，降雨機率百分之30」)")
        self.extra.setChecked(c["chime_weather_extra"])
        self.extra.toggled.connect(lambda on: c.__setitem__("chime_weather_extra", on))
        v.addWidget(self.extra)
        v.addStretch(1)
        v.addWidget(link_label("天氣資料來源: ", "https://opendata.cwa.gov.tw/", "中央氣象署開放資料平臺"))
        v.addWidget(link_label("國外地點備援: ", "https://open-meteo.com/", "Weather data by Open-Meteo.com"))
        note = QLabel("隱私說明: 台灣的天氣是從你的 GitHub 倉庫讀取一份定時更新的資料，不會把座標送出去 (座標只在你的電腦上比對)；只有查國外地點時才會把座標送到 Open-Meteo；用線上女聲報時時，會把要唸的那句話 (時間、地區名稱、氣溫) 送到 Microsoft 的線上語音服務。座標只存在你自己的設定檔裡。")
        note.setObjectName("sub")
        note.setWordWrap(True)
        v.addWidget(note)
        r = QHBoxLayout()
        tb = QPushButton("🔊 試聽播報")
        tb.clicked.connect(lambda: pl._announce(test=True))
        r.addWidget(tb)
        r.addStretch(1)
        cl = QPushButton("關閉")
        cl.clicked.connect(self.accept)
        r.addWidget(cl)
        v.addLayout(r)
        self._coord()

    def _coord(self):
        c = self.pl.cfg
        self.coord.setText(f"目前座標: {c['weather_lat']:.3f}, {c['weather_lon']:.3f}" if c["weather_lat"] is not None else "還沒有設定地區")

    def _name_changed(self, t):
        self.pl.cfg["weather_name"] = t.strip()
        self.pl._show_weather()

    def search(self):
        t = self.q.text().strip()
        if not t:
            return
        self.status.setText("搜尋中...")
        self.pl.net.run("geo", geocode, t)

    def locate(self):
        self.status.setText("定位中... (最多等 15 秒；第一次可能會跳出 Windows 的位置權限詢問)")
        self.pl.net.run("loc", locate_windows)

    def on_net(self, tag, out):
        kind, val = out
        if tag == "geo":
            self.results.clear()
            if kind == "err":
                self.status.setText("⚠️ 搜尋失敗: " + val)
                return
            if not val:
                self.status.setText("找不到這個地區，換個名字試試 (例如加上縣市名)。")
                return
            for r in val:
                it = QListWidgetItem("　".join(x for x in (r["name"], r["admin"], r["country"]) if x))
                it.setData(Qt.UserRole, r)
                self.results.addItem(it)
            self.results.setCurrentRow(0)
            self.status.setText(f"找到 {len(val)} 個，請選一個 (雙擊或按「用選到的地區」)。")
        elif tag == "loc":
            if kind == "err":
                self.status.setText("⚠️ " + val)
                return
            lat, lon = val
            self.pl.cfg["weather_name"] = ""
            self.name.setText("")
            self._set_place(None, lat, lon)
            self.status.setText("✅ 已定位，正在取得地區名稱。Windows 只提供座標，名稱取自附近的氣象站 (台灣以外要自己填)；不對可以直接改下方「報時時唸的地區名稱」。")

    def choose(self):
        it = self.results.currentItem()
        if not it:
            self.status.setText("請先搜尋並選一個地區。")
            return
        r = it.data(Qt.UserRole)
        self._set_place(r["name"], r["lat"], r["lon"])
        self.status.setText(f"✅ 已設定為 {r['name']}。")

    def _set_place(self, name, lat, lon):
        c = self.pl.cfg
        c["weather_lat"], c["weather_lon"] = lat, lon
        if name:
            self.name.setText(name)
            c["weather_name"] = name
        save_cfg(c)
        self._coord()
        self.pl.weather = None
        self.pl.refresh_weather()
        self.pl._show_weather()


class Hot(QObject):
    prev = Signal()
    toggle = Signal()
    next = Signal()


EDGE_VOICES = {          # Edge 線上女聲 (需要網路；不是微軟正式開放的服務，有一天可能失效，失效時自動改用 Windows 內建女聲)
    "曉臻 (台灣・線上)": "zh-TW-HsiaoChenNeural",
    "曉雨 (台灣・線上)": "zh-TW-HsiaoYuNeural",
    "曉曉 (中文・線上)": "zh-CN-XiaoxiaoNeural",
    "曉伊 (中文・線上)": "zh-CN-XiaoyiNeural",
}
VOICE_AUTO = "自動 (優先用最好聽的女聲)"


def edge_available():
    try:
        return importlib.util.find_spec("edge_tts") is not None
    except Exception:
        return False


def _ps_run(ps, timeout=60):
    flags = 0x08000000 if os.name == "nt" else 0      # CREATE_NO_WINDOW，不跳出黑視窗
    ps = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + ps
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                          creationflags=flags, capture_output=True, timeout=timeout)


class Speaker(QObject):
    """語音報時 (只用女聲)。Windows 內建語音 (System.Speech) 不需安裝套件；另可用 Edge 線上女聲 (edge-tts，要網路)。
    done(code): 0=成功  3=找不到女聲  5=線上語音失敗、已改用內建女聲  其他=失敗"""
    done = Signal(int)
    voices = Signal(list)

    def list_voices(self):
        def run():
            names = []
            try:
                r = _ps_run("Add-Type -AssemblyName System.Speech;"
                            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()|"
                            "Where-Object{$_.Enabled -and $_.VoiceInfo.Gender -eq 'Female' -and $_.VoiceInfo.Culture.Name -like 'zh-*'}|"
                            "ForEach-Object{$_.VoiceInfo.Name}", 30)
                names = [x.strip() for x in r.stdout.decode("utf-8", "ignore").splitlines() if x.strip()]
            except Exception:
                pass
            self.voices.emit(names)
        threading.Thread(target=run, daemon=True).start()

    def speak(self, text, voice="", rate=0):
        threading.Thread(target=self._run, args=(text, voice, rate), daemon=True).start()

    def _edge(self, text, short, rate):
        import asyncio, tempfile, edge_tts
        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            async def go():
                await asyncio.wait_for(edge_tts.Communicate(text, short, rate="%+d%%" % (rate * 10)).save(path), 15)
            asyncio.run(go())
            if os.path.getsize(path) < 500:
                raise RuntimeError("線上語音沒有回傳聲音")
            snd = pygame.mixer.Sound(path)
            ch = snd.play()
            t0 = time.time()
            while ch is not None and ch.get_busy() and time.time() - t0 < 40:
                time.sleep(0.1)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def _sapi(self, text, voice, rate):
        want = (voice or "").replace("'", "''")
        t = text.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$vs=$s.GetInstalledVoices()|Where-Object{$_.Enabled -and $_.VoiceInfo.Gender -eq 'Female'};"
            f"$v=$vs|Where-Object{{$_.VoiceInfo.Name -eq '{want}'}}|Select-Object -First 1;"
            "if(-not $v){$v=$vs|Where-Object{$_.VoiceInfo.Culture.Name -eq 'zh-TW'}|Select-Object -First 1};"
            "if(-not $v){$v=$vs|Where-Object{$_.VoiceInfo.Culture.Name -like 'zh-*'}|Select-Object -First 1};"
            "if(-not $v){exit 3};"
            f"$s.SelectVoice($v.VoiceInfo.Name);$s.Volume=100;$s.Rate={int(rate)};"
            f"$s.Speak('{t}')"
        )
        try:
            return _ps_run(ps, 40).returncode
        except subprocess.TimeoutExpired:
            return -2

    def _run(self, text, voice, rate):
        try:
            used_edge_fail = False
            short = EDGE_VOICES.get(voice)
            if short is None and (not voice or voice == VOICE_AUTO) and edge_available() and pygame is not None:
                short = EDGE_VOICES["曉臻 (台灣・線上)"]
            if short and edge_available() and pygame is not None:
                try:
                    self._edge(text, short, rate)
                    self.done.emit(0)
                    return
                except Exception:
                    used_edge_fail = True
            code = self._sapi(text, "" if voice in EDGE_VOICES or voice == VOICE_AUTO else voice, rate)
            self.done.emit(5 if (code == 0 and used_edge_fail) else code)
        except Exception:
            self.done.emit(-1)


class NumBox(QLineEdit):
    """只能輸入數字的小輸入框 (QSpinBox 套樣式後文字會消失，所以自己做)"""
    def __init__(self, v, lo, hi):
        super().__init__(str(v))
        self.lo, self.hi = lo, hi
        self.setValidator(QIntValidator(lo, hi))
        self.setFixedWidth(64)
        self.setAlignment(Qt.AlignCenter)

    def value(self):
        try:
            return max(self.lo, min(self.hi, int(self.text())))
        except ValueError:
            return self.lo

    def setValue(self, v):
        self.setText(str(v))


class Drawer(QWidget):
    """右側可滑出的抽屜: 外框寬度做動畫，內容固定寬度、被裁切"""
    def __init__(self, inner, inner_w):
        super().__init__()
        self.inner, self.inner_w = inner, inner_w
        inner.setParent(self)
        self.setFixedWidth(0)
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(220)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(lambda v: self.setFixedWidth(int(v)))
        self.anim.finished.connect(self._finished)

    def resizeEvent(self, e):
        self.inner.setGeometry(0, 0, self.inner_w, self.height())
        super().resizeEvent(e)

    def _finished(self):
        if self.width() == 0:
            self.hide()

    def slide(self, opening, animate=True):
        self.anim.stop()
        end = self.inner_w if opening else 0
        if opening:
            self.show()
        if not animate:
            self.setFixedWidth(end)
            self.setVisible(opening)
            return
        self.anim.setStartValue(self.width())
        self.anim.setEndValue(end)
        self.anim.start()


WEEK = "一二三四五六日"


def starfield(w, h):
    rnd = random.Random(7)
    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor(4, 6, 20))
    g.setColorAt(1, QColor(14, 12, 44))
    p.fillRect(0, 0, w, h, QBrush(g))
    for _ in range(int(w * h / 7000)):
        c = rnd.randrange(80, 210)
        p.setPen(QColor(c, c, min(255, c + 45), rnd.randrange(120, 255)))
        p.drawPoint(rnd.randrange(w), rnd.randrange(h))
    for _ in range(int(w * h / 50000)):
        x, y, r = rnd.randrange(w), rnd.randrange(h), rnd.choice((5, 7, 10))
        rg = QRadialGradient(x, y, r)
        rg.setColorAt(0, QColor(255, 255, 255, 230))
        rg.setColorAt(0.25, QColor(190, 200, 255, 120))
        rg.setColorAt(1, QColor(120, 140, 255, 0))
        p.setBrush(QBrush(rg))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPoint(x, y), r, r)
    p.end()
    return img


class PwDialog(QDialog):
    """輸入密碼的小視窗 (左下角多一個「忘記密碼」按鈕)"""

    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.forgot = False
        v = QVBoxLayout(self)
        v.addWidget(QLabel(text))
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.returnPressed.connect(self.accept)
        v.addWidget(self.edit)
        r = QHBoxLayout()
        fg = QPushButton("🆘 忘記密碼")
        fg.clicked.connect(self._forgot)
        ok = QPushButton("確定")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        r.addWidget(fg)
        r.addStretch(1)
        r.addWidget(ok)
        r.addWidget(cancel)
        v.addLayout(r)

    def _forgot(self):
        self.forgot = True
        self.reject()

    def text(self):
        return self.edit.text()


class LockDialog(QDialog):
    """選擇要鎖起來的資料夾 (打勾 = 鎖定)"""

    def __init__(self, pl, paths, locked, change_pw):
        super().__init__(pl)
        self.setWindowTitle("資料夾鎖定設定")
        self.resize(660, 480)
        v = QVBoxLayout(self)
        t = QLabel("🔒 資料夾鎖定")
        t.setObjectName("dtitle")
        v.addWidget(t)
        tip = QLabel("打勾的資料夾會被鎖起來：沒解鎖的時候，播放器的清單裡看不到它們，而且在硬碟上會被設成隱藏 (檔案總管預設看不到)。"
                     "取消打勾 = 解除鎖定，硬碟上的隱藏也會恢復。\n"
                     "注意：這是「藏起來 + 密碼」，不是加密。懂電腦的人打開「顯示隱藏的檔案」或直接輸入路徑，還是進得去。")
        tip.setObjectName("sub")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.lw = QListWidget()
        for p in paths:
            it = QListWidgetItem(p)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if os.path.normcase(os.path.normpath(p)) in locked else Qt.Unchecked)
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            self.lw.addItem(it)
        v.addWidget(self.lw, 1)
        r = QHBoxLayout()
        pw = QPushButton("🔑 更改密碼…")
        pw.clicked.connect(change_pw)
        ok = QPushButton("確定")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        r.addWidget(pw)
        r.addStretch(1)
        r.addWidget(ok)
        r.addWidget(cancel)
        v.addLayout(r)

    def checked(self):
        return [self.lw.item(i).data(Qt.UserRole) for i in range(self.lw.count()) if self.lw.item(i).checkState() == Qt.Checked]


class VideoTree(QTreeWidget):
    """影片清單: 可以從檔案總管把資料夾或影片檔直接拖進來"""
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.dropped.emit(paths)
        else:
            e.ignore()


# ---------------- 跑馬燈 (歌名太長時捲動顯示) ----------------
MARQUEE_GAP = "     ·     "     # 一圈跑完接回開頭時，中間隔的符號
MARQUEE_MS = 160               # 每隔多少毫秒往前捲一個字
MARQUEE_WAIT = 6               # 剛開始 (或一圈跑完) 先停幾格再跑，約 1 秒，方便先看清楚開頭


def marquee_frame(fm, text, step, width, cache=None):
    """跑馬燈第 step 格的畫面。text 放得下 (不用跑) 就回傳 None。
    做法: 把「歌名 + 間隔」接成一圈，從第 step 個字開始，取到塞滿 width 像素為止。
    fm 是 QFontMetrics (只用到 horizontalAdvance)；cache 是字寬快取。"""
    cache = {} if cache is None else cache

    def cw(ch):
        v = cache.get(ch)
        if v is None:
            v = cache[ch] = fm.horizontalAdvance(ch)
        return v
    if width <= 0 or sum(cw(c) for c in text) <= width:
        return None
    ring = text + MARQUEE_GAP
    s = step % len(ring)
    out, used = [], 0
    for ch in ring[s:] + ring[:s] + ring:
        w = cw(ch)
        if used + w > width:
            break
        out.append(ch)
        used += w
    return "".join(out)


class MarqueeLabel(QLabel):
    """正在播放的歌名: 放得下就靜止不動，太長就像跑馬燈一樣循環捲動。
    文字還是由 QLabel 自己畫，所以主題的顏色、字型、粗體都照舊。text() 永遠回傳完整歌名。"""

    def __init__(self, text=""):
        super().__init__("")
        self._full, self._step, self._wait, self._cache = "", 0, 0, {}
        self._timer = QTimer(self)
        self._timer.setInterval(MARQUEE_MS)
        self._timer.timeout.connect(self._tick)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # 不要讓長歌名把整個視窗撐寬
        self.setMinimumWidth(40)
        self.setText(text)

    def text(self):
        return self._full

    def setText(self, t):
        t = str(t)
        if t == self._full:
            return                      # 同一句重複設定 (有些地方會定時重設) 不要讓跑馬燈從頭來
        self._full, self._step, self._wait = t, 0, MARQUEE_WAIT
        self.setToolTip(t)
        self._refresh()

    def _refresh(self):
        frame = marquee_frame(self.fontMetrics(), self._full, self._step, self.contentsRect().width() - 6, self._cache)
        if frame is None:
            QLabel.setText(self, self._full)
            self._timer.stop()
        else:
            QLabel.setText(self, frame)
            if self.isVisible() and not self._timer.isActive():
                self._timer.start()

    def _tick(self):
        if self._wait > 0:
            self._wait -= 1
            return
        self._step += 1
        if self._step % (len(self._full) + len(MARQUEE_GAP)) == 0:
            self._wait = MARQUEE_WAIT
        self._refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self._refresh()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.FontChange:
            self._cache.clear()
            self._refresh()
        super().changeEvent(e)

    def sizeHint(self):
        return QSize(240, max(QLabel.sizeHint(self).height(), self.fontMetrics().height() + 8))

    def minimumSizeHint(self):
        return QSize(40, max(QLabel.minimumSizeHint(self).height(), self.fontMetrics().height() + 8))


class HoverMarquee(QObject):
    """清單的跑馬燈: 滑鼠指到的那一列，名字太長就開始捲動，移開就恢復原樣。
    用定時器偵測滑鼠位置，不攔截任何滑鼠事件，所以不會影響點擊、勾選、拖曳。
    捲動時是暫時改那一列的文字 (改的時候擋住 itemChanged 訊號，不會觸發任何動作)。"""

    def __init__(self, tree, cols):
        super().__init__(tree)
        self.tree, self.cols, self.cache = tree, tuple(cols), {}
        self._item, self._col, self._full, self._avail = None, 0, "", 0
        self._step = self._wait = 0
        self._timer = QTimer(self)
        self._timer.setInterval(MARQUEE_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _put(self, it, col, text):
        self.tree.blockSignals(True)
        try:
            it.setText(col, text)
        except RuntimeError:               # 那一列已經被清單重建刪掉了
            pass
        finally:
            self.tree.blockSignals(False)

    def reset(self):
        """還原目前正在捲動的那一列 (清單要改文字、重建之前先呼叫)"""
        if self._item is not None:
            self._put(self._item, self._col, self._full)
        self._item = None

    def _avail_width(self, it, idx):
        w = self.tree.visualRect(idx).width() - 20            # 扣掉左右留白
        if it.flags() & Qt.ItemIsUserCheckable:
            w -= 26                                            # 再扣掉勾選框
        return w

    def _tick(self):
        t = self.tree
        try:
            if not t.isVisible() or not t.underMouse():
                self.reset()
                return
            idx = t.indexAt(t.viewport().mapFromGlobal(QCursor.pos()))
            it = t.itemFromIndex(idx) if idx.isValid() else None
            if it is None or idx.column() not in self.cols:
                self.reset()
                return
            if it is not self._item or idx.column() != self._col:
                self.reset()
                self._item, self._col, self._full = it, idx.column(), it.text(idx.column())
                self._avail, self._step, self._wait = self._avail_width(it, idx), 0, MARQUEE_WAIT
            if marquee_frame(t.fontMetrics(), self._full, 0, self._avail, self.cache) is None:
                return                                         # 名字放得下，不用捲
            if self._wait > 0:
                self._wait -= 1
                return
            self._step += 1
            if self._step % (len(self._full) + len(MARQUEE_GAP)) == 0:
                self._wait = MARQUEE_WAIT
            self._put(it, self._col, marquee_frame(t.fontMetrics(), self._full, self._step, self._avail, self.cache) or self._full)
        except RuntimeError:                                   # 清單剛被重建，舊的那一列已不存在
            self._item = None


if VIDEO_OK:
    class VideoView(QVideoWidget):
        """影片畫面 (像 MPC-HC): 雙擊 = 全螢幕 / 還原，滑鼠滾輪 = 音量，空白鍵 = 播放 / 暫停，
        也可以把影片檔或資料夾直接拖進畫面來播"""
        dropped = Signal(list)
        moved = Signal()

        def __init__(self):
            super().__init__()
            self.on_toggle_fs = self.on_key = self.on_wheel = None
            self.setMinimumHeight(160)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setMouseTracking(True)
            self.setAcceptDrops(True)
            self.setStyleSheet("background-color: black;")

        def mouseDoubleClickEvent(self, e):
            if self.on_toggle_fs:
                self.on_toggle_fs()
            self.setFocus()
            e.accept()

        def mouseMoveEvent(self, e):
            self.moved.emit()
            super().mouseMoveEvent(e)

        def keyPressEvent(self, e):
            if self.on_key and self.on_key(e):
                e.accept()
                return
            super().keyPressEvent(e)

        def wheelEvent(self, e):
            if self.on_wheel and self.on_wheel(e.angleDelta().y()):
                e.accept()
                return
            super().wheelEvent(e)

        def dragEnterEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()
            else:
                e.ignore()

        def dragMoveEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()
            else:
                e.ignore()

        def dropEvent(self, e):
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            if paths:
                e.acceptProposedAction()
                QTimer.singleShot(0, lambda p=paths: self.dropped.emit(p))
            else:
                e.ignore()


class FsBar(QFrame):
    """全螢幕時浮在畫面下方的控制列 (像 MPC-HC: 滑鼠動一下才出現，不動就自動收起)。
    它是獨立的小視窗，不搶鍵盤焦點，所以空白鍵 / Esc 還是由影片畫面接收。"""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setObjectName("fsbar")
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedHeight(92)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 8, 18, 10)
        v.setSpacing(4)
        sr = QHBoxLayout()
        self.cur_lbl = QLabel("0:00")
        self.cur_lbl.setFixedWidth(70)
        self.cur_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sr.addWidget(self.cur_lbl)
        self.seek = SeekSlider()
        sr.addWidget(self.seek, 1)
        self.tot_lbl = QLabel("0:00")
        self.tot_lbl.setFixedWidth(70)
        sr.addWidget(self.tot_lbl)
        v.addLayout(sr)
        cr = QHBoxLayout()
        cr.setSpacing(6)

        def mk(txt, tip, w=46):
            b = QPushButton(txt)
            b.setFixedSize(w, 32)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            cr.addWidget(b)
            return b

        self.prev_btn = mk("◀◀", "上一部")
        self.play_btn = mk("▶", "播放 / 暫停")
        self.stop_btn = mk("⏹", "停止")
        self.next_btn = mk("▶▶", "下一部")
        cr.addSpacing(14)
        self.vol_lbl = QLabel("🔊")
        cr.addWidget(self.vol_lbl)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(120)
        self.vol.setFocusPolicy(Qt.NoFocus)
        cr.addWidget(self.vol)
        cr.addSpacing(14)
        self.title = QLabel("")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)      # 片名太長就自動被截掉，不會把控制列撐寬
        cr.addWidget(self.title, 1)
        self.exit_btn = mk("⛶ 離開全螢幕", "離開全螢幕 (Esc)", 120)
        v.addLayout(cr)
        self.style_it("#5865f2")

    def style_it(self, acc):
        self.setStyleSheet(f"""
        QFrame#fsbar {{ background-color: rgba(18,19,23,235); }}
        QLabel {{ color: #f2f3f5; background: transparent; font-size: 13px; font-family: "Microsoft JhengHei UI", "Noto Sans CJK TC", sans-serif; }}
        QPushButton {{ color: #f2f3f5; background-color: rgba(255,255,255,28); border: none; border-radius: 6px; font-size: 14px; font-family: "Microsoft JhengHei UI", "Noto Sans CJK TC", sans-serif; }}
        QPushButton:hover {{ background-color: {acc}; color: #ffffff; }}
        QSlider::groove:horizontal {{ height: 6px; background: rgba(255,255,255,60); border-radius: 3px; }}
        QSlider::sub-page:horizontal {{ background: {acc}; border-radius: 3px; }}
        QSlider::handle:horizontal {{ background: #ffffff; width: 14px; height: 14px; margin: -4px 0; border-radius: 7px; }}
        """)


class CycleButton(QPushButton):
    """可以亮 / 不亮的按鈕，但按下去不會自己切換，下一個狀態由程式決定 (亂跳按鈕用)"""
    def nextCheckState(self):
        pass


# ====================== 分享到手機 (電腦臨時開一個只有區域網路看得到的小網頁，手機掃 QR code 下載你勾選的歌) ======================
import http.server, ipaddress, mimetypes, secrets, socket
import html as _html
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStackedWidget

SHARE_IDLE_S = 600           # 這麼久沒有任何人連進來就自動關閉
SHARE_MAX_BAD = 10           # 口令錯誤這麼多次就直接關閉 (有人在亂猜)


def lan_ip():
    """這台電腦在區域網路的 IP (不會真的送出封包)。抓不到就回 127.0.0.1"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def radmin_ip():
    """Radmin VPN 給這台電腦的 26.x.x.x 位址；Radmin 沒開回傳 None"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("26.0.0.1", 1))
        ip = s.getsockname()[0]
        return ip if ip.startswith("26.") else None
    except Exception:
        return None
    finally:
        s.close()


TUNNEL_MAX_S = 30 * 60        # 外網網址最多開多久
CLOUDFLARED_API = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"
CLOUDFLARED_ASSET = "cloudflared-windows-amd64.exe"


def cloudflared_path():
    """回傳 cloudflared.exe 的路徑；沒有就從 Cloudflare 官方 GitHub 下載，並核對 GitHub 公布的 SHA-256"""
    path = os.path.join(HERE, "cloudflared.exe")
    if os.path.isfile(path):
        return path
    req = urllib.request.Request(CLOUDFLARED_API, headers={"User-Agent": "TruckPlayer"})
    with urllib.request.urlopen(req, timeout=30) as r:
        info = json.load(r)
    asset = next(a for a in info["assets"] if a["name"] == CLOUDFLARED_ASSET)
    want = asset.get("digest") or ""
    if not want.startswith("sha256:"):
        raise RuntimeError("GitHub 沒有提供檢查碼，為了安全不下載")
    tmp, h = path + ".part", hashlib.sha256()
    with urllib.request.urlopen(asset["browser_download_url"], timeout=60) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(262144)
            if not b:
                break
            h.update(b)
            f.write(b)
    if h.hexdigest() != want[7:]:
        os.remove(tmp)
        raise RuntimeError("下載的檔案檢查碼不符，已刪除")
    os.replace(tmp, path)
    return path


def dns_ready(host):
    """用 Cloudflare 的 HTTPS DNS 查網址生效了沒 (不經過本機 DNS，才不會讓電腦記住「查不到」)。查不了回傳 None"""
    try:
        req = urllib.request.Request("https://cloudflare-dns.com/dns-query?type=A&name=" + host,
                                     headers={"accept": "application/dns-json", "User-Agent": "TruckPlayer"})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.load(r)
        return d.get("Status") == 0 and bool(d.get("Answer"))
    except Exception:
        return None


class Tunnel:
    """在背景開一條 Cloudflare Quick Tunnel。cb("url", 網址) 或 cb("fail", 原因)"""

    def __init__(self, port, cb):
        self.port, self.cb = port, cb
        self.proc = None
        self.closed = False
        self.ready = False
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            exe = cloudflared_path()
            with self.lock:
                if self.closed:
                    return
                self.proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--protocol", "http2",     # http2 走 TCP，很多網路會擋預設的 UDP
                                              "--url", "http://127.0.0.1:%d" % self.port],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             text=True, encoding="utf-8", errors="replace",
                                             creationflags=0x08000000 if os.name == "nt" else 0)
                atexit.register(self.stop)
            threading.Timer(60, self._timeout).start()
            url, registered = None, False
            for line in self.proc.stdout:              # 要一直讀，不然它的輸出塞滿會卡住
                m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
                if m:
                    url = m.group(0)
                registered = registered or "Registered tunnel connection" in line
                if url and registered and not self.ready:
                    self.ready = True                  # 通道連上了，另一個執行緒等網址生效
                    threading.Thread(target=self._announce, args=(url,), daemon=True).start()
            if not self.closed:
                self.cb("fail", "通道中斷了" if self.ready else "建立不了通道 (請確認網路或防毒軟體，或晚點再試)")
        except Exception as e:
            if not self.closed:
                self.cb("fail", str(e))

    def _timeout(self):
        if not self.ready and not self.closed:
            self.cb("fail", "等了 60 秒通道還是連不上 (可能被網路或防毒軟體擋住)")

    def _announce(self, url):
        host = url.split("//")[1]
        for _ in range(30):                            # 最多再等約 60 秒
            ok = dns_ready(host)
            if ok or self.closed:
                break
            if ok is None:                             # 查不了就固定等一段時間
                time.sleep(20)
                break
            time.sleep(2)
        time.sleep(5)
        if not self.closed:
            self.cb("url", url)

    def stop(self):
        with self.lock:
            self.closed = True
            if self.proc and self.proc.poll() is None:
                self.proc.kill()


FW_RULE = "TruckPlayerSharePort"
SHARE_PORTS = range(47800, 47810)        # 分享固定用這幾個埠，防火牆規則認埠不認程式路徑 (路徑有特殊字元的電腦也加得進去)
FW_PORTS = "%d-%d" % (SHARE_PORTS[0], SHARE_PORTS[-1])


def fw_rule_exists():
    """Windows 防火牆有沒有分享用的規則。回傳 True / False；非 Windows 或查不出來回傳 None (不要擋人)"""
    if os.name != "nt":
        return None
    try:
        r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", "name=" + FW_RULE],
                           capture_output=True, creationflags=0x08000000, timeout=15)
        return r.returncode == 0 and FW_PORTS.encode() in r.stdout
    except Exception:
        return None


def fw_rule_ok():
    return fw_rule_exists() is not False


def _fw_elevated(args, want_exists):
    """用系統管理員權限 (會跳 Windows 權限視窗，按「是」才會執行) 跑 netsh，再等到規則的有無變成想要的狀態"""
    try:
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", "netsh", args, None, 0) <= 32:      # 沒回傳成功 = 使用者在權限視窗按了「否」
            return False
        for _ in range(30):                                  # 提升權限的 netsh 是另一個程序，等它做完 (最多約 15 秒)
            time.sleep(0.5)
            if fw_rule_exists() is want_exists:
                return True
    except Exception:
        pass
    return False


def fw_add_rule():
    """加入防火牆規則: 只開分享用的 TCP 埠、私人 / 公用網路，而且只接受「同一個區域網路 (localsubnet)」的設備。回傳是否成功"""
    if os.name != "nt":
        return True
    return _fw_elevated('advfirewall firewall add rule name="%s" dir=in action=allow enable=yes profile=private,public protocol=TCP localport=%s remoteip=localsubnet'
                        % (FW_RULE, FW_PORTS), True)


def fw_remove_rule():
    if os.name != "nt":
        return True
    return _fw_elevated('advfirewall firewall delete rule name="%s"' % FW_RULE, False)


def qr_pixmap(text, box=7):
    """文字 → QR code 的 QPixmap (用 qrcode 套件算出方格，自己畫，不需要 Pillow)"""
    import qrcode
    q = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(text)
    q.make(fit=True)
    m = q.get_matrix()
    n = len(m)
    img = QImage(n * box, n * box, QImage.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("black"))
    for y, row in enumerate(m):
        for x, on in enumerate(row):
            if on:
                p.drawRect(x * box, y * box, box, box)
    p.end()
    return QPixmap.fromImage(img)


class _ShareHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"          # 每個請求用完就斷線，簡單
    server_version = "Share"
    sys_version = ""

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        sv = self.server
        try:
            ip = ipaddress.ip_address(self.client_address[0])
            if sv.mode == "radmin":                                            # 只讓 Radmin 網路裡的電腦連
                allowed = ip in ipaddress.ip_network("26.0.0.0/8")
            elif sv.mode == "tunnel":                                          # 只讓本機的通道程式連
                allowed = ip.is_loopback
            else:                                                              # 只讓區域網路內的設備連，外面來的一律拒絕
                allowed = ip.is_private or ip.is_loopback or ip.is_link_local
            if not allowed:
                return self._send(403, "Forbidden")
        except ValueError:
            return self._send(403, "Forbidden")
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/favicon.ico":
            return self._send(404, "Not found")
        k = urllib.parse.parse_qs(u.query).get("k", [""])[0]
        if not secrets.compare_digest(k.encode("utf-8"), sv.token.encode("utf-8")):
            sv.bad += 1
            sv.cb("bad", sv.bad)
            return self._send(403, "Forbidden")
        sv.last = time.time()
        if u.path == "/":
            return self._index()
        m = re.fullmatch(r"/d/(\d+)", u.path)
        if m and int(m.group(1)) < len(sv.files):
            return self._file(int(m.group(1)))
        self._send(404, "Not found")

    def _index(self):
        sv = self.server
        rows = []
        for i, (name, path) in enumerate(sv.files):
            try:
                mb = os.path.getsize(path) / 1048576
            except OSError:
                mb = 0
            if sv.done[i] and sv.once:
                rows.append('<li class="ok">✔ %s <small>(已傳完)</small></li>' % _html.escape(name))
            else:
                rows.append('<li><a class="dl" href="/d/%d?k=%s">%s</a> <small>%.1f MB</small></li>' % (i, sv.token, _html.escape(name), mb))
        page = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>分享歌曲</title><style>
body{font-family:system-ui,sans-serif;background:#16181f;color:#eee;margin:0;padding:16px;max-width:720px;margin:auto}
h2{margin:6px 0 12px}ul{list-style:none;padding:0}li{padding:12px 4px;border-bottom:1px solid #2c3040;word-break:break-all}
a{color:#9db7ff;text-decoration:none;font-size:17px}li.ok{color:#7ddc8a}small{color:#8a90a6}
button{background:#6c63ff;color:#fff;border:0;border-radius:10px;padding:14px 18px;font-size:17px;width:100%%;margin:8px 0}
p{color:#9aa0b5;font-size:14px}
input{box-sizing:border-box;width:100%%;background:#232733;color:#eee;border:1px solid #3a3f52;border-radius:10px;padding:12px;font-size:17px;margin:4px 0}</style></head><body>
<h2>🎵 分享歌曲</h2><input id="q" type="search" placeholder="🔍 搜尋歌名…" autocomplete="off"><button id="all">全部下載 (%d 首)</button>
<p>點歌名可以一首一首下載。「全部下載」時，Chrome 可能會問要不要允許下載多個檔案，請按允許。%s</p>
<p id="none" hidden>找不到符合的歌</p><ul>%s</ul>
<script>var q=document.getElementById('q'),all=document.getElementById('all'),li=document.querySelectorAll('li');
function shown(){return Array.prototype.filter.call(document.querySelectorAll('a.dl'),function(a){return !a.parentNode.hidden;});}
q.oninput=function(){var t=q.value.trim().toLowerCase(),n=0;
for(var j=0;j<li.length;j++){var e=li[j].querySelector('a')||li[j];li[j].hidden=e.textContent.toLowerCase().indexOf(t)<0;if(!li[j].hidden)n++;}
document.getElementById('none').hidden=n>0;
all.textContent=(t?'下載搜尋到的 (':'全部下載 (')+shown().length+' 首)';};
all.onclick=function(){var a=shown(),i=0;
function nx(){if(i>=a.length)return;var x=document.createElement('a');x.href=a[i].href;x.download='';document.body.appendChild(x);x.click();x.remove();i++;setTimeout(nx,1500);}nx();};</script>
</body></html>""" % (sum(1 for d in sv.done if not (d and sv.once)), "每首歌只能下載一次。" if sv.once else "分享停止前可以重複下載。", "".join(rows))
        self._send(200, page, "text/html; charset=utf-8")

    def _file(self, i):
        sv = self.server
        name, path = sv.files[i]
        with sv.lock:                                   # 一開始就占位: 同一首同時只讓一個連線下載，傳完 (done) 就永遠不能再下載
            if sv.once and (sv.done[i] or sv.busy[i]):
                return self._send(410, "這首已經傳完了，或正在傳")
            sv.busy[i] = True
        try:
            size = os.path.getsize(path)
            f = open(path, "rb")
        except OSError:
            sv.busy[i] = False
            return self._send(404, "Not found")
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", name.encode("ascii", "ignore").decode()) or "song" + os.path.splitext(path)[1]
        sent = 0
        try:
            with f:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, urllib.parse.quote(name)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while True:
                    b = f.read(65536)
                    if not b:
                        break
                    self.wfile.write(b)
                    sent += len(b)
                    sv.last = time.time()
            self.wfile.flush()
            conn = self.connection                  # 資料交給系統不代表手機收完了: 等手機正常關閉連線才算傳完。
            conn.shutdown(socket.SHUT_WR)           # 手機中途斷掉 (連線被重設) 會丟出例外 → 算失敗；等 20 秒都沒動靜就當作成功
            conn.settimeout(20)
            try:
                while conn.recv(4096):
                    pass
            except socket.timeout:
                pass
        except Exception:
            sv.busy[i] = False
            sv.cb("fail", i)               # 手機中途斷線: 不算傳完，釋放占位，可以再掃一次重傳
            return
        if sent == size:
            sv.done[i] = True              # (busy 不放掉，傳完就鎖死)
            sv.cb("done", i)
        else:
            sv.busy[i] = False


class _ShareHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False      # Windows 上開著的話，會跟別的程式搶到同一個埠


class ShareServer:
    """臨時的檔案分享服務: 只開放勾選的那幾首、要口令、每首只能下載一次"""

    def __init__(self, files, cb, mode="lan", host="0.0.0.0"):
        if mode == "tunnel":                    # 外網網址只走本機，不需要固定埠
            self.httpd = http.server.ThreadingHTTPServer((host, 0), _ShareHandler)
        else:
            for port in SHARE_PORTS:
                try:
                    self.httpd = _ShareHTTPServer((host, port), _ShareHandler)
                    break
                except OSError:
                    if port == SHARE_PORTS[-1]:
                        raise
        self.httpd.mode = mode
        self.httpd.once = mode != "tunnel"      # 經過通道時，「傳完」只代表交給通道，朋友中途斷線要能重抓
        self.httpd.daemon_threads = True
        self.httpd.files = files
        self.httpd.done = [False] * len(files)
        self.httpd.busy = [False] * len(files)
        self.httpd.lock = threading.Lock()
        self.httpd.token = secrets.token_urlsafe(16)
        self.httpd.bad = 0
        self.httpd.last = time.time()
        self.httpd.cb = cb
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True).start()

    @property
    def token(self):
        return self.httpd.token

    def idle(self):
        return time.time() - self.httpd.last

    def stop(self):
        def run():
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()


class ShareDialog(QDialog):
    """分享到手機: 先勾選要傳的歌 → 開始傳送 → 手機掃 QR code → 一首一首下載 → 全部傳完自動關閉"""
    sig_ev = Signal(str, int)
    sig_tun = Signal(str, str)

    def __init__(self, player):
        super().__init__(player)
        self.pl = player
        self.srv = None
        self.tun = None
        self.mode = "lan"
        self.sel = []                # [(顯示名稱, 路徑)]
        self.setWindowTitle("📱 分享歌曲")
        self.resize(620, 680)
        top = QVBoxLayout(self)
        self.stack = QStackedWidget()
        top.addWidget(self.stack)

        # ---- 第 1 頁: 勾選 ----
        pg = QWidget()
        v = QVBoxLayout(pg)
        v.addWidget(QLabel("勾選要傳到手機的歌 (只會傳你勾的):"))
        self.q = QLineEdit()
        self.q.setPlaceholderText("搜尋歌名…")
        self.q.textChanged.connect(self._filter)
        v.addWidget(self.q)
        self.lst = QListWidget()
        tracks = list(player.tracks)
        order = {t[0]: i for i, t in enumerate(getattr(player, "view", []) or [])}          # 照目前清單的排序 (常聽榜等) 排
        tracks.sort(key=lambda t: order.get(t[0], 10 ** 9))
        for fid, path in tracks:
            it = QListWidgetItem(os.path.splitext(os.path.basename(path))[0])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            it.setData(Qt.UserRole, path)
            it.setData(Qt.UserRole + 1, fid)
            self.lst.addItem(it)
        self.lst.itemChanged.connect(self._recount)
        v.addWidget(self.lst, 1)
        r = QHBoxLayout()
        b = QPushButton("全選 (目前顯示的)")
        b.clicked.connect(lambda: self._set_all(True))
        r.addWidget(b)
        b = QPushButton("全不選")
        b.clicked.connect(lambda: self._set_all(False))
        r.addWidget(b)
        st = getattr(player, "stats", None)
        if st is not None:
            for txt, getter in (("只選最愛", lambda: st.favs), ("只選主打", lambda: st.picks)):
                b = QPushButton(txt)
                b.clicked.connect(lambda _=False, g=getter: self._select_fids(g()))
                r.addWidget(b)
        if os.name == "nt":
            b = QPushButton("🛡 防火牆")
            b.setToolTip("手機連不進來時按這個: 加入 / 移除 Windows 防火牆「允許手機連到分享用連接埠」的規則")
            b.clicked.connect(self._fw_menu)
            r.addWidget(b)
        r.addStretch(1)
        self.count_lbl = QLabel("已選 0 首")
        r.addWidget(self.count_lbl)
        v.addLayout(r)
        if os.name == "nt":
            self.fw_rm_cb = QCheckBox("分享結束後，自動移除防火牆規則 (結束時會再跳一次 Windows 權限視窗)")
            self.fw_rm_cb.setChecked(bool(player.cfg.get("share_fw_remove", False)))
            self.fw_rm_cb.toggled.connect(self._fw_rm_toggled)
            v.addWidget(self.fw_rm_cb)
        mr = QHBoxLayout()
        mr.addWidget(QLabel("分享方式:"))
        self.mode_box = QComboBox()
        self.mode_box.addItem("📱 手機 / 同一個 Wi-Fi", "lan")
        self.mode_box.addItem("🛡 Radmin VPN (朋友也要開著)", "radmin")
        self.mode_box.addItem("🌐 外網網址 (Cloudflare，朋友不用裝東西)", "tunnel")
        mr.addWidget(self.mode_box, 1)
        v.addLayout(mr)
        self.go_btn = QPushButton("📤 開始傳送")
        self.go_btn.setMinimumHeight(38)
        self.go_btn.setEnabled(False)
        self.go_btn.clicked.connect(self._start)
        v.addWidget(self.go_btn)
        self.stack.addWidget(pg)

        # ---- 第 2 頁: QR code ----
        pg = QWidget()
        v = QVBoxLayout(pg)
        self.qr_lbl = QLabel()
        self.qr_lbl.setAlignment(Qt.AlignCenter)
        v.addWidget(self.qr_lbl)
        self.url_lbl = QLabel("")
        self.url_lbl.setAlignment(Qt.AlignCenter)
        self.url_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.url_lbl.setWordWrap(True)
        v.addWidget(self.url_lbl)
        self.copy_btn = QPushButton("📋 複製網址")
        self.copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.url))
        v.addWidget(self.copy_btn)
        self.stat_lbl = QLabel("")
        self.stat_lbl.setStyleSheet("font-size:15px;font-weight:bold;")
        self.stat_lbl.setAlignment(Qt.AlignCenter)
        v.addWidget(self.stat_lbl)
        self.done_lst = QListWidget()
        v.addWidget(self.done_lst, 1)
        self.hint_lbl = hint = QLabel("")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9aa0b5;")
        v.addWidget(hint)
        self.stop_btn = QPushButton("⏹ 停止分享")
        self.stop_btn.setMinimumHeight(38)
        self.stop_btn.clicked.connect(lambda: self._stop("你按了停止分享"))
        v.addWidget(self.stop_btn)
        self.again_btn = QPushButton("⬅ 重新選歌")
        self.again_btn.setMinimumHeight(38)
        self.again_btn.clicked.connect(self._back)
        self.again_btn.hide()
        v.addWidget(self.again_btn)
        self.stack.addWidget(pg)

        self.sig_ev.connect(self._on_ev)
        self.tm = QTimer(self)
        self.tm.setInterval(5000)
        self.tm.timeout.connect(self._idle_check)
        self.sig_tun.connect(self._on_tun)
        self.url = ""

    # ---------- 第 1 頁 ----------
    def _filter(self, t):
        t = t.strip().lower()
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            it.setHidden(bool(t) and t not in it.text().lower())

    def _set_all(self, on):
        self.lst.blockSignals(True)
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            if not it.isHidden():
                it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.lst.blockSignals(False)
        self._recount()

    def _select_fids(self, fids):
        """只勾這些歌 (其他的取消勾選)"""
        self.lst.blockSignals(True)
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            it.setCheckState(Qt.Checked if it.data(Qt.UserRole + 1) in fids else Qt.Unchecked)
        self.lst.blockSignals(False)
        self._recount()

    def _recount(self, *_):
        n = sum(1 for i in range(self.lst.count()) if self.lst.item(i).checkState() == Qt.Checked)
        self.count_lbl.setText("已選 %d 首" % n)
        self.go_btn.setEnabled(n > 0)

    def _fw_check(self, force=False):
        """Windows 防火牆沒有規則，手機就連不進來。問使用者要不要加 (會跳 Windows 權限視窗)。回傳 False = 使用者取消這次傳送"""
        if os.name != "nt" or fw_rule_ok():
            return True
        if not force and self.pl.cfg.get("share_fw_declined"):
            return True
        box = QMessageBox(self)
        box.setWindowTitle("分享到手機")
        box.setText("要讓手機連得進來，Windows 防火牆需要加一條「允許手機連到分享用的連接埠」的規則。\n\n"
                    "按「加入」後會跳出 Windows 的系統權限視窗，請按「是」。只會加這一條，之後不會再問；"
                    "分享時還要有 QR code 裡的口令才進得來，只在你按「開始傳送」到結束之間才會開著。")
        b_add = box.addButton("加入", QMessageBox.AcceptRole)
        b_skip = box.addButton("不加入，直接傳送", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        c = box.clickedButton()
        if c is b_add:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                ok = fw_add_rule()
            finally:
                QApplication.restoreOverrideCursor()
            self.pl.cfg["share_fw_declined"] = False
            save_cfg(self.pl.cfg)
            if not ok:
                QMessageBox.warning(self, "分享到手機", "沒有加成功 (可能在權限視窗按了「否」)。\n仍然可以傳送，但手機可能連不進來；"
                                    "之後可以按選歌畫面的「🛡 防火牆」再試一次。")
            return True
        if c is b_skip:
            self.pl.cfg["share_fw_declined"] = True              # 之後不再問 (想加可以按選歌畫面的「🛡 防火牆」)
            save_cfg(self.pl.cfg)
            return True
        return False

    def _fw_rm_toggled(self, on):
        self.pl.cfg["share_fw_remove"] = bool(on)
        save_cfg(self.pl.cfg)

    def _fw_menu(self):
        ex = fw_rule_exists()
        m = QMenu(self)
        a = m.addAction("目前: " + ("已加入防火牆規則" if ex else "還沒有防火牆規則"))
        a.setEnabled(False)
        m.addSeparator()
        m.addAction("加入允許規則", self._fw_add_now).setEnabled(not ex)
        m.addAction("移除允許規則", self._fw_remove_now).setEnabled(bool(ex))
        m.exec(QCursor.pos())

    def _fw_add_now(self):
        self.pl.cfg["share_fw_declined"] = False
        self._fw_check(True)

    def _fw_remove_now(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok = fw_remove_rule()
        finally:
            QApplication.restoreOverrideCursor()
        QMessageBox.information(self, "分享到手機", "已移除防火牆規則。" if ok else "沒有移除成功 (可能在權限視窗按了「否」)，規則還在。")

    def _start(self):
        self.sel = []
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            if it.checkState() == Qt.Checked:
                p = it.data(Qt.UserRole)
                if os.path.isfile(p):
                    self.sel.append((os.path.basename(p), p))
        if not self.sel:
            return
        mode, host = self.mode_box.currentData(), "0.0.0.0"
        if mode == "radmin":
            host = radmin_ip()
            if not host:
                QMessageBox.information(self, "分享歌曲", "找不到 Radmin 的位址，請先打開 Radmin VPN 並確認是「線上」。")
                return
        elif mode == "tunnel":
            host = "127.0.0.1"
            ask = QMessageBox.question(self, "外網網址",
                                       "拿到網址的人都能下載勾選的歌，連線會經過 Cloudflare。\n"
                                       "第一次使用會下載 cloudflared.exe (幾十 MB)。\n最多開 30 分鐘。要繼續嗎？")
            if ask != QMessageBox.Yes:
                return
        if mode != "tunnel" and not self._fw_check():
            return
        self.mode = mode
        try:
            self.srv = ShareServer(self.sel, lambda kind, i: self.sig_ev.emit(kind, i), mode, host)
        except Exception as e:
            QMessageBox.warning(self, "分享到手機", "沒辦法開啟分享: %s" % e)
            return
        self.url = ""
        self.copy_btn.setEnabled(False)
        self.started = time.time()
        self.hint_lbl.setText({
            "lan": "手機要和電腦連同一個 Wi-Fi，用相機或 Chrome 掃 QR code。每首只能下載一次，全部傳完或太久沒人連會自動關閉。"
                   "Windows 防火牆跳出提示請按「允許」。",
            "radmin": "朋友要開著 Radmin VPN，而且跟你在同一個網路裡，把網址貼給他。每首只能下載一次，全部傳完會自動關閉。"
                      "Windows 防火牆跳出提示請按「允許」。",
            "tunnel": "把完整網址貼給朋友 (只給他本人)。下載完之前不要關這個視窗。朋友下載好了就按「停止分享」；最多開 30 分鐘。"}[mode])
        if mode == "tunnel":
            self.qr_lbl.clear()
            self.url_lbl.setText("正在建立外網網址並確認可以連線，大約要 10 秒到 1 分鐘，請稍候…")
            self.tun = Tunnel(self.srv.port, self.sig_tun.emit)
        else:
            ip = host if mode == "radmin" else lan_ip()
            if ip == "127.0.0.1":
                self.qr_lbl.clear()
                self.url_lbl.setText("抓不到區域網路位址，請確認電腦有連上 Wi-Fi 或網路")
            else:
                self._show_url("http://%s:%d/?k=%s" % (ip, self.srv.port, self.srv.token))
        self.done_lst.clear()
        for name, _ in self.sel:
            self.done_lst.addItem("　" + name)
        self._update_stat()
        self.stop_btn.show()
        self.again_btn.hide()
        self.stack.setCurrentIndex(1)
        self.tm.start()

    # ---------- 第 2 頁 ----------
    def _show_url(self, url):
        self.url = url
        try:
            self.qr_lbl.setPixmap(qr_pixmap(url, 7))
        except Exception as e:
            self.qr_lbl.setText("(QR code 產生不出來: %s)\n請複製下面的網址" % e)
        self.url_lbl.setText(url)
        self.copy_btn.setEnabled(True)

    def _on_tun(self, kind, text):
        if not self.srv or self.mode != "tunnel":
            return
        if kind == "url":
            self._show_url("%s/?k=%s" % (text, self.srv.token))
        else:
            self._stop("外網分享失敗: " + text)

    def _update_stat(self, extra=""):
        n = sum(self.srv.httpd.done) if self.srv else getattr(self, "_last_n", 0)
        self._last_n = n
        self.stat_lbl.setText("已傳 %d / %d 首%s" % (n, len(self.sel), ("　" + extra) if extra else ""))

    def _on_ev(self, kind, i):
        if not self.srv:
            return
        if kind == "done":
            self.done_lst.item(i).setText("✔ " + self.sel[i][0])
            self._update_stat()
            if self.srv.httpd.once and all(self.srv.httpd.done):
                QTimer.singleShot(1500, lambda: self._stop("全部傳完了，分享已自動關閉", True))
        elif kind == "fail":
            self._update_stat("(有一首中途斷線，可以重新掃 QR code 再傳)")
        elif kind == "bad" and i >= SHARE_MAX_BAD:
            self._stop("有人用錯誤的口令連太多次，為了安全已自動關閉")

    def _idle_check(self):
        if self.srv and self.mode == "tunnel" and time.time() - self.started > TUNNEL_MAX_S:
            self._stop("已經開了 30 分鐘，自動關閉")
        elif self.srv and self.srv.idle() > SHARE_IDLE_S:
            self._stop("太久沒有人連進來，已自動關閉")

    def _stop(self, why, ok=False):
        if not self.srv:
            return
        self._update_stat()
        if self.tun:
            self.tun.stop()
            self.tun = None
        self.srv.stop()
        self.srv = None
        self.copy_btn.setEnabled(False)
        self.tm.stop()
        fw_note = self._fw_cleanup()
        self.qr_lbl.clear()
        self.qr_lbl.setText("✅ 分享已結束" if ok else "⛔ 分享已結束")
        self.qr_lbl.setStyleSheet("font-size:22px;font-weight:bold;")
        self.url_lbl.setText(why + "。網址和 QR code 已經失效。" + fw_note)
        self.stop_btn.hide()
        self.again_btn.show()

    def _fw_cleanup(self):
        """有勾「分享結束後自動移除防火牆規則」就把規則刪掉。回傳要顯示給使用者的一句話"""
        if os.name != "nt" or not self.pl.cfg.get("share_fw_remove") or fw_rule_exists() is not True:
            return ""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok = fw_remove_rule()
        finally:
            QApplication.restoreOverrideCursor()
        return "　防火牆規則已移除。" if ok else "　防火牆規則沒有移除成功 (權限視窗按了「否」)，規則還在，可以按選歌畫面的「🛡 防火牆」再移除。"

    def _back(self):
        self.qr_lbl.setStyleSheet("")
        self.stack.setCurrentIndex(0)

    def _shutdown(self):
        if self.tun:
            self.tun.stop()
            self.tun = None
        if self.srv:
            self.srv.stop()
            self.srv = None
            self._fw_cleanup()                  # 分享到一半直接關視窗，也一樣照勾選處理
        self.tm.stop()

    def reject(self):              # 按 Esc 也要關掉分享，不能讓它偷偷開著
        self._shutdown()
        super().reject()

    def closeEvent(self, e):
        self._shutdown()
        super().closeEvent(e)


# ====================== 傳給朋友 (口令配對 + 端對端加密，用 magic-wormhole) ======================
# 流程: 傳的人產生口令 → 朋友輸入口令 → 兩邊建立加密通道 → 傳的人把「歌單 (只有歌名和大小)」傳過去
#       → 朋友自己搜尋、挑歌 → 傳的人看到「朋友要這 N 首」按同意 → 才開始一首一首傳 (每首都檢查雜湊值)。
# 配對要靠一台公開的中繼伺服器 (magic-wormhole 社群架設的)，它只幫忙配對，看不到內容。
import hashlib, uuid
os.environ.setdefault("AUTOBAHN_USE_NVX", "0")       # autobahn 的加速模組 (NVX) 要在執行時讀 C 原始碼，打包成 EXE 後會找不到檔案而出錯；不用它只會稍微慢一點點

FRIEND_APPID = "truckplayer.local/friend-songs/v1"
FRIEND_RENDEZVOUS = "ws://relay.magic-wormhole.io:4000/v1"
FRIEND_TRANSIT_RELAY = "tcp:transit.magic-wormhole.io:4001"
FRIEND_MAX_FILES = 50                      # 一次最多幾首
FRIEND_MAX_BYTES = 500 * 1024 * 1024       # 一次最多多大
FRIEND_CODE_WORDS = 4                      # 口令幾個字 (猜錯一次這次配對就作廢，4 個字已經非常安全)
FRIEND_WAIT_S = 600                        # 傳的人等朋友連上來最久幾秒
FRIEND_PICK_S = 1800                       # 等朋友挑歌 / 等你按同意最久幾秒
FRIEND_PAIR_S = 120                        # 輸入口令之後，配對 + 建立加密通道最久幾秒 (超過就放棄)
FRIEND_CATALOG_PART = 400                  # 歌單每個封包放幾首

_FRIEND_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}
_friend_rx = {"reactor": None}
_friend_rx_lock = threading.Lock()


def friend_available():
    try:
        import wormhole, twisted                      # noqa
        from wormhole.transit import TransitSender    # noqa
        return True
    except Exception:
        return False


def _friend_fix_tls():
    """打包成 EXE 後 Twisted 掃不到自己的外掛，wss:// 會出現 Unknown endpoint type: 'tls'，這裡手動補上"""
    from twisted.internet import endpoints
    from twisted.internet.interfaces import IStreamClientEndpointStringParserWithReactor as iface
    original = endpoints.getPlugins

    def get_plugins(interface, *args, **kwargs):
        yield from original(interface, *args, **kwargs)
        if interface is iface:
            yield endpoints._TLSClientEndpointParser()

    endpoints.getPlugins = get_plugins


def friend_reactor():
    """Twisted 的事件迴圈 (magic-wormhole 靠它運作)，放在自己的背景執行緒跑，跟介面互不干擾"""
    with _friend_rx_lock:
        if _friend_rx["reactor"] is None:
            from twisted.internet import reactor
            _friend_fix_tls()
            threading.Thread(target=reactor.run, kwargs={"installSignalHandlers": False}, daemon=True, name="friend-reactor").start()
            _friend_rx["reactor"] = reactor
        return _friend_rx["reactor"]


def friend_safe_name(name):
    """朋友傳來的檔名一律當成不可信: 只留檔名 (不准有路徑)、拿掉不合法字元、副檔名必須是音樂。不合格回傳 None"""
    name = os.path.basename(str(name).replace("\\", "/"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    if ext.lower() not in EXTS:
        return None
    stem = stem.strip(" .") or "歌曲"
    if stem.split(".")[0].upper() in _FRIEND_RESERVED:
        stem = "_" + stem
    return stem[:120] + ext.lower()


def friend_unique_path(folder, name):
    p = os.path.join(folder, name)
    stem, ext = os.path.splitext(name)
    n = 2
    while os.path.exists(p):                       # 不覆蓋已經有的檔案
        p = os.path.join(folder, "%s (%d)%s" % (stem, n, ext))
        n += 1
    return p


def friend_err_text(e):
    n = type(e).__name__
    s = str(e)
    if n == "WrongPasswordError":
        return "口令不對。為了安全，這次配對已經作廢，請傳的人重新產生一組新口令。"
    if n in ("LonelyError",):
        return "沒有等到對方，已經中斷。"
    if n in ("ServerConnectionError", "ConnectionRefusedError", "DNSLookupError") or "ConnectError" in n or "Connection" in n and "refused" in s.lower():
        return "連不上配對伺服器 (請確認網路，或是這個免費服務暫時掛了)。"
    if n == "FriendError":
        return s
    if "stop producing" in s or n in ("ConnectionClosed", "ConnectionDone", "ConnectionLost"):
        return "對方中途取消或斷線了。"
    if n in ("BadHandshake", "TransitError", "ConnectionClosed", "ConnectionDone", "ConnectionLost"):
        return "加密通道中斷了 (對方關掉、網路斷線，或雙方連不到彼此)。"
    return "%s: %s" % (n, s) if s else n


class FriendError(Exception):
    pass


def _jb(d):
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class FriendSession:
    """一次傳送。notify(事件, **內容) 會在背景執行緒被呼叫 (介面要自己轉回主執行緒)。
    傳的人: start_send(items) → 事件 code / status / request (等你按同意) / progress / done / error
    收的人: start_receive(code, folder) → 事件 status / catalog (歌單來了，請挑歌) / progress / done / error"""

    def __init__(self, notify, rendezvous=None, relay=None, max_files=FRIEND_MAX_FILES, max_bytes=FRIEND_MAX_BYTES,
                 wait_s=FRIEND_WAIT_S, pick_s=FRIEND_PICK_S, pair_s=FRIEND_PAIR_S):
        self.notify = notify
        self.rendezvous = rendezvous or FRIEND_RENDEZVOUS
        self.relay = relay or FRIEND_TRANSIT_RELAY
        self.max_files, self.max_bytes, self.wait_s, self.pick_s, self.pair_s = max_files, max_bytes, wait_s, pick_s, pair_s
        self.reactor = friend_reactor()
        self._w = None
        self._conn = None
        self._finished = False
        self._waiter = None
        self._timers = []
        self._partial = None

    # ---------------- 介面呼叫的 (任何執行緒都可以) ----------------
    def start_send(self, items):
        """items: [(顯示檔名, 完整路徑), ...]"""
        self.reactor.callFromThread(self._launch, lambda: self._send_main(list(items)))

    def start_receive(self, code, folder):
        self.reactor.callFromThread(self._launch, lambda: self._recv_main(code.strip(), folder))

    def approve(self, ok):
        self.reactor.callFromThread(self._resolve, bool(ok))

    def choose(self, ids):
        self.reactor.callFromThread(self._resolve, list(ids) if ids else None)

    def cancel(self, why="已取消"):
        self.reactor.callFromThread(self._abort, why, False)

    # ---------------- 內部 ----------------
    def _say(self, event, **kw):
        try:
            self.notify(event, **kw)
        except Exception:
            pass

    def _launch(self, make):
        from twisted.internet import defer
        defer.ensureDeferred(make()).addErrback(self._on_fail)

    def _on_fail(self, f):
        if not self._finished:
            LOG.info("傳給朋友失敗: %r", f.value)
            self._abort(friend_err_text(f.value), True)

    def _cancel_timers(self):
        for t in self._timers:
            try:
                if t.active():
                    t.cancel()
            except Exception:
                pass
        self._timers = []

    def _close_all(self):
        self._cancel_timers()
        try:
            if self._conn:
                self._conn.close()
        except Exception:
            pass
        w, self._w = self._w, None
        if w:
            try:
                w.close().addErrback(lambda f: None)
            except Exception:
                pass
        if self._partial:
            try:
                os.remove(self._partial)
            except OSError:
                pass
            self._partial = None

    def _abort(self, why, is_error):
        if self._finished:
            return
        self._finished = True
        d, self._waiter = self._waiter, None
        self._close_all()
        if d is not None and not d.called:
            d.errback(FriendError(why))
        self._say("error" if is_error else "cancelled", text=why)

    def _finish_ok(self, **kw):
        if self._finished:
            return
        self._finished = True
        self._close_all()
        self._say("done", **kw)

    def _resolve(self, value):
        d, self._waiter = self._waiter, None
        if d is not None and not d.called:
            d.callback(value)

    def _wait_user(self, seconds, why):
        from twisted.internet import defer
        d = defer.Deferred()
        self._waiter = d
        self._timers.append(self.reactor.callLater(seconds, lambda: d.errback(FriendError(why)) if not d.called else None))
        return d

    async def _recv_json(self, maxlen=1 << 20):
        rec = await self._conn.receive_record()
        if not rec or rec[:1] != b"J" or len(rec) > maxlen:
            raise FriendError("對方傳來不認得的資料，已中斷")
        try:
            return json.loads(rec[1:].decode("utf-8"))
        except Exception:
            raise FriendError("對方傳來不認得的資料，已中斷")

    def _send_json(self, d):
        self._conn.send_record(b"J" + _jb(d))

    async def _open_channel(self, w, transit_cls, hints_from_peer_first):
        """雙方各自把「怎麼連到我」的資訊透過配對通道交換，然後建立加密的直接連線 (連不到時走中繼)"""
        t = transit_cls(self.relay, reactor=self.reactor)
        t.set_transit_key(w.derive_key(FRIEND_APPID + "/transit-key", t.TRANSIT_KEY_LENGTH))
        if hints_from_peer_first:
            peer = json.loads(await w.get_message())
            t.add_connection_hints(peer.get("transit", {}).get("hints-v1", []))
        mine = {"transit": {"abilities-v1": t.get_connection_abilities(), "hints-v1": await t.get_connection_hints()}}
        w.send_message(_jb(mine))
        if not hints_from_peer_first:
            peer = json.loads(await w.get_message())
            t.add_connection_hints(peer.get("transit", {}).get("hints-v1", []))
        self._conn = await t.connect()
        w.close().addErrback(lambda f: None)
        self._w = None

    # ---------------- 傳的人 ----------------
    async def _send_main(self, items):
        import wormhole
        from wormhole.transit import TransitSender
        from twisted.protocols import basic
        table = {}
        for name, path in items:
            try:
                table[len(table)] = (name, path, os.path.getsize(path))
            except OSError:
                continue
        if not table:
            raise FriendError("沒有可以傳的歌")
        w = self._w = wormhole.create(FRIEND_APPID, self.rendezvous, self.reactor)
        w.allocate_code(FRIEND_CODE_WORDS)
        code = await w.get_code()
        self._timers.append(self.reactor.callLater(self.wait_s, self._abort, "等太久沒有人連上來，口令已失效", True))
        self._say("code", code=code)
        await w.get_verifier()                                      # 朋友輸入正確口令之後才會通過 (口令錯就丟 WrongPasswordError，整次作廢)
        self._cancel_timers()
        self._timers.append(self.reactor.callLater(self.pair_s, self._abort, "建立加密通道逾時 (雙方可能連不到彼此)", True))
        self._say("status", text="朋友已連上，正在建立加密通道…")
        await self._open_channel(w, TransitSender, False)
        self._cancel_timers()
        self._say("status", text="加密通道建立好了 (%s)，正在把歌單傳給朋友…" % self._conn.describe())

        self._send_json({"t": "hello", "app": "truckplayer", "v": 1, "max_files": self.max_files, "max_bytes": self.max_bytes})
        rows = [[i, n, s] for i, (n, _p, s) in table.items()]
        parts = [rows[i:i + FRIEND_CATALOG_PART] for i in range(0, len(rows), FRIEND_CATALOG_PART)] or [[]]
        for k, part in enumerate(parts):
            self._send_json({"t": "catalog", "last": k == len(parts) - 1, "items": part})
        self._say("status", text="已經把歌單傳給朋友 (%d 首)，等他挑歌…" % len(table))

        self._timers.append(self.reactor.callLater(self.pick_s, self._abort, "等朋友挑歌等太久，已中斷", True))
        sel = await self._recv_json()
        self._cancel_timers()
        if sel.get("t") == "bye":
            raise FriendError("朋友沒有挑歌，結束了")
        ids = sel.get("ids")
        if sel.get("t") != "select" or not isinstance(ids, list) or not all(isinstance(i, int) for i in ids) \
                or len(set(ids)) != len(ids) or any(i not in table for i in ids) or not ids:
            self._send_json({"t": "denied", "why": "挑歌的內容不正確"})
            raise FriendError("朋友傳來的挑歌內容不正確，已拒絕")
        total = sum(table[i][2] for i in ids)
        if len(ids) > self.max_files or total > self.max_bytes:
            self._send_json({"t": "denied", "why": "超過一次可以傳的上限 (%d 首 / %d MB)" % (self.max_files, self.max_bytes // 1048576)})
            raise FriendError("朋友挑的歌超過上限 (%d 首，%.0f MB)，已拒絕" % (len(ids), total / 1048576))
        self._say("request", count=len(ids), bytes=total, names=[table[i][0] for i in ids[:8]])
        if not await self._wait_user(self.pick_s, "等你按同意等太久，已中斷"):
            self._send_json({"t": "denied", "why": ""})
            raise FriendError("你拒絕了這次傳送")
        self._send_json({"t": "approved", "count": len(ids), "bytes": total})

        done_bytes = 0
        for n, fid in enumerate(ids, 1):
            name, path, _ = table[fid]
            try:
                f = open(path, "rb")
                size = os.fstat(f.fileno()).st_size
            except OSError:
                raise FriendError("讀不到檔案: %s" % name)
            with f:
                self._send_json({"t": "file", "id": fid, "name": name, "size": size})
                h = hashlib.sha256()

                def tf(data, h=h):
                    nonlocal done_bytes
                    h.update(data)
                    done_bytes += len(data)
                    self._say("progress", index=n, total=len(ids), name=name, done=done_bytes, all=total)
                    return b"D" + data
                if size:
                    await basic.FileSender().beginFileTransfer(f, self._conn, transform=tf)
                self._send_json({"t": "end", "id": fid, "sha256": h.hexdigest()})
            ack = await self._recv_json()
            if ack.get("t") != "ok" or ack.get("id") != fid:
                raise FriendError("朋友那邊收「%s」失敗: %s" % (name, ack.get("why", "未知原因")))
        self._send_json({"t": "done"})
        try:
            await self._recv_json()
        except Exception:
            pass
        self._finish_ok(count=len(ids), bytes=total)

    # ---------------- 收的人 ----------------
    async def _recv_main(self, code, folder):
        import wormhole
        from wormhole.transit import TransitReceiver
        os.makedirs(folder, exist_ok=True)
        w = self._w = wormhole.create(FRIEND_APPID, self.rendezvous, self.reactor)
        w.set_code(code)
        self._timers.append(self.reactor.callLater(self.pair_s, self._abort, "配對逾時 (口令可能已經被用過、過期，或對方已經離開)", True))
        self._say("status", text="正在用口令配對…")
        await w.get_verifier()
        self._say("status", text="配對成功，正在建立加密通道…")
        await self._open_channel(w, TransitReceiver, True)
        self._cancel_timers()
        hello = await self._recv_json()
        if hello.get("t") != "hello" or hello.get("app") != "truckplayer" or hello.get("v") != 1:
            raise FriendError("對方不是同一種播放器，或版本不相容")
        max_files = min(int(hello.get("max_files", self.max_files)), self.max_files)
        max_bytes = min(int(hello.get("max_bytes", self.max_bytes)), self.max_bytes)
        items = []
        while True:
            part = await self._recv_json()
            if part.get("t") != "catalog" or not isinstance(part.get("items"), list):
                raise FriendError("歌單格式不正確")
            for row in part["items"]:
                if isinstance(row, list) and len(row) == 3 and isinstance(row[0], int) and isinstance(row[2], int) and row[2] >= 0:
                    safe = friend_safe_name(row[1])
                    if safe:                                                   # 不是音樂檔的一律不顯示
                        items.append((row[0], safe, row[2]))
            if len(items) > 200000:
                raise FriendError("歌單太大")
            if part.get("last"):
                break
        self._say("catalog", items=items, max_files=max_files, max_bytes=max_bytes)
        ids = await self._wait_user(self.pick_s, "等你挑歌等太久，已中斷")
        if not ids:
            self._send_json({"t": "bye"})
            raise FriendError("你沒有挑歌，結束了")
        known = {i: (n, s) for i, n, s in items}
        total = sum(known[i][1] for i in ids if i in known)
        if len(ids) > max_files or total > max_bytes or any(i not in known for i in ids):
            raise FriendError("挑的歌超過上限 (最多 %d 首 / %d MB)" % (max_files, max_bytes // 1048576))
        if shutil.disk_usage(folder).free < total + 100 * 1048576:
            raise FriendError("硬碟空間不夠 (需要約 %.0f MB)" % (total / 1048576))
        self._send_json({"t": "select", "ids": list(ids)})
        self._say("status", text="已經告訴對方你挑了 %d 首，等他按同意…" % len(ids))
        reply = await self._recv_json()
        if reply.get("t") == "denied":
            why = str(reply.get("why", ""))[:80]
            raise FriendError("對方沒有同意傳送" + ("：" + why if why else ""))
        if reply.get("t") != "approved":
            raise FriendError("對方的回覆不正確")
        got, got_bytes, saved = 0, 0, []
        wanted = set(ids)
        while True:
            head = await self._recv_json()
            if head.get("t") == "done":
                break
            if head.get("t") != "file" or head.get("id") not in known or not isinstance(head.get("size"), int):
                raise FriendError("收到不在清單上的檔案，已中斷")
            fid, size = head["id"], head["size"]
            name = known[fid][0]
            if fid not in wanted or size != known[fid][1]:                      # 只收「你挑的、而且大小跟歌單一樣」的檔案
                raise FriendError("對方傳來的檔案和你挑的不一致，已中斷")
            wanted.discard(fid)
            part_path = os.path.join(folder, ".friend-%s.part" % uuid.uuid4().hex[:10])
            self._partial = part_path
            h = hashlib.sha256()
            recvd = 0
            with open(part_path, "wb") as out:
                while recvd < size:
                    rec = await self._conn.receive_record()
                    if not rec or rec[:1] != b"D" or len(rec) - 1 > 1 << 20 or recvd + len(rec) - 1 > size:
                        raise FriendError("收到的資料不正確，已中斷")
                    out.write(rec[1:])
                    h.update(rec[1:])
                    recvd += len(rec) - 1
                    got_bytes += len(rec) - 1
                    self._say("progress", index=got + 1, total=len(ids), name=name, done=got_bytes, all=total)
            end = await self._recv_json()
            if end.get("t") != "end" or end.get("sha256") != h.hexdigest():
                self._send_json({"t": "fail", "id": fid, "why": "檢查碼不符"})
                raise FriendError("「%s」收到的內容有誤 (檢查碼不符)，已中斷" % name)
            final = friend_unique_path(folder, name)
            os.replace(part_path, final)
            self._partial = None
            saved.append(final)
            got += 1
            self._send_json({"t": "ok", "id": fid})
        self._send_json({"t": "bye"})
        self._finish_ok(count=got, bytes=got_bytes, folder=folder, files=saved)


from PySide6.QtWidgets import QTabWidget, QProgressBar


def _mb(n):
    return "%.1f MB" % (n / 1048576)


class FriendDialog(QDialog):
    """傳歌給朋友 / 接收朋友的歌。兩邊都用同一個視窗: 一頁是「我要傳」，一頁是「我要收」"""
    sig = Signal(str, dict)

    def __init__(self, player):
        super().__init__(player)
        self.pl = player
        self.setWindowTitle("👥 傳歌給朋友")
        self.resize(640, 700)
        self.s_sess = None           # 傳的人的 FriendSession
        self.r_sess = None           # 收的人的 FriendSession
        self.max_files, self.max_bytes = FRIEND_MAX_FILES, FRIEND_MAX_BYTES
        self.sig.connect(self._on_event)
        v = QVBoxLayout(self)
        tabs = QTabWidget()
        v.addWidget(tabs)
        tabs.addTab(self._build_send(), "📤 我要傳給朋友")
        tabs.addTab(self._build_recv(), "📥 我要接收")
        note = QLabel("全程加密。配對要靠 magic-wormhole 社群提供的免費中繼伺服器 (它只幫忙配對，看不到內容；服務不保證一直都在)。"
                      "每次最多 %d 首 / %d MB。只傳給你認識的朋友，並注意歌曲的版權。" % (FRIEND_MAX_FILES, FRIEND_MAX_BYTES // 1048576))
        note.setWordWrap(True)
        note.setStyleSheet("color:#9aa0b5;")
        v.addWidget(note)

    # ===================== 傳的人 =====================
    def _build_send(self):
        w = QWidget()
        v = QVBoxLayout(w)
        r = QHBoxLayout()
        r.addWidget(QLabel("提供給朋友挑的歌:"))
        self.s_scope = QComboBox()
        tr = list(self.pl.tracks)
        st = self.pl.stats
        self._scopes = [("全部歌曲", tr), ("⭐ 最愛", [t for t in tr if t[0] in st.favs]),
                        ("🔥 主打", [t for t in tr if t[0] in st.picks]), ("目前清單顯示的", list(getattr(self.pl, "view", []) or []))]
        for name, lst in self._scopes:
            self.s_scope.addItem("%s (%d 首)" % (name, len(lst)))
        self.s_scope.setCurrentIndex(min(int(self.pl.cfg.get("friend_scope", 0)), len(self._scopes) - 1))
        r.addWidget(self.s_scope, 1)
        v.addLayout(r)
        self.s_go = QPushButton("📤 開始分享 (產生口令)")
        self.s_go.setMinimumHeight(38)
        self.s_go.clicked.connect(self._s_start)
        v.addWidget(self.s_go)
        self.s_code = QLineEdit("")
        self.s_code.setReadOnly(True)
        self.s_code.setPlaceholderText("按「開始分享」之後，這裡會出現口令")
        f = QFont(self.s_code.font())
        f.setPointSize(15)
        self.s_code.setFont(f)
        rr = QHBoxLayout()
        rr.addWidget(self.s_code, 1)
        self.s_copy = QPushButton("複製")
        self.s_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.s_code.text()))
        rr.addWidget(self.s_copy)
        v.addLayout(rr)
        hint = QLabel("把口令貼給朋友 (只給他一個人)。口令只能用一次，%d 分鐘內有效。朋友輸入後，會看到你的歌單 (只有歌名和大小)，"
                      "自己搜尋、挑歌，你按「同意」才會開始傳。" % (FRIEND_WAIT_S // 60))
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9aa0b5;")
        v.addWidget(hint)
        self.s_stat = QLabel("")
        self.s_stat.setWordWrap(True)
        self.s_stat.setStyleSheet("font-size:14px;font-weight:bold;")
        v.addWidget(self.s_stat)
        self.s_box = QWidget()                                      # 朋友挑好歌之後，等你按同意
        bl = QVBoxLayout(self.s_box)
        self.s_req = QLabel("")
        self.s_req.setWordWrap(True)
        bl.addWidget(self.s_req)
        rb = QHBoxLayout()
        b = QPushButton("✅ 同意傳送")
        b.setMinimumHeight(36)
        b.clicked.connect(lambda: self._s_answer(True))
        rb.addWidget(b)
        b = QPushButton("❌ 拒絕")
        b.setMinimumHeight(36)
        b.clicked.connect(lambda: self._s_answer(False))
        rb.addWidget(b)
        bl.addLayout(rb)
        self.s_box.hide()
        v.addWidget(self.s_box)
        self.s_bar = QProgressBar()
        self.s_bar.hide()
        v.addWidget(self.s_bar)
        v.addStretch(1)
        self.s_stop = QPushButton("⏹ 取消這次分享")
        self.s_stop.clicked.connect(lambda: self.s_sess and self.s_sess.cancel("你取消了分享"))
        self.s_stop.hide()
        v.addWidget(self.s_stop)
        return w

    def _s_start(self):
        idx = self.s_scope.currentIndex()
        lst = self._scopes[idx][1]
        items = [(os.path.basename(p), p) for _f, p in lst if os.path.isfile(p)]
        if not items:
            QMessageBox.information(self, "傳歌給朋友", "這個範圍裡沒有歌，請換一個範圍。")
            return
        self.pl.cfg["friend_scope"] = idx
        save_cfg(self.pl.cfg)
        self.s_go.setEnabled(False)
        self.s_scope.setEnabled(False)
        self.s_code.setText("")
        self.s_stat.setText("正在向配對伺服器要口令…")
        self.s_stop.show()
        self.s_sess = FriendSession(lambda ev, **kw: self.sig.emit("s:" + ev, kw), rendezvous=self.pl.cfg.get("friend_rendezvous") or None,
                                    relay=self.pl.cfg.get("friend_relay") or None)
        self.s_sess.start_send(items)

    def _s_answer(self, ok):
        self.s_box.hide()
        if self.s_sess:
            self.s_sess.approve(ok)

    def _s_reset(self, text):
        self.s_stat.setText(text)
        self.s_box.hide()
        self.s_bar.hide()
        self.s_stop.hide()
        self.s_go.setEnabled(True)
        self.s_scope.setEnabled(True)
        self.s_code.setText("")
        self.s_sess = None

    # ===================== 收的人 =====================
    def _build_recv(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("朋友給你的口令:"))
        self.r_code = QLineEdit("")
        self.r_code.setPlaceholderText("貼上口令，例如 7-crossover-clockwork-…")
        f = QFont(self.r_code.font())
        f.setPointSize(13)
        self.r_code.setFont(f)
        v.addWidget(self.r_code)
        v.addWidget(QLabel("收到的歌放在:"))
        rr = QHBoxLayout()
        self.r_dir = QLineEdit(self.pl.cfg.get("friend_dest") or os.path.join(os.path.expanduser("~"), "Music", "朋友傳來的歌"))
        rr.addWidget(self.r_dir, 1)
        b = QPushButton("選擇…")
        b.clicked.connect(self._r_pick_dir)
        rr.addWidget(b)
        v.addLayout(rr)
        self.r_go = QPushButton("🔗 連線")
        self.r_go.setMinimumHeight(38)
        self.r_go.clicked.connect(self._r_start)
        v.addWidget(self.r_go)
        self.r_stat = QLabel("")
        self.r_stat.setWordWrap(True)
        self.r_stat.setStyleSheet("font-size:14px;font-weight:bold;")
        v.addWidget(self.r_stat)
        self.r_pick = QWidget()                                    # 歌單來了之後: 搜尋 + 挑歌
        pl = QVBoxLayout(self.r_pick)
        pl.setContentsMargins(0, 0, 0, 0)
        self.r_search = QLineEdit("")
        self.r_search.setPlaceholderText("🔍 搜尋歌名…")
        self.r_search.textChanged.connect(self._r_filter)
        pl.addWidget(self.r_search)
        self.r_list = QListWidget()
        self.r_list.itemChanged.connect(self._r_recount)
        pl.addWidget(self.r_list, 1)
        rb = QHBoxLayout()
        b = QPushButton("全選 (目前搜尋到的)")
        b.clicked.connect(lambda: self._r_set_all(True))
        rb.addWidget(b)
        b = QPushButton("全不選")
        b.clicked.connect(lambda: self._r_set_all(False))
        rb.addWidget(b)
        rb.addStretch(1)
        self.r_count = QLabel("")
        rb.addWidget(self.r_count)
        pl.addLayout(rb)
        self.r_ask = QPushButton("📥 向朋友要這些歌")
        self.r_ask.setMinimumHeight(38)
        self.r_ask.clicked.connect(self._r_request)
        pl.addWidget(self.r_ask)
        self.r_pick.hide()
        v.addWidget(self.r_pick, 1)
        self.r_bar = QProgressBar()
        self.r_bar.hide()
        v.addWidget(self.r_bar)
        v.addStretch(0)
        rb2 = QHBoxLayout()
        self.r_open = QPushButton("📂 打開資料夾")
        self.r_open.clicked.connect(self._r_open_folder)
        self.r_open.hide()
        rb2.addWidget(self.r_open)
        self.r_stop = QPushButton("⏹ 取消")
        self.r_stop.clicked.connect(lambda: self.r_sess and self.r_sess.cancel("你取消了"))
        self.r_stop.hide()
        rb2.addWidget(self.r_stop)
        v.addLayout(rb2)
        self._r_folder = ""
        return w

    def _r_pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "選擇收歌的資料夾", self.r_dir.text())
        if d:
            self.r_dir.setText(d)

    def _r_start(self):
        code = self.r_code.text().strip()
        folder = self.r_dir.text().strip()
        if not re.fullmatch(r"\d+(-[A-Za-z]+)+", code):
            QMessageBox.information(self, "傳歌給朋友", "口令的格式不對。請把朋友給的口令整串貼上 (像 7-crossover-clockwork-…)。")
            return
        if not folder:
            return
        self.pl.cfg["friend_dest"] = folder
        save_cfg(self.pl.cfg)
        self.r_go.setEnabled(False)
        self.r_code.setEnabled(False)
        self.r_open.hide()
        self.r_pick.hide()
        self.r_bar.hide()
        self.r_stop.show()
        self.r_stat.setText("正在連線…")
        self._r_folder = folder
        self.r_sess = FriendSession(lambda ev, **kw: self.sig.emit("r:" + ev, kw), rendezvous=self.pl.cfg.get("friend_rendezvous") or None,
                                    relay=self.pl.cfg.get("friend_relay") or None)
        self.r_sess.start_receive(code, folder)

    def _r_filter(self, t):
        t = t.strip().lower()
        for i in range(self.r_list.count()):
            it = self.r_list.item(i)
            it.setHidden(bool(t) and t not in it.text().lower())

    def _r_set_all(self, on):
        self.r_list.blockSignals(True)
        for i in range(self.r_list.count()):
            it = self.r_list.item(i)
            if not it.isHidden():
                it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.r_list.blockSignals(False)
        self._r_recount()

    def _r_selected(self):
        return [self.r_list.item(i) for i in range(self.r_list.count()) if self.r_list.item(i).checkState() == Qt.Checked]

    def _r_recount(self, *_):
        sel = self._r_selected()
        n, total = len(sel), sum(it.data(Qt.UserRole + 1) for it in sel)
        over = n > self.max_files or total > self.max_bytes
        self.r_count.setText("已選 %d 首，約 %s　(上限 %d 首 / %d MB)" % (n, _mb(total), self.max_files, self.max_bytes // 1048576))
        self.r_count.setStyleSheet("color:#ff6b6b;font-weight:bold;" if over else "")
        self.r_ask.setEnabled(n > 0 and not over)

    def _r_request(self):
        sel = self._r_selected()
        if not sel or not self.r_sess:
            return
        self.r_pick.hide()
        self.r_stat.setText("已經告訴朋友你挑了 %d 首，等他按同意…" % len(sel))
        self.r_sess.choose([it.data(Qt.UserRole) for it in sel])

    def _r_open_folder(self):
        try:
            if hasattr(os, "startfile"):
                os.startfile(self._r_folder)
        except Exception:
            pass

    def _r_reset(self, text):
        self.r_stat.setText(text)
        self.r_pick.hide()
        self.r_bar.hide()
        self.r_stop.hide()
        self.r_go.setEnabled(True)
        self.r_code.setEnabled(True)
        self.r_sess = None

    # ===================== 引擎事件 (從背景執行緒轉回主執行緒) =====================
    def _on_event(self, name, kw):
        side, ev = name.split(":", 1)
        if side == "s":
            if ev == "code":
                self.s_code.setText(kw["code"])
                self.s_stat.setText("口令好了，貼給朋友。等他連上來…")
            elif ev == "status":
                self.s_stat.setText(kw["text"])
            elif ev == "request":
                names = "、".join(os.path.basename(n) for n in kw["names"])
                self.s_req.setText("朋友挑了 %d 首，約 %s：\n%s%s\n\n要傳給他嗎？" % (kw["count"], _mb(kw["bytes"]), names, "…" if kw["count"] > len(kw["names"]) else ""))
                self.s_box.show()
                self.s_stat.setText("朋友挑好歌了，請你確認。")
                self.activateWindow()
            elif ev == "progress":
                self.s_bar.show()
                self.s_bar.setMaximum(max(1, kw["all"]))
                self.s_bar.setValue(kw["done"])
                self.s_stat.setText("傳送中 %d / %d：%s" % (kw["index"], kw["total"], kw["name"]))
            elif ev == "done":
                self._s_reset("✅ 傳完了：%d 首，%s。口令已經失效。" % (kw["count"], _mb(kw["bytes"])))
            elif ev in ("error", "cancelled"):
                self._s_reset(("⛔ " if ev == "error" else "") + kw["text"])
        else:
            if ev == "status":
                self.r_stat.setText(kw["text"])
            elif ev == "catalog":
                self.max_files, self.max_bytes = kw["max_files"], kw["max_bytes"]
                self.r_list.blockSignals(True)
                self.r_list.clear()
                for i, name, size in sorted(kw["items"], key=lambda x: x[1].lower()):
                    it = QListWidgetItem("%s　(%s)" % (os.path.splitext(name)[0], _mb(size)))
                    it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                    it.setCheckState(Qt.Unchecked)
                    it.setData(Qt.UserRole, i)
                    it.setData(Qt.UserRole + 1, size)
                    self.r_list.addItem(it)
                self.r_list.blockSignals(False)
                self.r_search.setText("")
                self._r_recount()
                self.r_stat.setText("朋友有 %d 首歌可以挑。搜尋、勾選想要的，按下面的按鈕。" % len(kw["items"]))
                self.r_pick.show()
            elif ev == "progress":
                self.r_bar.show()
                self.r_bar.setMaximum(max(1, kw["all"]))
                self.r_bar.setValue(kw["done"])
                self.r_stat.setText("接收中 %d / %d：%s" % (kw["index"], kw["total"], kw["name"]))
            elif ev == "done":
                self._r_reset("✅ 收到了：%d 首，%s。" % (kw["count"], _mb(kw["bytes"])))
                self._r_folder = kw["folder"]
                self.r_open.show()
            elif ev in ("error", "cancelled"):
                self._r_reset(("⛔ " if ev == "error" else "") + kw["text"])

    def closeEvent(self, e):
        for s in (self.s_sess, self.r_sess):
            if s:
                s.cancel("視窗關閉了")
        super().closeEvent(e)




class Player(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self.stats = Stats(DB)
        self.tracks, self.view, self.all_tracks = [], [], []
        self._scan_sig_ok = {}          # 各模式「上次掃描完成時的設定指紋」: 設定沒變就不用重掃
        self._fl_open, self._fl_busy, self._fl_last = set(), 0, (None, 0.0)      # 左邊資料夾樹: 展開中的資料夾 / 程式正在改文字 (別當成使用者操作) / 上次點擊
        self._rk = {}
        self.cur = None
        self.play_start = self.last_tick = 0.0
        self.pos = 0.0          # 目前播放位置(秒)，跳轉時會改變
        self.length = 0.0       # 歌曲長度(秒)
        self.counted = self.paused = False
        self._wp_src = None
        self._wp_path = None
        self._wp_prev, self._fade = None, 1.0              # 淡入淡出: 上一張背景 / 目前進度 (0~1)
        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setDuration(900)
        self._fade_anim.valueChanged.connect(self._on_fade)
        self._fade_anim.finished.connect(self._fade_done)
        self._wp_list, self._wp_idx, self._next_slide = [], -1, 0.0
        self._dl_dlg = None
        self._bg_cache = None
        self.mode = self.cfg["mode"] if VIDEO_OK else "music"
        self._vdrawer_open = False    # 影片模式下，右邊「定時 / 報時」抽屜預設收起來 (只在這次執行期間記得，不存檔)
        self._added_cache = {}        # 路徑 -> 檔案建立時間 (「最近新增」用，這次執行期間快取)
        self._unlocked = False        # 資料夾鎖: 每次開程式都是「上鎖」狀態 (解鎖只在這次執行期間有效，不會存起來)
        self._tmp_until = 0           # 臨時開放: 到這個時間 (epoch 秒) 自動藏回去；0 = 沒在開放
        self._tmp_warned = False
        self._tmp_box = None
        self._tmp_timer = QTimer(self)
        self._tmp_timer.setInterval(1000)
        self._tmp_timer.timeout.connect(self._tmp_tick)
        if self.cfg["lock"].get("open_until"):                # 上次開放到一半，程式就被關掉 / 當機了: 現在馬上藏回去
            self._tmp_hide_disk()
            self.cfg["lock"]["open_until"] = 0
            save_cfg(self.cfg)
        QApplication.instance().aboutToQuit.connect(self._tmp_shutdown)

        self.setWindowTitle(f"卡車播放器 v{VERSION}")
        self.resize(1280, 760)
        self.setMinimumSize(900, 520)
        self.setAttribute(Qt.WA_StyledBackground, False)

        if pygame is None:
            QMessageBox.critical(self, "缺少 pygame", "自動安裝失敗。\n" + (LAST_ERR or ""))
            sys.exit(1)
        try:
            pygame.mixer.pre_init(44100, -16, 2, 8192)      # 緩衝加大 (約 0.19 秒)，避免電腦忙的時候音樂卡頓；再大按暫停 / 調音量的延遲會變明顯
        except Exception:
            pass
        pygame.mixer.init()
        pygame.mixer.music.set_volume(self.cfg["volume"] / 100)

        self.vplayer = self.vaudio = None          # 影片播放器 (跟音樂用的 pygame 是分開的兩套)
        if VIDEO_OK:
            self.vplayer = QMediaPlayer(self)
            self.vaudio = QAudioOutput(self)
            self.vaudio.setVolume(self.cfg["volume"] / 100)
            self.vplayer.setAudioOutput(self.vaudio)
            self.vplayer.durationChanged.connect(self._v_duration)
            self.vplayer.mediaStatusChanged.connect(self._v_status)
            self.vplayer.metaDataChanged.connect(self._v_meta)
            self.vplayer.errorOccurred.connect(self._v_error)

        self._build()
        QApplication.instance().installEventFilter(self)        # 影片快捷鍵: 不管游標 / 焦點在清單、按鈕還是畫面，都收得到 (見 _global_video_key)
        if self.vplayer:
            self.vplayer.setVideoOutput(self.video_view)
        self.set_mode(self.mode, first=True)
        self._apply_folders_open()
        self._apply_tools(animate=False)
        self._apply_drawer(animate=False)
        self._slideshow_changed()
        self.apply_theme()
        self._load_folders()
        self.refresh_tracks()
        if self.cfg["frameless"]:
            self._set_frameless(True, first=True)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(500)
        self._clock_tick()
        self._hotkeys()
        QApplication.instance().applicationStateChanged.connect(self._app_state)
        self._quitting = False
        self.setWindowIcon(app_icon())
        self._setup_tray()
        self.updater = Updater()
        self.updater.result.connect(self._update_result)
        self._upd_dlg = None
        self.toast = UpdateToast(self)
        QTimer.singleShot(4000, self._auto_check)
        self.upd_timer = QTimer(self)
        self.upd_timer.timeout.connect(self._auto_check)
        self.upd_timer.start(UPDATE_CHECK_MIN * 60 * 1000)

    # ---------------- 介面 ----------------
    def _panel(self):
        f = QFrame()
        f.setObjectName("panel")
        return f

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 無邊框模式的標題列
        self.titlebar = QFrame()
        self.titlebar.setObjectName("titlebar")
        tb = QHBoxLayout(self.titlebar)
        tb.setContentsMargins(14, 4, 6, 4)
        self.title_lbl = QLabel("卡車播放器")
        tb.addWidget(self.title_lbl, 1)
        for txt, fn, tip in (("▼", self._to_tray_or_min, "縮到系統匣 (右下角圖示盒，音樂繼續播)"),
                             ("─", self._min_taskbar, "縮到工作列"),
                             ("✕", self.close, "關閉")):
            b = QPushButton(txt)
            b.setObjectName("winbtn")
            b.setFixedSize(40, 26)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tb.addWidget(b)
        self.titlebar.hide()
        root.addWidget(self.titlebar)

        body = QHBoxLayout()
        body.setContentsMargins(14, 14, 14, 8)
        body.setSpacing(12)
        root.addLayout(body, 1)

        # 左: 資料夾
        left = self._panel()
        self.left_panel = left
        left.setFixedWidth(300)
        lv = QVBoxLayout(left)
        lv.addWidget(QLabel("音樂資料夾 (勾選才會進清單)"))
        # 資料夾樹: 頂層 = 你加入的音樂資料夾 (有勾選框，勾了才進右邊清單)；點資料夾名稱展開，裡面是子資料夾和歌；雙擊歌 = 播放
        self.folder_list = QTreeWidget()
        self.folder_list.setObjectName("folderlist")
        self.folder_list.setHeaderHidden(True)
        self.folder_list.setRootIsDecorated(False)              # 展開箭頭用文字 ▸ ▾ (跟影片清單一樣)
        self.folder_list.setUniformRowHeights(True)
        self.folder_list.setExpandsOnDoubleClick(False)
        self.folder_list.setIndentation(18)
        self.folder_list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)       # 捲軸一直顯示，才知道還有更多資料夾
        self.folder_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)    # 太長的名字滑鼠指上去會跑馬燈，不用左右捲
        self.folder_list.setTextElideMode(Qt.ElideRight)
        self.folder_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.folder_list.itemChanged.connect(self._folder_toggled)
        self.folder_list.itemClicked.connect(self._fl_clicked)
        self.folder_list.itemDoubleClicked.connect(self._fl_double)
        self.folder_list.itemExpanded.connect(self._fl_expand)
        self.folder_list.itemCollapsed.connect(self._fl_collapse)
        lv.addWidget(self.folder_list, 1)
        self.tools_bar = QPushButton("▼")
        self.tools_bar.setObjectName("drawerbar")
        self.tools_bar.setFixedHeight(22)
        self.tools_bar.setToolTip("收起 / 展開下面的按鈕，讓資料夾清單變高")
        self.tools_bar.clicked.connect(self._toggle_tools)
        lv.addWidget(self.tools_bar)
        self.tools_box = QWidget()
        self.tools_box.setObjectName("toolsbox")
        tl = QVBoxLayout(self.tools_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(lv.spacing())
        hb = QHBoxLayout()
        b1, b2 = QPushButton("＋加入資料夾"), QPushButton("移除未勾選")
        b1.clicked.connect(self.add_folder)
        b2.clicked.connect(self.remove_unchecked)
        hb.addWidget(b1)
        hb.addWidget(b2)
        tl.addLayout(hb)
        b6 = QPushButton("⬇ 下載音樂…")
        b6.clicked.connect(lambda: self.open_download("music"))
        tl.addWidget(b6)
        b4 = QPushButton("🔍 找重複歌曲…")
        b4.clicked.connect(self.find_dups)
        tl.addWidget(b4)
        self.hid_btn = QPushButton("🙈 隱藏清單 (0)")
        self.hid_btn.clicked.connect(self.open_hidden)
        tl.addWidget(self.hid_btn)
        b3 = QPushButton("重新掃描")
        b3.clicked.connect(self._manual_rescan)
        tl.addWidget(b3)
        b5 = QPushButton(f"🔄 檢查更新 (v{VERSION})")
        b5.clicked.connect(self.open_update)
        tl.addWidget(b5)
        hl = QHBoxLayout()
        self.lock_toggle_m = QPushButton()
        self.lock_toggle_m.clicked.connect(self._lock_toggle)
        bls = QPushButton("⚙ 鎖定設定…")
        bls.clicked.connect(self.lock_manage)
        hl.addWidget(self.lock_toggle_m)
        hl.addWidget(bls)
        tl.addLayout(hl)
        self.tmp_btn_m = QPushButton()
        self.tmp_btn_m.clicked.connect(self._tmp_click)
        tl.addWidget(self.tmp_btn_m)
        lv.addWidget(self.tools_box)
        body.addWidget(left)

        # 右: 工具列 + 清單
        rv = QVBoxLayout()
        rv.setSpacing(12)
        body.addLayout(rv, 1)

        # 最右: 定時 / 報時 抽屜
        self.drawer = Drawer(self._build_drawer(), 290)
        body.addWidget(self.drawer)

        tool = self._panel()
        tv = QVBoxLayout(tool)
        r1 = QHBoxLayout()
        self.fold_btn = QPushButton("☰")
        self.fold_btn.setObjectName("foldbtn")
        self.fold_btn.setFixedSize(40, 32)
        self.fold_btn.clicked.connect(self._toggle_folders)
        r1.addWidget(self.fold_btn)
        self.mode_btn = QPushButton()
        self.mode_btn.setObjectName("modebtn")
        self.mode_btn.setMinimumWidth(96)
        self.mode_btn.setFixedHeight(32)
        self.mode_btn.clicked.connect(self._toggle_mode)
        r1.addWidget(self.mode_btn)
        r1.addSpacing(6)
        self.sort_lbl = QLabel("排序:")
        r1.addWidget(self.sort_lbl)
        self.sort_cb = QComboBox()
        self.sort_cb.addItems(SORTS)
        self.sort_cb.setCurrentText(self.cfg["sort"])
        self.sort_cb.currentTextChanged.connect(self._sort_changed)
        r1.addWidget(self.sort_cb)
        r1.addSpacing(12)
        self.search_box = QWidget()
        sl = QHBoxLayout(self.search_box)
        sl.setContentsMargins(0, 0, 0, 0)
        self.search_btn = QPushButton("🔍")
        self.search_btn.setObjectName("foldbtn")
        self.search_btn.setFixedSize(40, 32)
        self.search_btn.clicked.connect(self._toggle_search)
        sl.addWidget(self.search_btn)
        self.search_lbl = QLabel("搜尋:")
        sl.addWidget(self.search_lbl)
        self.search = QLineEdit()
        self.search.setPlaceholderText("輸入歌名關鍵字")
        self.search.textChanged.connect(lambda *_: self.apply_sort())
        sl.addWidget(self.search, 1)
        r1.addWidget(self.search_box, 1)
        self._apply_search()
        self.count_lbl = QLabel("")
        self.count_lbl.setObjectName("sub")
        self.count_lbl.setToolTip("清單裡總共有幾首歌 (篩選或搜尋時，顯示 目前顯示 / 全部)")
        r1.addWidget(self.count_lbl)
        self.share_btn = QPushButton("📱")
        self.share_btn.setObjectName("clockbtn")
        self.share_btn.setMinimumWidth(56)
        self.share_btn.setFixedHeight(32)
        self.share_btn.setToolTip("分享到手機: 勾選歌曲，手機掃 QR code 下載 (只在區域網路內，傳完自動關閉)")
        self.share_btn.clicked.connect(self.open_share)
        r1.addWidget(self.share_btn)
        self.friend_btn = QPushButton("👥")
        self.friend_btn.setObjectName("clockbtn")
        self.friend_btn.setMinimumWidth(56)
        self.friend_btn.setFixedHeight(32)
        self.friend_btn.setToolTip("傳歌給朋友 / 接收朋友的歌: 用口令配對，朋友自己從你的歌單挑歌，你同意才傳")
        self.friend_btn.clicked.connect(self.open_friend)
        r1.addWidget(self.friend_btn)
        self.clock_btn = QPushButton("⏱")
        self.clock_btn.setObjectName("clockbtn")
        self.clock_btn.setMinimumWidth(96)
        self.clock_btn.setFixedHeight(32)
        self.clock_btn.setToolTip("定時停止 / 語音報時 (往右展開)")
        self.clock_btn.clicked.connect(self._toggle_drawer)
        r1.addWidget(self.clock_btn)
        tv.addLayout(r1)
        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.addWidget(QLabel("背景:"))
        self.theme_cb = QComboBox()
        self.theme_cb.addItems(list(THEMES))
        self.theme_cb.setCurrentText(self.cfg["theme"])
        self.theme_cb.currentTextChanged.connect(self._theme_changed)
        r2.addWidget(self.theme_cb)
        bwp = QPushButton("🖼 桌布 ▾")
        bwp.setToolTip("選單張桌布 / 清除桌布 / 桌布幻燈片")
        wm = QMenu(bwp)
        wm.addAction("選擇單張桌布…", self.pick_wallpaper)
        wm.addAction("桌布幻燈片…  (資料夾輪流換圖)", self.open_slideshow)
        wm.addSeparator()
        wm.addAction("清除桌布", self.clear_wallpaper)
        bwp.setMenu(wm)
        self._wp_menu = wm
        r2.addWidget(bwp)
        r2.addSpacing(8)
        r2.addWidget(QLabel("深度"))
        self.alpha_sl = QSlider(Qt.Horizontal)
        self.alpha_sl.setRange(0, 100)
        self.alpha_sl.setValue(self.cfg["panel_alpha"])
        self.alpha_sl.setMinimumWidth(70)
        self.alpha_sl.setMaximumWidth(130)
        self.alpha_sl.valueChanged.connect(self._alpha_changed)
        r2.addWidget(self.alpha_sl)
        r2.addStretch(1)
        self.frameless_cb = QCheckBox("無邊框視窗")
        self.frameless_cb.setChecked(self.cfg["frameless"])
        self.frameless_cb.toggled.connect(lambda on: self._set_frameless(on))
        r2.addWidget(self.frameless_cb)
        self.tool_r2w = QWidget()          # 影片模式時整排收起來，把空間讓給畫面
        self.tool_r2w.setLayout(r2)
        tv.addWidget(self.tool_r2w)
        rv.addWidget(tool)

        self.video_panel = self._panel()
        vpl = QVBoxLayout(self.video_panel)
        vpl.setContentsMargins(8, 8, 8, 8)
        if VIDEO_OK:
            self.video_view = VideoView()
        else:
            self.video_view = QLabel("這台電腦的 PySide6 沒有 QtMultimedia，無法播放影片")
            self.video_view.setAlignment(Qt.AlignCenter)
        vpl.addWidget(self.video_view, 1)
        if VIDEO_OK:
            self.video_view.on_toggle_fs = self._toggle_fullscreen
            self.video_view.on_key = self._video_key
            self.video_view.on_wheel = self._video_wheel
            self.video_view.moved.connect(self._fs_motion)
            self.video_view.dropped.connect(self._v_drop_play)
        self.video_panel.hide()

        listp = self._panel()
        lv2 = QVBoxLayout(listp)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["#", "歌名", "次數", "跳過", "★", "🔥"])      # ★ = 最愛、🔥 = 主打: 點一下就切換
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        hd = self.tree.header()
        hd.setStretchLastSection(False)
        hd.setDefaultAlignment(Qt.AlignCenter)
        hd.setSectionResizeMode(0, QHeaderView.Fixed)
        hd.setSectionResizeMode(1, QHeaderView.Stretch)
        hd.setSectionResizeMode(2, QHeaderView.Fixed)
        hd.setSectionResizeMode(3, QHeaderView.Fixed)
        hd.setSectionResizeMode(4, QHeaderView.Fixed)
        hd.setSectionResizeMode(5, QHeaderView.Fixed)
        self.tree.setColumnWidth(0, 56)
        self.tree.setColumnWidth(2, 70)
        self.tree.setColumnWidth(3, 70)
        self.tree.setColumnWidth(4, 52)
        self.tree.setColumnWidth(5, 52)
        self.tree.itemDoubleClicked.connect(lambda it, c: self.play_index(it.data(0, Qt.UserRole)) if c not in (4, 5) else None)    # 快速連點 ★ / 🔥 不要變成播放
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        lv2.addWidget(self.tree)
        self._marq_tree = HoverMarquee(self.tree, (1,))              # 右邊清單: 滑鼠指到太長的歌名就跑馬燈
        self._marq_fl = HoverMarquee(self.folder_list, (0,))         # 左邊資料夾樹: 同上

        # 影片模式的清單: 資料夾可展開、每部影片可勾選、可把資料夾拖進來
        self._v_items, self._v_last, self._v_sz = {}, (None, 0.0), {}
        self._v_open = set(self.cfg["video_open"] or [])
        self._v_save_t = QTimer(self)
        self._v_save_t.setSingleShot(True)
        self._v_save_t.setInterval(150)
        self._v_save_t.timeout.connect(self._v_commit)
        self.video_box = QWidget()
        vb = QVBoxLayout(self.video_box)
        vb.setContentsMargins(0, 0, 0, 0)
        vr = QHBoxLayout()
        for txt, fn in (("＋ 資料夾", self._v_add_dialog), ("＋ 影片檔", self._v_add_files_dialog),
                        ("全選", lambda: self._v_set_all(True)), ("全不選", lambda: self._v_set_all(False))):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            vr.addWidget(b)
        self.v_sort_btn = QPushButton()
        self.v_sort_btn.setToolTip("影片清單的排序: 名稱 / 檔案大小 (大→小、小→大)")
        self.v_sort_btn.clicked.connect(self._v_sort_menu)
        vr.addWidget(self.v_sort_btn)
        self.v_dec_btn = QPushButton("🎞 解碼")
        self.v_dec_btn.setToolTip("影片解碼後端: 拖進度條畫面出來得很慢時，可以換一個試試 (改完要重開程式)")
        self.v_dec_btn.clicked.connect(self._v_dec_menu)
        vr.addWidget(self.v_dec_btn)
        self._v_sort_label()
        vb.addLayout(vr)
        self.v_count_lbl = QLabel("")
        self.v_count_lbl.setObjectName("sub")
        vb.addWidget(self.v_count_lbl)
        self.vtree = VideoTree()
        self.vtree.setHeaderHidden(True)
        self.vtree.setRootIsDecorated(False)
        self.vtree.setUniformRowHeights(True)
        self.vtree.setExpandsOnDoubleClick(False)
        self.vtree.setIndentation(22)
        self.vtree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.vtree.dropped.connect(self._v_add_paths)
        self.vtree.itemClicked.connect(self._v_clicked)
        self.vtree.itemChanged.connect(lambda *_: self._v_save_t.start())
        self.vtree.itemExpanded.connect(self._v_expand_changed)
        self.vtree.itemCollapsed.connect(self._v_expand_changed)
        self.vtree.customContextMenuRequested.connect(self._v_menu)
        vb.addWidget(self.vtree, 1)
        self.v_tools_bar = QPushButton("▼")
        self.v_tools_bar.setObjectName("drawerbar")
        self.v_tools_bar.setFixedHeight(22)
        self.v_tools_bar.clicked.connect(self._toggle_vtools)
        vb.addWidget(self.v_tools_bar)
        self.v_tools_box = QWidget()
        self.v_tools_box.setObjectName("toolsbox")
        vt = QVBoxLayout(self.v_tools_box)
        vt.setContentsMargins(0, 0, 0, 0)
        vt.setSpacing(6)
        hb2 = QHBoxLayout()
        bdl = QPushButton("⬇ 下載影片…")
        bdl.clicked.connect(lambda: self.open_download("video"))
        brs = QPushButton("重新掃描")
        brs.clicked.connect(self._v_reload)
        hb2.addWidget(bdl)
        hb2.addWidget(brs)
        vt.addLayout(hb2)
        hl2 = QHBoxLayout()
        self.lock_toggle_v = QPushButton()
        self.lock_toggle_v.clicked.connect(self._lock_toggle)
        bls2 = QPushButton("⚙ 鎖定設定…")
        bls2.clicked.connect(self.lock_manage)
        hl2.addWidget(self.lock_toggle_v)
        hl2.addWidget(bls2)
        vt.addLayout(hl2)
        self.tmp_btn_v = QPushButton()
        self.tmp_btn_v.clicked.connect(self._tmp_click)
        vt.addWidget(self.tmp_btn_v)
        self._tmp_btns = [self.tmp_btn_m, self.tmp_btn_v]
        self._lock_btns = [self.lock_toggle_m, self.lock_toggle_v]
        self._lock_ui()
        self.autopause_cb = QCheckBox("切到別的視窗就自動暫停")
        self.autopause_cb.setChecked(bool(self.cfg["auto_pause"]))
        self.autopause_cb.toggled.connect(self._autopause_changed)
        vt.addWidget(self.autopause_cb)
        vb.addWidget(self.v_tools_box)
        self._apply_vtools()
        lv2.addWidget(self.video_box, 1)
        self.video_box.hide()
        self.listp = listp
        self.mid = QBoxLayout(QBoxLayout.TopToBottom)        # 音樂模式: 上下排；影片模式: 左邊畫面、右邊清單
        self.mid.setContentsMargins(0, 0, 0, 0)
        self.mid.setSpacing(12)
        self.mid.addWidget(self.video_panel, 1)
        self.mid.addWidget(listp, 1)
        rv.addLayout(self.mid, 1)

        # 下: 音量條(歌名上方) + 歌名 + 控制
        bottom = self._panel()
        self.bottom_panel = bottom
        bv = QVBoxLayout(bottom)
        sr = QHBoxLayout()
        self.cur_lbl = QLabel("0:00")
        self.cur_lbl.setFixedWidth(70)
        self.cur_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sr.addWidget(self.cur_lbl)
        self.seek = SeekSlider()
        self.seek.setToolTip(f"可點擊或拖曳跳轉 (聽滿 {COUNT_AFTER_S} 秒才會計一次播放)")
        self.seek.valueChanged.connect(self._seek_moved)
        self.seek.seeked.connect(self._seek_done)
        sr.addWidget(self.seek, 1)
        self.tot_lbl = QLabel("0:00")
        self.tot_lbl.setFixedWidth(70)
        sr.addWidget(self.tot_lbl)
        bv.addLayout(sr)
        self.now_lbl = MarqueeLabel("(未播放)")          # 歌名太長會像跑馬燈一樣捲動
        f = self.now_lbl.font()
        f.setPointSize(12)
        f.setBold(True)
        self.now_lbl.setFont(f)
        bv.addWidget(self.now_lbl)
        # 一排: 左邊是「播放」+ 亂跳模式(上一首 / 播放暫停 / 停止 / 下一首)，右邊是「顯示」(音量 / 循環 / 清單 / 全螢幕)
        cr = QHBoxLayout()
        cr.setSpacing(8)
        for txt, fn, attr in (("◀◀", self.prev, ""), ("▶ / ❚❚", self.toggle, ""), ("⏹", self.stop_play, "stop_btn"), ("▶▶", self.next, "")):
            b = QPushButton(txt)
            b.setMinimumWidth(52 if attr else 70)
            b.clicked.connect(fn)
            if attr:
                setattr(self, attr, b)
                b.setToolTip("停止 (畫面和進度條歸零)")
            cr.addWidget(b)
        cr.addSpacing(10)
        self.shuffle_cb = CycleButton()                   # 一顆按鈕輪流切換: 照順序 → 平均亂跳 → 常聽優先 → 冷門優先 → 探索 (右鍵有選單)
        self.shuffle_cb.setObjectName("shufbtn")
        self.shuffle_cb.setCheckable(True)
        self.shuffle_cb.setMinimumWidth(150)
        self.shuffle_cb.setChecked(self.cfg["shuffle"])
        self.shuffle_cb.setContextMenuPolicy(Qt.CustomContextMenu)
        self.shuffle_cb.customContextMenuRequested.connect(self._shuf_menu)
        self.shuffle_cb.clicked.connect(self._shuf_cycle)
        self.shuffle_cb.toggled.connect(self._shuffle_toggled)
        cr.addWidget(self.shuffle_cb)
        self._shuf_label()
        cr.addStretch(1)
        self.rep_btn = QPushButton()
        self.rep_btn.setObjectName("repbtn")
        self.rep_btn.setMinimumWidth(96)
        self.rep_btn.clicked.connect(self._cycle_repeat)
        cr.addWidget(self.rep_btn)
        self._update_repeat_ui()
        self.vol_btn = QPushButton("🔊")
        self.vol_btn.setObjectName("volbtn")
        self.vol_btn.setFixedSize(52, 36)
        self.vol_btn.setToolTip("音量 (點一下展開，滑鼠滾輪也可調)")
        self.vol_btn.clicked.connect(self._show_vol_popup)
        cr.addWidget(self.vol_btn)
        self.mark_btn = QPushButton("🔖 記住位置")
        self.mark_btn.setObjectName("shufbtn")
        self.mark_btn.setCheckable(True)
        self.mark_btn.setMinimumWidth(110)
        self.mark_btn.clicked.connect(self._mark_click)
        cr.addWidget(self.mark_btn)
        self.list_btn = QPushButton("📋 清單")
        self.list_btn.setObjectName("shufbtn")
        self.list_btn.setCheckable(True)
        self.list_btn.setMinimumWidth(80)
        self.list_btn.setChecked(bool(self.cfg["video_list_on"]))
        self.list_btn.setToolTip("顯示 / 隱藏右邊的播放清單 (快捷鍵 L)")
        self.list_btn.toggled.connect(self._toggle_vlist)
        cr.addWidget(self.list_btn)
        self.fs_btn = QPushButton("⛶ 全螢幕")
        self.fs_btn.setMinimumWidth(100)
        self.fs_btn.setToolTip("全螢幕 (也可以雙擊畫面或按 F，Esc 離開；全螢幕時滑鼠一動就會跳出控制列)")
        self.fs_btn.clicked.connect(self._toggle_fullscreen)
        cr.addWidget(self.fs_btn)
        bv.addLayout(cr)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(14, 0, 14, 14)
        wrap.addWidget(bottom, 1)
        self.grip = QSizeGrip(self)
        self.grip.hide()
        wrap.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(wrap)

        # 點喇叭才彈出的垂直音量條 (上=大聲, 下=小聲)
        self.pop = QFrame(self, Qt.Popup)
        self.pop.setObjectName("volpop")
        pv = QVBoxLayout(self.pop)
        pv.setContentsMargins(10, 10, 10, 10)
        self.vol_lbl = QLabel(f"{self.cfg['volume']}%")
        self.vol_lbl.setAlignment(Qt.AlignCenter)
        pv.addWidget(self.vol_lbl)
        self.vol = QSlider(Qt.Vertical)
        self.vol.setRange(0, 100)
        self.vol.setValue(self.cfg["volume"])
        self.vol.valueChanged.connect(self._set_vol)
        pv.addWidget(self.vol, 1, Qt.AlignHCenter)
        self.pop.setFixedSize(64, 210)
        self._update_vol_icon(self.cfg["volume"])

        # 全螢幕時浮在畫面下方的控制列 (獨立小視窗)
        self.fsbar = FsBar()
        self.fsbar.prev_btn.clicked.connect(self.prev)
        self.fsbar.play_btn.clicked.connect(self.toggle)
        self.fsbar.stop_btn.clicked.connect(self.stop_play)
        self.fsbar.next_btn.clicked.connect(self.next)
        self.fsbar.exit_btn.clicked.connect(lambda: self._set_fullscreen(False))
        self.fsbar.seek.valueChanged.connect(self._fs_seek_moved)
        self.fsbar.seek.seeked.connect(self._seek_done)
        self.fsbar.vol.setValue(self.cfg["volume"])
        self.fsbar.vol.valueChanged.connect(self.vol.setValue)
        self._fs_timer = QTimer(self)
        self._fs_timer.setSingleShot(True)
        self._fs_timer.setInterval(2500)
        self._fs_timer.timeout.connect(self._fs_idle)
        self.setAcceptDrops(True)          # 影片檔拖到視窗任何地方都會加進清單並開始播
        self._hook_video_children()

    # ---------------- 外觀 ----------------
    def apply_theme(self):
        th = THEMES[self.cfg["theme"]]
        self.th = th
        r, g, b = th["tint"]
        a = int(255 * self.cfg["panel_alpha"] / 100)
        txt, sub, acc = th["text"], th["sub"], th["accent"]
        self.setStyleSheet(f"""
        * {{ color: {txt}; font-family: "Microsoft JhengHei UI", "Noto Sans CJK TC", "PingFang TC", sans-serif; font-size: 13px; }}
        QFrame#panel {{ background-color: rgba({r},{g},{b},{a}); border-radius: 14px; }}
        QFrame#titlebar {{ background-color: rgba({r},{g},{b},{min(255, a + 60)}); }}
        QLabel {{ background: transparent; }}
        QPushButton {{ background-color: rgba(255,255,255,30); border: none; border-radius: 8px; padding: 7px 14px; }}
        QPushButton:hover {{ background-color: {acc}; color: #ffffff; }}
        QPushButton::menu-indicator {{ image: none; width: 0px; }}
        QPushButton#winbtn {{ padding: 0; border-radius: 6px; }}
        QLineEdit, QComboBox {{ background-color: rgba(0,0,0,70); border: 1px solid rgba(255,255,255,40); border-radius: 8px; padding: 5px 8px; }}
        QComboBox::drop-down {{ border: none; width: 22px; }}
        QComboBox QAbstractItemView {{ background-color: rgb({min(255,r+25)},{min(255,g+25)},{min(255,b+25)}); selection-background-color: {acc}; border: 1px solid rgba(255,255,255,50); color: {txt}; }}
        QMenu {{ background-color: rgb({min(255,r+25)},{min(255,g+25)},{min(255,b+25)}); border: 1px solid rgba(255,255,255,60); padding: 4px; }}
        QMenu::item {{ background: transparent; color: {txt}; padding: 7px 24px; border-radius: 6px; }}
        QMenu::item:selected {{ background-color: {acc}; color: #ffffff; }}
        QMenu::separator {{ height: 1px; background: rgba(255,255,255,50); margin: 4px 8px; }}
        QCheckBox {{ background: transparent; spacing: 8px; }}
        QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {sub}; background: rgba(0,0,0,60); }}
        QCheckBox::indicator:checked {{ background: {acc}; border-color: {acc}; }}
        QListWidget, QTreeWidget {{ background: transparent; border: none; outline: none; }}
        QListWidget::item {{ padding: 6px 4px; }}
        QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {sub}; background: rgba(0,0,0,60); }}
        QListWidget::indicator:checked {{ background: {acc}; border-color: {acc}; }}
        QTreeWidget::item {{ padding: 5px 2px; }}
        QTreeWidget::item:selected {{ background-color: {acc}; color: #ffffff; }}
        QTreeWidget::item:hover:!selected {{ background-color: rgba(255,255,255,28); }}
        QHeaderView {{ background: transparent; border: none; }}
        QHeaderView::section {{ background-color: rgba(255,255,255,26); border: none; padding: 6px; color: {sub}; }}
        #folderlist QScrollBar:vertical {{ background: rgba(255,255,255,28); width: 16px; margin: 0; border-radius: 8px; }}
        #folderlist QScrollBar::handle:vertical {{ background: {acc}; border-radius: 8px; min-height: 36px; }}
        #folderlist QScrollBar::handle:vertical:disabled {{ background: rgba(255,255,255,45); }}
        QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
        QScrollBar::handle:vertical {{ background: rgba(255,255,255,70); border-radius: 5px; min-height: 30px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        QFrame#toast {{ background-color: rgb({min(255,r+30)},{min(255,g+30)},{min(255,b+30)}); border: 1px solid {acc}; border-radius: 12px; }}
        QLabel#toasttxt {{ background: transparent; font-weight: bold; }}
        QFrame#volpop {{ background-color: rgb({min(255,r+22)},{min(255,g+22)},{min(255,b+22)}); border: 1px solid rgba(255,255,255,70); border-radius: 12px; }}
        QPushButton#volbtn {{ font-size: 18px; padding: 0; }}
        QLabel#sub {{ color: {sub}; }}
        QProgressBar {{ background: rgba(255,255,255,40); border: none; border-radius: 4px; max-height: 8px; }}
        QProgressBar::chunk {{ background: {acc}; border-radius: 4px; }}
        QDialog QProgressBar {{ min-height: 22px; max-height: 22px; border-radius: 6px; text-align: center; color: #ffffff; font-weight: bold; background: rgba(0,0,0,90); }}
        QDialog QProgressBar::chunk {{ background: #9a6a08; border-radius: 6px; }}
        QDialog {{ background-color: rgb({min(255,r+22)},{min(255,g+22)},{min(255,b+22)}); }}
        QTabWidget::pane {{ background-color: rgb({min(255,r+22)},{min(255,g+22)},{min(255,b+22)}); border: 1px solid rgba(255,255,255,40); border-radius: 6px; }}
        QTabWidget QStackedWidget > QWidget {{ background-color: rgb({min(255,r+22)},{min(255,g+22)},{min(255,b+22)}); }}
        QTabBar::tab {{ background-color: rgba(0,0,0,70); color: {sub}; padding: 7px 16px; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
        QTabBar::tab:selected {{ background-color: {acc}; color: #ffffff; }}
        QTreeWidget::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {sub}; background: rgba(0,0,0,60); }}
        QTreeWidget::indicator:checked {{ background: {acc}; border-color: {acc}; }}
        QTreeWidget::indicator:indeterminate {{ background: {sub}; border-color: {acc}; }}
        QLabel#dtitle {{ font-size: 16px; font-weight: bold; }}
        QLabel#bigclock {{ font-size: 36px; font-weight: bold; }}
        QLabel#wxplace {{ font-size: 15px; font-weight: bold; }}
        QLabel#wxnow {{ font-size: 24px; font-weight: bold; }}
        QPushButton#clockbtn[rep="1"] {{ background-color: {acc}; color: #ffffff; }}
        QPushButton#shufbtn:checked {{ background-color: {acc}; color: #ffffff; }}
        QPushButton#modebtn[vid="1"] {{ background-color: {acc}; color: #ffffff; }}
        QPushButton#foldbtn {{ font-size: 18px; padding: 0; }}
        QPushButton#drawerbar {{ background-color: rgba(255,255,255,22); border: none; border-radius: 6px; font-size: 13px; padding: 0; min-height: 0; }}
        QPushButton#drawerbar:hover {{ background-color: {acc}; color: #ffffff; }}
        QWidget#toolsbox {{ background: transparent; }}
        QPushButton#foldbtn[rep="1"] {{ background-color: {acc}; color: #ffffff; }}
        QPushButton#repbtn[rep="1"], QPushButton#repbtn[rep="2"] {{ background-color: {acc}; color: #ffffff; }}
        QSlider::groove:vertical {{ width: 6px; background: rgba(255,255,255,50); border-radius: 3px; }}
        QSlider::add-page:vertical {{ background: {acc}; border-radius: 3px; }}
        QSlider::sub-page:vertical {{ background: rgba(255,255,255,0); }}
        QSlider::handle:vertical {{ background: #ffffff; width: 16px; height: 16px; margin: 0 -5px; border-radius: 8px; }}
        QSlider::groove:horizontal {{ height: 6px; background: rgba(255,255,255,50); border-radius: 3px; }}
        QSlider::sub-page:horizontal {{ background: {acc}; border-radius: 3px; }}
        QSlider::handle:horizontal {{ background: #ffffff; width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; }}
        """)
        self._bg_cache = None
        self.update()

    def _theme_changed(self, name):
        self.cfg["theme"] = name
        save_cfg(self.cfg)
        self.apply_theme()

    def _alpha_changed(self, v):
        self.cfg["panel_alpha"] = v
        save_cfg(self.cfg)
        self.apply_theme()

    def _on_fade(self, v):
        self._fade = float(v)
        self.update()

    def _fade_done(self):
        self._fade, self._wp_prev = 1.0, None
        self.update()

    def pick_wallpaper(self):
        f, _ = QFileDialog.getOpenFileName(self, "選擇桌布圖片", "", "圖片 (*.jpg *.jpeg *.png *.bmp *.webp);;全部 (*.*)")
        if f:
            self.cfg["wallpaper"] = f
            self.cfg["wp_slide"] = False                   # 自己挑了單張，就停掉幻燈片
            save_cfg(self.cfg)
            self._bg_cache = None
            self.update()

    def clear_wallpaper(self):
        self.cfg["wallpaper"] = ""
        self.cfg["wp_slide"] = False
        save_cfg(self.cfg)
        self._bg_cache = None
        self.update()

    def resizeEvent(self, e):
        self._bg_cache = None
        super().resizeEvent(e)
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.place()

    def _background(self):
        w, h = self.width(), self.height()
        if self._bg_cache is not None and self._bg_cache.size() == QSize(w, h):
            return self._bg_cache
        wp = self.cfg.get("wallpaper", "")
        img = None
        if wp and os.path.exists(wp):
            if self._wp_path != wp:
                self._wp_src = QPixmap(wp)
                self._wp_path = wp
            if self._wp_src is not None and not self._wp_src.isNull():
                sc = self._wp_src.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                x, y = (sc.width() - w) // 2, (sc.height() - h) // 2
                img = sc.copy(x, y, w, h).toImage().convertToFormat(QImage.Format_RGB32)
        if img is None and self.th.get("stars"):
            img = starfield(w, h)
        if img is None:
            img = QImage(w, h, QImage.Format_RGB32)
            img.fill(QColor(*self.th["base"]))
        self._bg_cache = img
        return img

    def paintEvent(self, e):
        p = QPainter(self)
        bg = self._background()
        if self._wp_prev is not None and self._fade < 1.0 and self._wp_prev.size() == bg.size():
            p.drawImage(0, 0, self._wp_prev)               # 淡入淡出: 先畫舊圖，再用漸增的不透明度疊上新圖
            p.setOpacity(self._fade)
            p.drawImage(0, 0, bg)
            p.setOpacity(1.0)
        else:
            p.drawImage(0, 0, bg)
        if self.cfg.get("wallpaper"):
            p.fillRect(self.rect(), QColor(0, 0, 0, 40))   # 輕微壓暗，讓字清楚
        p.end()

    # ---- 無邊框 ----
    def _set_frameless(self, on, first=False):
        self.cfg["frameless"] = on
        save_cfg(self.cfg)
        geo = self.geometry()
        self.setWindowFlag(Qt.FramelessWindowHint, on)
        self.titlebar.setVisible(on)
        self.grip.setVisible(on)
        self.setGeometry(geo)
        self.show()

    def mousePressEvent(self, e):
        if self.cfg["frameless"] and e.button() == Qt.LeftButton and e.position().y() < self.titlebar.height() + 6:
            h = self.windowHandle()
            if h:
                h.startSystemMove()
        super().mousePressEvent(e)

    # ---------------- 資料夾 / 清單 ----------------
    # 左邊資料夾樹。每一列存的資料: UserRole = 真正的路徑，UserRole+1 = 種類 (root 頂層資料夾 / dir 子資料夾 / song 歌 / ph 佔位)，
    # UserRole+2 = 顯示用的名字。子資料夾和歌是「展開時才掃」，所以很大的資料夾也不會一開始就卡住。
    def _fl_marq_reset(self):
        m = getattr(self, "_marq_fl", None)
        if m is not None:
            m.reset()

    def _fl_make(self, kind, path, name, hidden=False):
        it = QTreeWidgetItem()
        it.setData(0, Qt.UserRole, path)
        it.setData(0, Qt.UserRole + 1, kind)
        it.setData(0, Qt.UserRole + 2, name)
        it.setToolTip(0, path)
        if kind in ("root", "dir"):
            ph = QTreeWidgetItem(["…"])                 # 佔位，讓它可以展開；真正展開時才換成裡面的內容
            ph.setData(0, Qt.UserRole + 1, "ph")
            ph.setFlags(Qt.NoItemFlags)
            it.addChild(ph)
            warn = "   ⚠ 找不到這個資料夾" if kind == "root" and not os.path.isdir(path) else ""
            it.setText(0, f"▸ 📁 {name}{warn}")
        else:
            it.setText(0, ("🙈 " if hidden else "🎵 ") + name)
        return it

    def _fl_label(self, it):
        """更新資料夾那一列的箭頭 ▸ / ▾"""
        kind = it.data(0, Qt.UserRole + 1)
        if kind in ("root", "dir"):
            warn = "   ⚠ 找不到這個資料夾" if kind == "root" and not os.path.isdir(it.data(0, Qt.UserRole)) else ""
            it.setText(0, f"{'▾' if it.isExpanded() else '▸'} 📁 {it.data(0, Qt.UserRole + 2)}{warn}")

    def _fl_fill(self, parent):
        """掃這個資料夾裡面: 子資料夾在前，歌在後，各自照名字排序"""
        path = parent.data(0, Qt.UserRole)
        parent.takeChildren()
        try:
            ents = sorted(os.scandir(path), key=lambda e: e.name.lower())
        except OSError:
            bad = QTreeWidgetItem(["⚠ 讀不到這個資料夾"])
            bad.setFlags(Qt.NoItemFlags)
            parent.addChild(bad)
            return
        exts, hidden = self._exts(), set(self.cfg["hidden_paths"])
        dirs, songs = [], []
        for e in ents:
            try:
                if e.is_dir(follow_symlinks=False):
                    if not self._is_locked_path(e.path):
                        dirs.append(e)
                elif e.name.lower().endswith(exts) and e.is_file() and not self._is_locked_path(e.path):
                    songs.append(e)
            except OSError:
                pass
        for e in dirs:
            parent.addChild(self._fl_make("dir", e.path, e.name))
        for e in songs:
            parent.addChild(self._fl_make("song", e.path, os.path.splitext(e.name)[0], e.path in hidden))
        if not dirs and not songs:
            empty = QTreeWidgetItem(["(這裡面沒有音樂檔)"])
            empty.setFlags(Qt.NoItemFlags)
            parent.addChild(empty)
        for i in range(parent.childCount()):             # 上次展開過的子資料夾，順便恢復展開
            ch = parent.child(i)
            if ch.data(0, Qt.UserRole + 1) == "dir" and ch.data(0, Qt.UserRole) in self._fl_open:
                ch.setExpanded(True)

    def _load_folders(self):
        t = self.folder_list
        self._fl_marq_reset()
        self._fl_busy += 1                                # 重建期間的文字變動都不算是你在勾選 (用 try/finally 確保一定會還原)
        try:
            t.blockSignals(True)
            try:
                t.clear()
                roots = []
                for f, on in self.cfg["folders"].items():
                    if self._is_locked_path(f):
                        continue
                    it = self._fl_make("root", f, os.path.basename(f.rstrip("\\/")) or f)
                    it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                    it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
                    t.addTopLevelItem(it)
                    roots.append(it)
            finally:
                t.blockSignals(False)
            for it in roots:                              # 上次展開過的資料夾，重建後恢復展開
                if it.data(0, Qt.UserRole) in self._fl_open:
                    it.setExpanded(True)
        finally:
            self._fl_busy -= 1

    def _fl_expand(self, it):
        """資料夾展開: 第一次展開才去掃裡面的內容"""
        if it.data(0, Qt.UserRole + 1) not in ("root", "dir"):
            return
        self._fl_marq_reset()
        self._fl_busy += 1
        try:
            self._fl_open.add(it.data(0, Qt.UserRole))
            if it.childCount() == 1 and it.child(0).data(0, Qt.UserRole + 1) == "ph":
                self._fl_fill(it)
            self._fl_label(it)
        finally:
            self._fl_busy -= 1

    def _fl_collapse(self, it):
        if it.data(0, Qt.UserRole + 1) not in ("root", "dir"):
            return
        self._fl_marq_reset()
        self._fl_busy += 1
        try:
            self._fl_open.discard(it.data(0, Qt.UserRole))
            self._fl_label(it)
        finally:
            self._fl_busy -= 1

    def _fl_clicked(self, it, _c):
        """點資料夾名稱 = 展開 / 收合；點最左邊的勾選框 = 只勾選，不展開 (跟影片清單一樣)"""
        kind = it.data(0, Qt.UserRole + 1)
        if kind not in ("root", "dir"):
            return
        if kind == "root":
            pos = self.folder_list.viewport().mapFromGlobal(QCursor.pos())
            if pos.x() <= self.folder_list.visualItemRect(it).left() + 30:
                return
        now = time.time()
        last_it, last_t = self._fl_last
        self._fl_last = (it, now)
        if last_it is it and now - last_t < QApplication.doubleClickInterval() / 1000:
            return                                       # 雙擊的第二下，不要重複動作
        it.setExpanded(not it.isExpanded())

    def _fl_double(self, it, _c):
        """雙擊歌 = 播放 (這首要在右邊的播放清單裡才播得到)"""
        if it.data(0, Qt.UserRole + 1) != "song":
            return
        p = os.path.normcase(it.data(0, Qt.UserRole))
        for i, (_, vp) in enumerate(self.view):
            if os.path.normcase(vp) == p:
                self.play_index(i)
                return
        self.now_lbl.setText("這首歌不在目前的播放清單裡 (資料夾沒勾選、歌被隱藏，或被搜尋條件濾掉了)")

    def _folder_toggled(self, it=None, col=0):
        if self._fl_busy:
            return                                       # 是程式自己在改文字 (展開、箭頭)，不是你勾選
        if it is not None and (it.parent() is not None or col != 0):
            return
        for i in range(self.folder_list.topLevelItemCount()):
            r = self.folder_list.topLevelItem(i)
            self.cfg["folders"][r.data(0, Qt.UserRole)] = r.checkState(0) == Qt.Checked
        save_cfg(self.cfg)
        self.refresh_tracks()

    def _manual_rescan(self):
        """「重新掃描」按鈕: 資料夾樹裡面的內容 (子資料夾、歌) 也一起重新讀"""
        self._scan_sig_ok.clear()                         # 兩個模式的清單都作廢，下次切換也會重掃
        self._load_folders()
        self.refresh_tracks()

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "選擇音樂資料夾")
        if d:
            self.cfg["folders"][os.path.normpath(d)] = True
            save_cfg(self.cfg)
            self._load_folders()
            self.refresh_tracks()

    def remove_unchecked(self):
        for f, on in list(self.cfg["folders"].items()):
            if not on:
                del self.cfg["folders"][f]
        save_cfg(self.cfg)
        self._load_folders()
        self.refresh_tracks()

    def refresh_tracks(self):
        if self.mode == "video":
            self._v_reload()
            return
        self.all_tracks = []
        for f, on in self.cfg["folders"].items():
            if on and os.path.isdir(f) and not self._is_locked_path(f):
                for p in sorted(scan(f, self._exts())):
                    if self._is_locked_path(p):
                        continue
                    fid = self.stats.fid(p)
                    self.stats.touch(fid, p)
                    self.all_tracks.append((fid, p))
        self.stats.db.commit()
        self._filter_tracks()
        self._scan_sig_ok["music"] = self._scan_sig("music")

    def _scan_sig(self, mode):
        """這個模式的清單，是由哪些設定掃出來的。之後只要有任何一項不一樣 (資料夾、鎖、排序…)，就一定重掃"""
        lock = (bool(self._unlocked), tuple(self.cfg["lock"]["folders"]))
        if mode == "video":
            return ("video", tuple(self.cfg["video_folders"]), tuple(self.cfg["video_files"]), self.cfg["video_sort"], lock)
        return ("music", tuple(self.cfg["folders"].items()), lock)

    def _switch_refresh(self):
        """切換模式後更新清單: 掃過、而且設定沒變，就直接用記憶體裡的清單；否則才真的去掃硬碟。
        (在播放器開著的時候，用別的程式新增 / 刪除了檔案，要按「重新掃描」才會看到)"""
        if self._scan_sig_ok.get(self.mode) == self._scan_sig(self.mode):
            LOG.info("切換模式: 沿用上次掃描的%s清單，不重掃", "影片" if self.mode == "video" else "音樂")
            if self.mode == "video":
                self._v_filter()
            else:
                self._filter_tracks()
            return
        LOG.info("切換模式: 需要掃描%s清單", "影片" if self.mode == "video" else "音樂")
        self.refresh_tracks()

    def _filter_tracks(self):
        hidden = set(self.cfg["hidden_paths"])
        self.tracks = [t for t in self.all_tracks if t[1] not in hidden]
        n = len(self.all_tracks) - len(self.tracks)
        self.hid_btn.setText(f"🙈 隱藏清單 ({n})")
        self.apply_sort()

    def _update_src(self):
        return (self.cfg["update_src"] or default_src()).strip()

    def _auto_check(self):
        src = self._update_src()
        if self.cfg["update_auto"] and src and not self.toast.isVisible():
            self.updater.check(src, "auto")

    def open_update(self):
        self._upd_dlg = UpdateDialog(self)
        self._upd_dlg.exec()
        self._upd_dlg = None

    def _update_result(self, tag, res):
        if tag == "manual":
            if self._upd_dlg:
                self._upd_dlg.on_result(res)
            return
        # 啟動時自動檢查: 有新版才打擾，失敗就靜靜略過
        if res.get("ok") and res["version"] > VERSION and res["version"] != self.cfg["update_skip"]:
            self.toast.show_for(res)          # 左下角小提示框 (按「是」才更新)

    def install_update(self, res, parent, quiet=False):
        self.toast.hide()
        dlg = UpdateProgress(self, res)
        if dlg.exec() == QDialog.Accepted and dlg.ok:
            self._restart()
        elif self._upd_dlg:
            self._upd_dlg.status.setText("更新失敗，目前版本不受影響。")

    def _restart(self):
        save_cfg(self.cfg)
        try:
            if FROZEN:
                spawn_clean(SCRIPT)
            else:
                subprocess.Popen([sys.executable, SCRIPT])
        except Exception:
            pass
        self._quitting = True
        self.close()

    # ---------------- 下載音樂 ----------------
    def open_download(self, kind=None):
        kind = kind or ("video" if self.mode == "video" else "music")
        if not self.cfg.get("dl_ack"):
            ok = QMessageBox.question(
                self, "下載音樂 / 影片 (進階功能)",
                "這是進階功能，不保證在每一台電腦都能用 (需要另外下載 yt-dlp 和 ffmpeg，可能被防毒或網路擋住)。\n\n"
                "下載內容是否符合網站規定與著作權，請自行判斷，使用上的後果由使用者自己負責。\n\n"
                "要繼續嗎？", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
            if not ok:
                return
            self.cfg["dl_ack"] = True
            save_cfg(self.cfg)
        if self._dl_dlg is None:
            self._dl_dlg = DownloadDialog(self, kind)
        else:
            self._dl_dlg.set_kind(kind)
        self._dl_dlg.show()
        self._dl_dlg.raise_()
        self._dl_dlg.activateWindow()
        QTimer.singleShot(300, self._dl_dlg.ensure_tools)      # 缺 yt-dlp / ffmpeg 就自動下載

    def after_download(self, path, kind="music"):
        """下載完成: 資料夾還沒在清單裡就加進去 (已被勾選的上層資料夾涵蓋就不用)，然後重新掃描"""
        path = os.path.normpath(path)
        if kind == "video":
            if self.mode == "video":
                self._v_add_paths([path])
            elif not any(path == f or self._v_under(path, f) for f in self.cfg["video_folders"]):
                self.cfg["video_folders"].append(path)      # 目前在音樂模式: 先記下來，切到影片就看得到
                save_cfg(self.cfg)
            return
        key = os.path.normcase(path)
        covered = any(on and (key == os.path.normcase(f) or key.startswith(os.path.normcase(f) + os.sep))
                      for f, on in self.cfg["folders"].items())
        if not covered:
            self.cfg["folders"][path] = True
            save_cfg(self.cfg)
            self._load_folders()
        self.refresh_tracks()

    # ---------------- 桌布幻燈片 ----------------
    def open_slideshow(self):
        SlideshowDialog(self).exec()

    def open_friend(self):
        if not friend_available():
            QMessageBox.information(self, "傳歌給朋友", "缺少 magic-wormhole 套件。\n直接跑 .py 的話，程式重新啟動會自動安裝 (要有網路)；EXE 版請更新到有包含它的版本。")
            return
        dlg = getattr(self, "_friend", None)
        if dlg is not None and dlg.isVisible():
            dlg.raise_()
            dlg.activateWindow()
            return
        self._friend = FriendDialog(self)
        self._friend.show()

    def open_share(self):
        if getattr(self, "_share", None) is not None and self._share.isVisible():
            self._share.raise_()
            self._share.activateWindow()
            return
        if not self.tracks:
            QMessageBox.information(self, "分享到手機", "歌曲清單是空的，請先加入音樂資料夾。")
            return
        self._share = ShareDialog(self)
        self._share.show()

    def set_wallpaper(self, path, fade=True):
        prev = self._background() if (fade and self.cfg["wp_fade"] and self.isVisible()) else None
        self.cfg["wallpaper"] = path
        self._bg_cache = None
        self._fade_anim.stop()
        if prev is not None:
            self._wp_prev = prev
            self._fade = 0.0
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        else:
            self._wp_prev, self._fade = None, 1.0
        self.update()

    def _slideshow_changed(self):
        """設定改變或啟動時: 重新掃描圖片、重設計時"""
        d = self.cfg["wp_dir"]
        if self.cfg["wp_source"] == "picked":
            self._wp_list = [p for p in self.cfg["wp_files"] if os.path.isfile(p)]     # 照使用者排的順序
        else:
            self._wp_list = scan_images(d) if d and os.path.isdir(d) else []
        cur = self.cfg.get("wallpaper", "")
        self._wp_idx = self._wp_list.index(cur) if cur in self._wp_list else -1
        self._reset_slide_timer()

    def _reset_slide_timer(self):
        sec = WP_INTERVAL.get(self.cfg["wp_mode"])
        self._next_slide = time.time() + sec if sec else 0.0

    def next_wallpaper(self):
        if not self._wp_list:
            return False
        n = len(self._wp_list)
        if self.cfg["wp_shuffle"] and n > 1:
            i = random.choice([k for k in range(n) if k != self._wp_idx])
        else:
            i = (self._wp_idx + 1) % n
        self._wp_idx = i
        self.set_wallpaper(self._wp_list[i])
        self._reset_slide_timer()
        save_cfg(self.cfg)
        return True

    def _slide_tick(self):
        if self.cfg["wp_slide"] and self._next_slide and time.time() >= self._next_slide:
            self.next_wallpaper()

    def _slide_on_song(self):
        if self.cfg["wp_slide"] and self.cfg["wp_mode"] == WP_MODES[0]:
            self.next_wallpaper()

    def open_hidden(self):
        HiddenDialog(self).exec()

    def find_dups(self):
        dlg = DupDialog(self, self.all_tracks, set(self.cfg["hidden_paths"]), self.stats)
        if not dlg.groups:
            QMessageBox.information(self, "找重複歌曲", "沒有找到重複的歌曲。")
            return
        if dlg.exec():
            self.cfg["hidden_paths"] = dlg.checked()
            save_cfg(self.cfg)
            self._filter_tracks()

    def _sort_changed(self, m):
        self.cfg["sort"] = m
        save_cfg(self.cfg)
        self.apply_sort()

    def apply_sort(self):
        if self.mode == "video":
            self._v_filter()
            return
        mode = self.cfg["sort"]
        q = self.search.text().strip().lower()
        items = [t for t in self.tracks if q in os.path.basename(t[1]).lower()]
        info = {fid: self.stats.info(fid) for fid, _ in items}
        if mode == "常聽榜":
            items.sort(key=lambda t: -info[t[0]][0])
        elif mode == "近期熱門(30天)":
            items.sort(key=lambda t: -self.stats.recent_count(t[0]))
        elif mode == "最近播放":
            items.sort(key=lambda t: -info[t[0]][2])
        elif mode == RECENT_SORT:
            cutoff = time.time() - RECENT_DAYS * 86400                     # 只留最近 7 天內新增的，新的排前面；超過一週自動消失
            added = {p: self._added_cache.setdefault(p, added_time(p)) for _, p in items}      # 用路徑判斷 (內容一樣的兩個檔案也各算各的)
            items = [t for t in items if added[t[1]] >= cutoff]
            items.sort(key=lambda t: -added[t[1]])
        elif mode == "從沒聽過":
            items = [t for t in items if info[t[0]][0] == 0]
        elif mode == "跳過最多":
            items.sort(key=lambda t: -info[t[0]][1])
        elif mode == COLD_SORT:
            # 次數少的在前；次數一樣的，這次開程式期間用固定的隨機順序，避免每次都從同幾首開始
            items.sort(key=lambda t: (info[t[0]][0], self._rk.setdefault(t[0], random.random())))
        elif mode in (FAV_SORT, PICK_SORT) or mode in TOP_SORTS:
            if mode == FAV_SORT:
                keep = self.stats.favs
            elif mode == PICK_SORT:
                keep = self.stats.picks
            else:                                                          # 自動主打: 在「整個清單」裡取常聽前 N 首，再套用搜尋框
                keep = self.stats.top_fids({fid for fid, _ in self.tracks}, TOP_SORTS[mode])
            items = [t for t in items if t[0] in keep]
            items.sort(key=lambda t: (-info[t[0]][0], -info[t[0]][2]))      # 次數多的在前，一樣就比較近播過的在前
        self.view = items
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        for i, (fid, p) in enumerate(items):
            plays, skips, _ = info[fid]
            it = QTreeWidgetItem([str(i + 1), os.path.splitext(os.path.basename(p))[0], str(plays), str(skips), "", ""])
            it.setData(0, Qt.UserRole, i)
            for c in (0, 2, 3):
                it.setTextAlignment(c, Qt.AlignCenter)
            self._fav_cells(it, fid)
            self.tree.addTopLevelItem(it)
        self.tree.setUpdatesEnabled(True)
        self._update_count(len(items))

    def _update_count(self, shown):
        lbl = getattr(self, "count_lbl", None)
        if lbl is not None:
            total = len(self.tracks)
            lbl.setText("共 %d 首" % total if shown == total else "顯示 %d / 共 %d 首" % (shown, total))

    def _fav_cells(self, it, fid):
        """這一列的 ★ / 🔥 兩格依目前狀態更新"""
        fav, pick = fid in self.stats.favs, fid in self.stats.picks
        it.setText(4, "★" if fav else "☆")
        it.setText(5, "🔥" if pick else "·")
        it.setForeground(4, QColor("#f5b301") if fav else QColor(140, 140, 150))
        it.setForeground(5, QColor("#ff7a2f") if pick else QColor(140, 140, 150))
        it.setTextAlignment(4, Qt.AlignCenter)
        it.setTextAlignment(5, Qt.AlignCenter)

    def _tree_clicked(self, it, col):
        if col not in (4, 5):
            return
        idx = it.data(0, Qt.UserRole)
        if isinstance(idx, int) and 0 <= idx < len(self.view):
            self._toggle_mark(it, self.view[idx][0], col == 5)

    def _toggle_mark(self, it, fid, pick):
        (self.stats.toggle_pick if pick else self.stats.toggle_fav)(fid)
        self._fav_cells(it, fid)                    # 只更新這一列；在「最愛」「主打」模式下，切換排序或搜尋時清單才會重新篩選

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        m = QMenu(self)
        if it is not None:
            idx = it.data(0, Qt.UserRole)
            if isinstance(idx, int) and 0 <= idx < len(self.view):
                fid = self.view[idx][0]
                m.addAction("☆ 移出最愛" if fid in self.stats.favs else "★ 加入最愛", lambda: self._toggle_mark(it, fid, False))
                m.addAction("取消主打" if fid in self.stats.picks else "🔥 設為主打", lambda: self._toggle_mark(it, fid, True))
                m.addSeparator()
        n = len(self.stats.picks)
        m.addAction("清空所有主打 (%d 首)" % n, self._clear_picks).setEnabled(n > 0)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _clear_picks(self):
        n = len(self.stats.picks)
        if n and QMessageBox.question(self, "清空主打", "要把 %d 首主打都取消嗎？\n(它們還是留在最愛裡)" % n) == QMessageBox.Yes:
            self.stats.clear_picks()
            self.apply_sort()

    # ---------------- 播放 ----------------
    def play_index(self, idx, auto=False):
        if not (isinstance(idx, int) and 0 <= idx < len(self.view)):
            return
        if not auto:
            self._finish_current(skipped=True)
        fid, path = self.view[idx]
        if self.mode == "video":
            self._save_mark("換影片")                      # 換影片之前，先記下上一部看到哪
            self._v_resume, self._v_resume_n, self._v_resume_t0 = None, 0, time.time()
        try:
            if self.mode == "video":
                url = QUrl.fromLocalFile(path)
                self._v_seek = None
                if self.vplayer.source() == url:          # 同一部再播一次 (單曲循環): 回到開頭
                    self.vplayer.setPosition(0)
                else:
                    self.vplayer.setSource(url)
                    mk = self.cfg["video_marks"].get(fid)
                    if mk and mk.get("pos", 0) > 5:
                        self._v_resume = mk["pos"]
                self.vplayer.play()
            else:
                self._music_load(path)
                pygame.mixer.music.play()
        except Exception as e:
            self.now_lbl.setText(f"無法播放: {os.path.basename(path)} ({e})")
            return
        self.cur, self.play_start, self.last_tick = (fid, path), 0.0, time.time()
        self._mark_ui()
        h = self.__dict__.setdefault("_play_hist", [])            # 播放紀錄: 亂跳時「上一首」要回到剛剛聽的那首，不是清單裡的鄰居
        if not h or h[-1] != fid:
            h.append(fid)
            del h[:-300]
        self.counted = self.paused = False
        self.pos = 0.0
        self.length = 0.0 if self.mode == "video" else track_length(path)      # 影片長度等播放器讀到再填
        self.tot_lbl.setText(fmt(self.length) if self.length else "--:--")
        self.seek.blockSignals(True)
        self.seek.setValue(0)
        self.seek.blockSignals(False)
        self.now_lbl.setText("正在播放: " + os.path.splitext(os.path.basename(path))[0])
        if getattr(self, "tray", None):
            self.tray.setToolTip(os.path.splitext(os.path.basename(path))[0][:60])
        self._slide_on_song()
        if self.mode == "video":
            self._v_highlight(path)
            self._hook_video_children()
            if VIDEO_OK and not self.search.hasFocus():
                self.video_view.setFocus()
        else:
            it = self.tree.topLevelItem(idx)
            if it:
                self.tree.setCurrentItem(it)
                self.tree.scrollToItem(it)

    def _music_load(self, path):
        """載入歌曲。預設先把整首讀進記憶體再播 (≤100MB)，播放中就不用再讀硬碟，
        遊戲讀地圖、下載、掃描搶硬碟的時候，音樂才不會頓。讀不進來就退回原本的邊讀邊播。"""
        if self.cfg.get("preload_audio", True):
            try:
                if os.path.getsize(path) <= 100 * 1024 * 1024:
                    with open(path, "rb") as f:
                        buf = io.BytesIO(f.read())
                    pygame.mixer.music.load(buf, os.path.splitext(path)[1].lstrip("."))
                    self._music_buf = buf                    # 要一直拿著，不然會被回收掉
                    return
            except Exception as e:
                LOG.warning("整首讀進記憶體失敗，改用邊讀邊播: %s (%s)", os.path.basename(path), e)
        self._music_buf = None
        pygame.mixer.music.load(path)

    def _finish_current(self, skipped):
        if self.cur and self.mode != "video" and not self.counted and skipped and self.play_start < SKIP_BEFORE_S:
            self.stats.add_skip(self.cur[0])

    def _build_drawer(self):
        inner = self._panel()
        outer = QVBoxLayout(inner)
        outer.setContentsMargins(0, 4, 0, 4)
        scroll = QScrollArea()                       # 內容變多時可以上下捲動，不會把視窗最小高度撐大
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;} QScrollArea>QWidget>QWidget{background:transparent;}")
        content = QWidget()
        content.setObjectName("dcontent")
        scroll.setWidget(content)
        outer.addWidget(scroll)
        v = QVBoxLayout(content)
        v.setContentsMargins(14, 8, 14, 8)
        v.setSpacing(6)
        t = QLabel("定時 / 報時")
        t.setObjectName("dtitle")
        v.addWidget(t)

        self.big_clock = QLabel("--:--:--")
        self.big_clock.setAlignment(Qt.AlignCenter)
        self.big_clock.setObjectName("bigclock")
        v.addWidget(self.big_clock)
        self.date_lbl = QLabel("")
        self.date_lbl.setAlignment(Qt.AlignCenter)
        self.date_lbl.setObjectName("sub")
        v.addWidget(self.date_lbl)
        v.addSpacing(8)

        # --- 天氣 ---
        v.addWidget(self._sec("天氣"))
        self.wx_place = QLabel("📍 尚未設定地區")
        self.wx_place.setObjectName("wxplace")
        self.wx_now = QLabel("")
        self.wx_now.setObjectName("wxnow")
        self.wx_now.setTextFormat(Qt.RichText)
        self.wx_range = QLabel("")
        self.wx_range.setWordWrap(True)
        self._wx_pi = 0                       # 目前輪到第幾段預報
        self._wx_rot = QTimer(self)
        self._wx_rot.timeout.connect(self._wx_rotate)
        self._wx_rot.start(5000)             # 每 5 秒換下一段
        self.wx_days = QLabel("")
        self.wx_days.setObjectName("sub")
        for w in (self.wx_place, self.wx_now, self.wx_range, self.wx_days):
            v.addWidget(w)
        rw = QHBoxLayout()
        wb = QPushButton("☁ 天氣設定…")
        wb.clicked.connect(self.open_weather)
        rf = QPushButton("⟳")
        rf.setFixedWidth(40)
        rf.setToolTip("立即更新天氣")
        rf.clicked.connect(lambda: (setattr(self, "_wx_err", ""), self.refresh_weather(True)))
        rw.addWidget(wb, 1)
        rw.addWidget(rf)
        v.addLayout(rw)
        v.addWidget(link_label("", "https://opendata.cwa.gov.tw/", "資料: 中央氣象署"))
        v.addSpacing(8)


        # --- 定時停止 ---
        v.addWidget(self._sec("定時停止播放"))
        self.sl_min = NumBox(30, 1, 720)
        self.sl_at = QLineEdit((datetime.datetime.now() + datetime.timedelta(hours=1)).strftime("%H:00"))
        self.sl_at.setInputMask("00:00"); self.sl_at.setFixedWidth(70)
        self.sl_cnt = NumBox(3, 1, 999)
        self.btn_min, self.st_min = self._timer_row(v, self.sl_min, "分鐘後停止", self._toggle_min_timer)
        self.btn_at, self.st_at = self._timer_row(v, QLabel("到"), self.sl_at, self._toggle_at_timer, "停止")
        self.btn_cnt, self.st_cnt = self._timer_row(v, self.sl_cnt, "首播完後停止", self._toggle_cnt_timer)
        self.stop_at = None          # epoch 秒: 倒數/指定時間 到就停止
        self.stop_after_songs = 0    # 剩餘首數 (0=未啟用)
        v.addSpacing(8)

        # --- 語音報時 ---
        v.addWidget(self._sec("語音報時"))
        self.cb_hour = QCheckBox("整點報時")
        self.cb_half = QCheckBox("半點報時")
        self.cb_ampm = QCheckBox("加上 上午／下午／晚上")
        self.cb_hour.setChecked(self.cfg["chime_hour"])
        self.cb_half.setChecked(self.cfg["chime_half"])
        self.cb_ampm.setChecked(self.cfg["chime_ampm"])
        for cb, key in ((self.cb_hour, "chime_hour"), (self.cb_half, "chime_half"), (self.cb_ampm, "chime_ampm")):
            cb.toggled.connect(lambda on, k=key: (self.cfg.__setitem__(k, on), save_cfg(self.cfg)))
            v.addWidget(cb)
        self.cb_daily = QCheckBox("7點/12點/19點 報天氣與降雨機率")
        self.cb_daily.setToolTip("每天早上7點、中午12點、晚上7點，報時間後接著報氣溫、天氣狀況、降雨機率。需要先在「☁ 天氣設定」選好地區；就算「整點報時」沒勾也會報。")
        self.cb_daily.setChecked(self.cfg["wx_daily"])
        self.cb_daily.toggled.connect(lambda on: (self.cfg.__setitem__("wx_daily", on), save_cfg(self.cfg)))
        v.addWidget(self.cb_daily)
        self.cb_wx = QCheckBox("報時時一併報氣溫")
        self.cb_wx.setChecked(self.cfg["chime_weather"])
        self.cb_wx.toggled.connect(lambda on: (self.cfg.__setitem__("chime_weather", on), save_cfg(self.cfg)))
        v.addWidget(self.cb_wx)
        v.addWidget(self._sec("聲音 (只列女聲)"))
        self.voice_cb = QComboBox()
        self.voice_cb.addItem(VOICE_AUTO)
        if edge_available():
            for k in EDGE_VOICES:
                self.voice_cb.addItem(k)
        self.voice_cb.currentTextChanged.connect(lambda t: (self.cfg.__setitem__("voice", "" if t == VOICE_AUTO else t), save_cfg(self.cfg)))
        v.addWidget(self.voice_cb)
        rr = QHBoxLayout()
        rr.addWidget(QLabel("語速"))
        self.rate_sl = QSlider(Qt.Horizontal)
        self.rate_sl.setRange(-5, 5)
        self.rate_sl.setValue(int(self.cfg["voice_rate"]))
        self.rate_lbl = QLabel("")
        self.rate_lbl.setObjectName("sub")
        self.rate_sl.valueChanged.connect(self._rate_changed)
        rr.addWidget(self.rate_sl, 1)
        rr.addWidget(self.rate_lbl)
        v.addLayout(rr)
        self._rate_changed(self.rate_sl.value())
        b = QPushButton("🔊 試聽目前時間")
        b.clicked.connect(lambda: self._announce(test=True))
        v.addWidget(b)
        self.speak_lbl = QLabel("")
        self.speak_lbl.setObjectName("sub")
        self.speak_lbl.setWordWrap(True)
        v.addWidget(self.speak_lbl)
        v.addStretch(1)

        self.speaker = Speaker()
        self.speaker.done.connect(self._speak_done)
        self.speaker.voices.connect(self._voices_loaded)
        self.speaker.list_voices()
        self._speaking = False
        self._duck_restore = None
        now = datetime.datetime.now()
        self._last_chime = (now.date(), now.hour, 0 if now.minute < 30 else 30)     # 啟動當下那個時段不報
        self.net = Net()
        self.net.res.connect(self._net_result)
        self.weather, self._wx_busy, self._wx_err, self._wx_dlg = None, False, "", None
        self._wx_next = time.time() + 3               # 開啟後幾秒就先抓一次天氣
        self._show_weather()
        return inner

    def _rate_changed(self, val):
        self.cfg["voice_rate"] = int(val)
        self.rate_lbl.setText("標準" if val == 0 else (f"快 {val}" if val > 0 else f"慢 {-val}"))

    def _voices_loaded(self, names):
        """Windows 內建女聲偵測完成: 加進選單，並選回上次用的聲音。"""
        for n in names:
            if self.voice_cb.findText(n) < 0:
                self.voice_cb.addItem(n)
        cur = self.cfg.get("voice", "")
        i = self.voice_cb.findText(cur) if cur else 0
        self.voice_cb.blockSignals(True)
        self.voice_cb.setCurrentIndex(max(i, 0))
        self.voice_cb.blockSignals(False)
        self._have_sapi_female = bool(names)

    def _sec(self, txt):
        l = QLabel(txt)
        l.setObjectName("sub")
        return l

    def _timer_row(self, v, w1, w2, fn, suffix=None):
        row = QHBoxLayout()
        row.addWidget(w1)
        if isinstance(w2, str):
            suffix, w2 = w2, None
        if w2:
            row.addWidget(w2)
        if suffix:
            row.addWidget(QLabel(suffix))
        row.addStretch(1)
        b = QPushButton("開始")
        b.setFixedWidth(64)
        b.clicked.connect(fn)
        row.addWidget(b)
        v.addLayout(row)
        st = QLabel("")
        st.setObjectName("sub")
        v.addWidget(st)
        return b, st

    def _toggle_drawer(self):
        if self.mode == "video":                       # 影片模式和音樂模式各自記各自的抽屜開關
            self._vdrawer_open = not self._vdrawer_open
        else:
            self.cfg["drawer_open"] = not self.cfg["drawer_open"]
        self._apply_drawer()

    def _apply_drawer(self, animate=True):
        on = self._vdrawer_open if self.mode == "video" else self.cfg["drawer_open"]
        self.drawer.slide(on, animate)
        self.clock_btn.setProperty("rep", "1" if on else "0")
        self.clock_btn.style().unpolish(self.clock_btn)
        self.clock_btn.style().polish(self.clock_btn)

    # ---- 定時停止 ----
    def _cancel_timers(self):
        self.stop_at = None
        self.stop_after_songs = 0
        for b, st in ((self.btn_min, self.st_min), (self.btn_at, self.st_at), (self.btn_cnt, self.st_cnt)):
            b.setText("開始")
            st.setText("")

    def _toggle_min_timer(self):
        if self.btn_min.text() == "取消":
            self._cancel_timers()
            return
        self._cancel_timers()
        self.stop_at = time.time() + self.sl_min.value() * 60
        self.btn_min.setText("取消")

    def _toggle_at_timer(self):
        if self.btn_at.text() == "取消":
            self._cancel_timers()
            return
        try:
            hh, mm = (int(x) for x in self.sl_at.text().split(":"))
            assert 0 <= hh < 24 and 0 <= mm < 60
        except Exception:
            self.st_at.setText("請輸入 00:00 ~ 23:59")
            return
        self._cancel_timers()
        now = datetime.datetime.now()
        tgt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if tgt <= now:
            tgt += datetime.timedelta(days=1)
        self.stop_at = tgt.timestamp()
        self.btn_at.setText("取消")

    def _toggle_cnt_timer(self):
        if self.btn_cnt.text() == "取消":
            self._cancel_timers()
            return
        self._cancel_timers()
        self.stop_after_songs = self.sl_cnt.value()
        self.btn_cnt.setText("取消")

    def _timed_stop(self, why):
        """時間到 / 首數到: 淡出後停止播放"""
        self._cancel_timers()
        try:
            pygame.mixer.music.fadeout(3000)
        except Exception:
            pass
        if self.vplayer:
            self.vplayer.stop()
        self.cur = None
        self.paused = False
        self.now_lbl.setText(f"({why}，已停止播放)")

    # ---- 時鐘 / 報時 ----
    def _clock_tick(self):
        self._slide_tick()
        self._wx_tick()
        dt = datetime.datetime.now()
        self.clock_btn.setText("⏱ " + dt.strftime("%H:%M"))
        self.big_clock.setText(dt.strftime("%H:%M:%S"))
        self.date_lbl.setText(dt.strftime("%Y-%m-%d") + " 週" + WEEK[dt.weekday()])
        # 定時停止: 倒數 / 指定時間
        if self.stop_at is not None:
            left = int(self.stop_at - time.time())
            if left <= 0:
                self._timed_stop("時間到")
            else:
                txt = f"剩餘 {fmt(left)}"
                (self.st_min if self.btn_min.text() == "取消" else self.st_at).setText(txt)
        if self.stop_after_songs:
            self.st_cnt.setText(f"還會播完 {self.stop_after_songs} 首")
        # 整點 / 半點報時
        # 每個「整點/半點」只報一次；就算那一秒剛好被卡住，1 分鐘內補上也照報
        slot_min = 0 if dt.minute in (0, 1) else 30 if dt.minute in (30, 31) else None
        if slot_min is not None:
            key = (dt.date(), dt.hour, slot_min)
            if key != self._last_chime:
                self._last_chime = key
                daily = bool(self.cfg["wx_daily"]) and slot_min == 0 and dt.hour in (7, 12, 19)
                if daily or (slot_min == 0 and self.cfg["chime_hour"]) or (slot_min == 30 and self.cfg["chime_half"]):
                    self._announce(daily=daily)

    def _time_text(self, dt):
        h12 = dt.hour % 12 or 12
        pre = ""
        if self.cfg["chime_ampm"]:
            h = dt.hour
            pre = "凌晨" if h < 5 else "上午" if h < 12 else "中午" if h == 12 else "下午" if h < 18 else "晚上"
        if dt.minute == 0:
            return f"現在是{pre}{h12}點"
        if dt.minute == 30:
            return f"現在是{pre}{h12}點半"
        return f"現在是{pre}{h12}點{dt.minute}分"        # 只有「試聽」會走到這裡

    def _announce(self, test=False, daily=False):
        if self._speaking:
            if time.time() - getattr(self, "_speak_t0", 0) < 45:
                return
            # 上一次播報卡住超過 45 秒 (線上語音沒回應等): 當作失敗，這次照常播
        self._speaking = True
        self._speak_t0 = time.time()
        # 報時時把音樂壓低，講完再恢復
        try:
            self._set_play_vol(self.cfg["volume"] / 100 * 0.25)
        except Exception:
            pass
        text = self._time_text(datetime.datetime.now()) + self._weather_phrase(full=daily)
        note = ""
        if (self.cfg["chime_weather"] or daily) and not self._weather_phrase(full=daily):
            if not (self.cfg["weather_name"] or "").strip():
                note = "\n(還沒設定地區名稱，所以只報時間)" if self._has_place() else "\n(還沒設定地區，所以只報時間；可按「☁ 天氣設定」)"
            elif not self.weather:
                note = "\n(天氣還沒讀到，這次只報時間)"
            else:
                note = "\n(氣象資料太舊，這次只報時間)"
        self.speak_lbl.setText("播報: " + text + note)
        self.speaker.speak(text, self.cfg.get("voice", ""), int(self.cfg.get("voice_rate", 0)))

    def _speak_done(self, code):
        self._speaking = False
        try:
            self._set_play_vol(self.cfg["volume"] / 100)
        except Exception:
            pass
        if code == 5:
            self.speak_lbl.setText("線上女聲連不上，這次改用 Windows 內建女聲。")
        elif code == 3:
            self.speak_lbl.setText("找不到中文女聲。請到 Windows 設定 > 時間與語言 > 語音，安裝「中文(台灣)」語音；或安裝 edge-tts 使用線上女聲。")
        elif code != 0:
            self.speak_lbl.setText("語音播報失敗 (需要 Windows 內建 PowerShell 與語音功能)。")

    # ---------------- 天氣 ----------------
    def open_weather(self):
        self._wx_dlg = WeatherDialog(self)
        self._wx_dlg.exec()
        self._wx_dlg = None

    def _net_result(self, tag, out):
        if tag == "wx":
            self._weather_done(out)
        elif self._wx_dlg is not None:
            self._wx_dlg.on_net(tag, out)

    def _has_place(self):
        return self.cfg["weather_lat"] is not None and self.cfg["weather_lon"] is not None

    def refresh_weather(self, force=False):
        if not self._has_place():
            self._show_weather()
            return
        if self._wx_busy:
            return
        _SRC_HINT[0] = (self.cfg.get("update_src") or "").strip()
        self._wx_busy = True
        self.net.run("wx", fetch_weather, float(self.cfg["weather_lat"]), float(self.cfg["weather_lon"]), bool(force))

    def _weather_done(self, out):
        self._wx_busy = False
        kind, val = out
        if kind == "ok":
            self.weather, self._wx_err = val, ""
            if not (self.cfg["weather_name"] or "").strip() and val.get("place"):      # 自動定位後名稱是空的: 用氣象站的縣市/鄉鎮補上
                self.cfg["weather_name"] = val["place"]
                save_cfg(self.cfg)
                if self._wx_dlg is not None:
                    self._wx_dlg.name.setText(val["place"])
            self._wx_next = time.time() + 1800          # 每 30 分鐘更新一次
        else:
            self._wx_err = val
            self._wx_next = time.time() + 300           # 失敗: 5 分鐘後再試
        self._show_weather()

    def _wx_tick(self):
        if self._has_place() and not self._wx_busy and time.time() >= self._wx_next:
            self._wx_next = time.time() + 60            # 先擋一下，避免重複觸發；結果回來會重設
            self.refresh_weather()

    def _show_weather(self):
        name = (self.cfg["weather_name"] or "").strip()
        if not self._has_place():
            self.wx_place.setText("📍 尚未設定地區")
            self.wx_now.setText("")
            self.wx_range.setText("按下面「☁ 天氣設定」選擇地區")
            self.wx_days.setText("")
            return
        self.wx_place.setText("📍 " + (name or "(未命名地區)"))
        wx = self.weather
        if not wx:
            self.wx_now.setText("")
            self.wx_range.setText(("⚠️ 讀取失敗: " + self._wx_err + "\n稍後會自動重試") if self._wx_err else "讀取天氣中...")
            self.wx_days.setText("")
            return

        t = wx.get("temp")
        warn = ""
        dts = wx.get("data_ts")
        if dts and time.time() - dts > 90 * 60:           # 倉庫那邊的資料超過 1.5 小時沒更新: 直接標出資料時間，不要讓人以為是即時的
            warn = f"<br><span style='font-size:12px; font-weight:normal'>⚠ 資料時間 {datetime.datetime.fromtimestamp(dts).strftime('%m/%d %H:%M')} (較舊)</span>"
        self.wx_now.setText(f"{wx_icon(wx.get('code'))} {('?' if t is None else round(t))}°C"
                            f"<br><span style='font-size:13px; font-weight:normal'>{wx.get('text') or wx_text(wx.get('code'))}</span>" + warn)
        self._wx_pi = 0
        self._render_wx_range()
        if wx.get("periods"):
            self.wx_days.setText("")                       # 時段已經包含明天，不重複顯示
        else:
            names = ("今天", "明天", "後天")
            self.wx_days.setText("\n".join(
                f"{names[i]} {_deg(d['tmin'])}~{_deg(d['tmax'])}　{wx_icon(d['code'])} {d.get('text') or wx_text(d['code'])}"
                for i, d in enumerate(wx["days"][1:3], start=1)))

    def _render_wx_range(self):
        wx = self.weather
        items = wx_items(wx) if wx else []
        if not items:
            return
        i = self._wx_pi % len(items)
        it = items[i]
        line = f"{it['label']}　{wx_icon(it.get('code'))} {it.get('text') or wx_text(it.get('code'))}\n{_deg(it.get('tmin'))} ~ {_deg(it.get('tmax'))}"
        if it.get("pop") is not None:
            line += f"　降雨機率 {round(it['pop'])}%"
        if len(items) > 1:
            line += "　" + "".join("●" if k == i else "○" for k in range(len(items)))
        self.wx_range.setText(line)

    def _wx_rotate(self):
        if self.weather and self._has_place():
            self._wx_pi += 1
            self._render_wx_range()

    @staticmethod
    def _deg_words(n):
        return f"零下{-n}度" if n < 0 else f"{n}度"

    def _weather_phrase(self, full=False):
        """報時後面接的氣溫那一句，例如「，二崙鄉今天氣溫22度到28度」。沒設定地區、或沒讀到天氣就回傳空字串。"""
        if not (self.cfg["chime_weather"] or full):
            return ""
        wx, name = self.weather, (self.cfg["weather_name"] or "").strip()
        if not wx or not name or time.time() - wx["ts"] > 7200:
            return ""
        if wx.get("data_ts") and time.time() - wx["data_ts"] > 6 * 3600:      # 倉庫資料超過 6 小時沒更新，不報以免報到舊資料
            return ""
        if full:
            its = wx_items(wx)
            p = its[0] if its else None
            if p and wx.get("periods") and p.get("tmin") is not None and p.get("tmax") is not None:
                lo, hi = round(p["tmin"]), round(p["tmax"])
                rng = self._deg_words(hi) if lo == hi else f"{self._deg_words(lo)}到{self._deg_words(hi)}"
                s = f"，{name}{p['label']}氣溫{rng}，{p.get('text') or wx_text(p.get('code'))}"
                if p.get("pop") is not None:
                    s += f"，降雨機率百分之{round(p['pop'])}"
                return s
        d = wx["days"][0]
        if d["tmin"] is not None and d["tmax"] is not None:
            lo, hi = round(d["tmin"]), round(d["tmax"])
            rng = self._deg_words(hi) if lo == hi else f"{self._deg_words(lo)}到{self._deg_words(hi)}"
        elif wx.get("temp") is not None:
            rng = self._deg_words(round(wx["temp"]))
        else:
            return ""
        s = f"，{name}今天氣溫{rng}"
        if full or self.cfg["chime_weather_extra"]:
            s += f"，{d.get('text') or wx_text(d['code'])}"
            if d.get("pop") is not None and (full or d["pop"] >= 20):       # 每天固定報天氣時，降雨機率一定要報 (0% 也報)
                s += f"，降雨機率百分之{round(d['pop'])}"
        return s

    def _toggle_tools(self):
        self.cfg["tools_open"] = not self.cfg["tools_open"]
        save_cfg(self.cfg)
        self._apply_tools(animate=True)

    def _apply_tools(self, animate=False):
        on = bool(self.cfg["tools_open"])
        box = self.tools_box
        self.tools_bar.setText("▼" if on else "▲")
        self.tools_bar.setToolTip("收起下面的按鈕，讓資料夾清單變高" if on else "展開下面的按鈕")
        a = getattr(self, "_tools_anim", None)
        if a is not None:
            a.stop()
        if not animate:
            box.setMaximumHeight(16777215 if on else 0)
            box.setVisible(on)
            return
        full = max(box.layout().sizeHint().height(), 1)
        self._tools_anim = a = QVariantAnimation(self)
        a.setDuration(220)
        a.setEasingCurve(QEasingCurve.OutCubic)
        a.valueChanged.connect(lambda v: box.setMaximumHeight(int(v)))
        if on:
            box.setMaximumHeight(0)
            box.setVisible(True)
            a.setStartValue(0)
            a.setEndValue(full)
            a.finished.connect(lambda: box.setMaximumHeight(16777215))
        else:
            a.setStartValue(box.height())
            a.setEndValue(0)
            a.finished.connect(lambda: box.setVisible(False))
        a.start()

    def _toggle_folders(self):
        self.cfg["folders_open"] = not self.cfg["folders_open"]
        self._apply_folders_open()

    def _apply_folders_open(self):
        on = self.cfg["folders_open"] and self.mode != "video"
        self.fold_btn.setVisible(self.mode != "video")
        self.left_panel.setVisible(on)      # 收起後，右邊的區塊會自動往左擴張填滿
        self.fold_btn.setToolTip("收起資料夾面板" if on else "展開資料夾面板")
        self.fold_btn.setProperty("rep", "1" if on else "0")
        self.fold_btn.style().unpolish(self.fold_btn)
        self.fold_btn.style().polish(self.fold_btn)

    def _cycle_repeat(self):
        # 不循環 -> 按1下:全部循環 -> 按2下:單曲循環 -> 按3下:回到不循環
        self.cfg["repeat"] = (self.cfg["repeat"] + 1) % 3
        self._update_repeat_ui()

    def _update_repeat_ui(self):
        m = self.cfg["repeat"]
        self.rep_btn.setText(("🔁 不循環", "🔁 全部循環", "🔂 單曲循環")[m])
        self.rep_btn.setToolTip("重複播放: 按1下=全部循環，按2下=單曲循環，再按=關閉")
        self.rep_btn.setProperty("rep", str(m))
        self.rep_btn.style().unpolish(self.rep_btn)
        self.rep_btn.style().polish(self.rep_btn)

    def _auto_next(self):
        """歌曲自然播完時呼叫 (手動按上一首/下一首不受單曲循環影響)"""
        if self.stop_after_songs:
            self.stop_after_songs -= 1
            if self.stop_after_songs == 0:
                self._timed_stop("已播完設定的首數")
                return
        idx = self._cur_index()
        m = self.cfg["repeat"]
        if m == 2 and idx >= 0:
            self.play_index(idx, auto=True)
            return
        if m == 0 and idx == len(self.view) - 1 and not self.shuffle_cb.isChecked():
            self.cur = None            # 清單播完，停止
            self.now_lbl.setText("(清單播放完畢)")
            self._set_fullscreen(False)
            return
        self.next()

    def _cur_index(self):
        for i, (fid, _) in enumerate(self.view):
            if self.cur and fid == self.cur[0]:
                return i
        return -1

    def next(self):
        if not self.view:
            return
        if self.shuffle_cb.isChecked():
            self.play_index(self._shuffle_pick())
        else:
            self.play_index((self._cur_index() + 1) % len(self.view))

    # 亂跳的狀態: off=照順序 (按鈕不亮)；其餘 = 亮起，各種抽法
    SHUF_NAMES = {"off": "➡ 照順序", "even": "🔀 平均亂跳", "hot": "🔥 常聽優先", "cold": "🧊 冷門優先", "explore": "🧭 探索"}
    SHUF_TIPS = {"off": "照清單順序播", "even": "每首機率一樣，整份清單播過一輪才重來",
                 "hot": "常聽的歌比較容易被抽到", "cold": "不常聽的歌比較容易被抽到",
                 "explore": "平常偏常聽，但每隔幾首就穿插一首冷門 / 沒聽過的歌"}

    def _shuf_state(self):
        """目前的亂跳狀態。影片模式只有 照順序 / 平均亂跳"""
        if not self.cfg["shuffle"]:
            return "off"
        return "even" if self.mode == "video" else self.cfg["shuffle_mode"]

    def _shuf_states(self):
        return ["off", "even"] if self.mode == "video" else ["off", "even", "hot", "cold", "explore"]

    def _shuf_label(self):
        st = self._shuf_state()
        self.shuffle_cb.setText(self.SHUF_NAMES[st])
        self.shuffle_cb.setToolTip(
            "目前狀態：" + self.SHUF_NAMES[st] + "\n" + self.SHUF_TIPS[st] + "\n按一下換下一種" + ("" if self.mode == "video" else "，按右鍵可以直接選 / 從冷門歌開始播") +
            "\n亮起 = 亂跳：先點選一首歌再按，就從那首開始；什麼都沒選就直接隨機挑一首")

    def _shuf_set(self, st):
        """切到某個狀態 (按鈕、右鍵選單共用)"""
        on = st != "off"
        if on:
            self.cfg["shuffle_mode"] = st
        self._shuf_bag, self._shuf_recent = [], []
        save_cfg(self.cfg)
        if self.shuffle_cb.isChecked() != on:
            self.shuffle_cb.setChecked(on)              # 會觸發 _shuffle_toggled (沒在播時順便開始播)
        self._shuf_label()

    def _shuf_cycle(self):
        sts = self._shuf_states()
        cur = self._shuf_state()
        self._shuf_set(sts[(sts.index(cur) + 1) % len(sts)] if cur in sts else sts[1])

    def _shuf_menu(self, pos):
        m = QMenu(self)
        cur = self._shuf_state()
        for st in self._shuf_states():
            m.addAction(("✔ " if st == cur else "\u3000") + self.SHUF_NAMES[st] + "　" + self.SHUF_TIPS[st], lambda k=st: self._shuf_set(k))
        if self.mode != "video":
            m.addSeparator()
            m.addAction("📉 從最冷門的歌開始依序播", self.play_cold)
        m.exec(self.shuffle_cb.mapToGlobal(pos))

    def _shuffle_pick(self):
        """亂跳挑下一首 (回傳在 self.view 裡的位置)。
        even = 洗牌袋: 每首機率一樣，整份清單每首都播過一輪才重來。
        hot / cold = 加權抽籤 (常聽 / 不常聽的比較容易中)，但最近播過的幾首先排除，才不會一直回到同一首。"""
        cur = self._cur_index()
        ids = [fid for fid, _ in self.view]
        cur_id = self.view[cur][0] if cur >= 0 else None
        mode = "even" if self.mode == "video" else self.cfg["shuffle_mode"]     # 影片模式一律平均抽
        if mode == "even" or len(ids) < 3:
            have = set(ids)
            bag = [f for f in getattr(self, "_shuf_bag", []) if f in have]     # 清單變了就把不在清單裡的拿掉
            if not bag:
                bag = [f for f in ids if f != cur_id] or ids[:]
                random.shuffle(bag)
            self._shuf_bag = bag
            fid = bag.pop()
        else:
            recent = getattr(self, "_shuf_recent", [])
            keep = min(len(ids) // 4, 30)                                       # 最近播過的這幾首先不抽
            block = set(recent[-keep:] if keep else []) | {cur_id}
            pool = [f for f in ids if f not in block] or [f for f in ids if f != cur_id] or ids
            plays = {f: self.stats.info(f)[0] for f in pool}
            if mode == "explore":                                               # 探索: 大約 3 首裡有 1 首走冷門路線，其餘偏常聽
                mode = "cold" if random.random() < 0.34 else "hot"
            if mode == "hot":
                w = [1 + plays[f] for f in pool]
            else:
                w = [1.0 / (1 + plays[f]) for f in pool]
            fid = random.choices(pool, weights=w)[0]
            self._shuf_recent = (recent + [fid])[-60:]
        for i, (f, _) in enumerate(self.view):
            if f == fid:
                return i
        return 0

    def _shuffle_toggled(self, on):
        """亂跳按亮 = 隨機播放。正在播就繼續播、下一首起隨機；還沒播的話: 有選歌就從那首開始，沒選就隨機挑一首"""
        self.cfg["shuffle"] = on
        self._shuf_bag, self._shuf_recent = [], []
        self._shuf_label()
        if not on or self.cur or not self.view:
            return
        if self.mode == "video":
            it = self.vtree.currentItem()
            picked = it is not None and it.data(0, Qt.UserRole + 2) == "file"
        else:
            picked = self.tree.currentItem() is not None
        if picked:
            self.toggle()                 # 從選到的那首開始
        else:
            self.next()                   # 沒選歌: 直接隨機挑一首

    def play_cold(self):
        """從不常聽的歌開始播: 切到冷門榜、關掉亂跳，從最冷門的第一首依序播下去"""
        if not self.tracks:
            self.now_lbl.setText("清單是空的，請先勾選音樂資料夾")
            return
        self.search.setText("")
        self.shuffle_cb.setChecked(False)
        if self.sort_cb.currentText() != COLD_SORT:
            self.sort_cb.setCurrentText(COLD_SORT)      # 會觸發 _sort_changed -> 重新排序
        else:
            self.apply_sort()
        self.play_index(0)

    def random_play(self):
        """按下去: 開啟隨機模式並立刻隨機挑一首播，之後自動一直隨機播"""
        if not self.view:
            self.now_lbl.setText("清單是空的，請先勾選音樂資料夾")
            return
        self.shuffle_cb.setChecked(True)
        self.next()

    def prev(self):
        if not self.view:
            return
        if self.shuffle_cb.isChecked():
            h = getattr(self, "_play_hist", [])
            if h and self.cur and h[-1] == self.cur[0]:
                h.pop()                                           # 目前這首
            while h:
                fid = h.pop()                                     # 往回找最近一首還在清單裡的 (play_index 會再把它記回去)
                for i, (f, _) in enumerate(self.view):
                    if f == fid:
                        self.play_index(i)
                        return
        self.play_index((self._cur_index() - 1) % len(self.view))

    def toggle(self):
        if not self.cur:
            if self.mode == "video":
                it = self.vtree.currentItem()
                p = it.data(0, Qt.UserRole) if it is not None and it.data(0, Qt.UserRole + 2) == "file" else None
                self.play_index(next((i for i, (_, vp) in enumerate(self.view) if vp == p), 0))
                return
            it = self.tree.currentItem()
            self.play_index(it.data(0, Qt.UserRole) if it else 0)
            return
        if self.paused:
            if self.mode == "video":
                self.vplayer.play()
            else:
                pygame.mixer.music.unpause()
            self.last_tick = time.time()
        else:
            if self.mode == "video":
                self.vplayer.pause()
                self._save_mark("暫停")
            else:
                pygame.mixer.music.pause()
        self.paused = not self.paused

    # ---------------- 影片清單 (資料夾可展開、可勾選、可拖進來) ----------------
    # ---------------- 影片排序 (名稱 / 檔案大小 大→小 / 小→大) ----------------
    def _v_size(self, p):
        v = self._v_sz.get(p)
        if v is None:
            try:
                v = os.path.getsize(p)
            except OSError:
                v = 0
            self._v_sz[p] = v
        return v

    def _v_ctime(self, p):
        """檔案的「建立日期」(Windows: 這個檔案出現在這顆硬碟的時間；複製 / 下載進來的檔案就是那一刻)"""
        k = ("ct", p)
        v = self._v_sz.get(k)
        if v is None:
            v = self._v_sz[k] = added_time(p)
        return v

    def _v_sorted(self, vids):
        """vids 是 [(檔名, 路徑)]。名稱模式維持原本順序；大小模式依檔案大小排 (大小一樣的再依名稱)"""
        mode = self.cfg["video_sort"]
        if mode == "name":
            return list(vids)
        if mode.startswith("ctime"):
            return sorted(vids, key=lambda v: (self._v_ctime(v[1]), v[0].lower()), reverse=(mode == "ctime_desc"))
        return sorted(vids, key=lambda v: (self._v_size(v[1]), v[0].lower()), reverse=(mode == "size_desc"))

    def _v_sort_label(self):
        short = {"name": "名稱", "size_desc": "大小(大→小)", "size_asc": "大小(小→大)",
                 "ctime_desc": "建立日期(新→舊)", "ctime_asc": "建立日期(舊→新)"}
        self.v_sort_btn.setText("排序：" + short[self.cfg["video_sort"]] + " ▾")

    def _v_sort_menu(self):
        m = QMenu(self)
        for key, label in V_SORTS:
            m.addAction(("✔ " if self.cfg["video_sort"] == key else "\u3000") + label, lambda k=key: self._v_set_sort(k))
        m.exec(self.v_sort_btn.mapToGlobal(QPoint(0, self.v_sort_btn.height())))

    def _v_dec_menu(self):
        cur = self.cfg.get("v_backend", "")
        now = os.environ.get("QT_MEDIA_BACKEND") or "Qt 預設"
        m = QMenu(self)
        a = m.addAction("目前使用: " + now)
        a.setEnabled(False)
        m.addSeparator()
        for key, label in (("", "Qt 預設"), ("ffmpeg", "FFmpeg"), ("windows", "Windows 內建 (Media Foundation)")):
            m.addAction(("✔ " if cur == key else "\u3000") + label, lambda k=key: self._v_set_backend(k))
        a = m.addAction("改完要重新開啟程式才會生效")
        a.setEnabled(False)
        m.exec(self.v_dec_btn.mapToGlobal(QPoint(0, self.v_dec_btn.height())))

    def _v_set_backend(self, key):
        if key == self.cfg.get("v_backend", ""):
            return
        self.cfg["v_backend"] = key
        save_cfg(self.cfg)
        QMessageBox.information(self, "影片解碼", "已改成「%s」。\n請把程式完全關閉 (系統匣的圖示也要「結束」) 再重新開啟才會生效。\n\n"
                                "怎麼比較哪個快: 拖進度條跳轉後，記錄檔裡會有一行「影片跳轉: 到 … 花了 … 秒」。" % (key or "Qt 預設"))

    def _v_set_sort(self, key):
        if key == self.cfg["video_sort"]:
            return
        self.cfg["video_sort"] = key
        save_cfg(self.cfg)
        self._v_sort_label()
        self._v_reload()                      # 重建清單 (勾選、展開狀態都會保留)；播放順序也跟著新的排列走

    def _v_fid(self, p):
        return hashlib.md5(p.encode("utf-8", "ignore")).hexdigest()       # 影片很大，不讀檔內容，用路徑當編號

    def _v_make(self, kind, path, name, count=0):
        it = QTreeWidgetItem()
        it.setData(0, Qt.UserRole, path)
        it.setData(0, Qt.UserRole + 1, name)
        it.setData(0, Qt.UserRole + 2, kind)          # file / dir / root / files
        it.setData(0, Qt.UserRole + 3, count)
        if not path.startswith("::"):
            it.setToolTip(0, path)
        fl = it.flags() | Qt.ItemIsUserCheckable
        if kind == "file":
            it.setText(0, name)
        else:
            fl |= Qt.ItemIsAutoTristate               # 勾資料夾 = 底下全勾，只勾一部分 = 半勾
        it.setFlags(fl)
        it.setCheckState(0, Qt.Checked)
        return it

    def _v_collect(self, folder, depth=0):
        """掃資料夾: 回傳 (子資料夾們, 影片們, 影片總數)；裡面完全沒有影片就回 None"""
        try:
            ents = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            return None
        dirs, vids, total = [], [], 0
        for e in ents:
            try:
                if e.is_dir(follow_symlinks=False):
                    if self._is_locked_path(e.path):
                        continue
                    sub = self._v_collect(e.path, depth + 1) if depth < 12 else None
                    if sub:
                        dirs.append((e.name, e.path, sub))
                        total += sub[2]
                elif e.name.lower().endswith(VIDEO_EXTS) and e.is_file():
                    vids.append((e.name, e.path))
            except OSError:
                pass
        total += len(vids)
        return (dirs, vids, total) if total else None

    def _v_leaf(self, parent, path, name, off):
        f = self._v_make("file", path, name)
        mode = self.cfg["video_sort"]                       # 依大小 / 建立日期排序時，名字後面顯示大小 / 日期，才看得出排得對不對
        if mode.startswith("size"):
            f.setText(0, f"{name}   ·  {human_size(self._v_size(path))}")
        elif mode.startswith("ctime"):
            f.setText(0, f"{name}   ·  {time.strftime('%Y-%m-%d %H:%M', time.localtime(self._v_ctime(path)))}")
        parent.addChild(f)
        if path in off:
            f.setCheckState(0, Qt.Unchecked)
        self._v_items[path] = f

    def _v_fill(self, parent, data, off):
        dirs, vids, _ = data
        for name, path, sub in dirs:
            d = self._v_make("dir", path, name, sub[2])
            parent.addChild(d)
            self._v_fill(d, sub, off)
        for name, path in self._v_sorted(vids):
            self._v_leaf(parent, path, os.path.splitext(name)[0], off)

    def _v_dirs(self):
        st = [self.vtree.topLevelItem(i) for i in range(self.vtree.topLevelItemCount())]
        while st:
            it = st.pop()
            if it.data(0, Qt.UserRole + 2) != "file":
                yield it
                st.extend(it.child(i) for i in range(it.childCount()))

    def _v_label(self, it):
        kind = it.data(0, Qt.UserRole + 2)
        if kind == "file":
            return
        arrow = "▾" if it.isExpanded() else "▸"
        warn = "   ⚠ 找不到這個資料夾" if kind == "root" and not os.path.isdir(it.data(0, Qt.UserRole)) else ""
        it.setText(0, f"{arrow} 📁 {it.data(0, Qt.UserRole + 1)}  ({it.data(0, Qt.UserRole + 3)}){warn}")

    def _v_reload(self):
        """重新掃描影片資料夾，重建清單 (勾選狀態、展開狀態都會保留)"""
        if self.cfg["video_open"] is None:
            self._v_open |= set(self.cfg["video_folders"])        # 第一次: 頂層資料夾預設展開
            self.cfg["video_open"] = sorted(self._v_open)
        t = self.vtree
        t.blockSignals(True)
        t.clear()
        self._v_items, self._v_sz = {}, {}
        off = set(self.cfg["video_off"])
        for f in self.cfg["video_folders"]:
            if self._is_locked_path(f):
                continue
            data = self._v_collect(f) if os.path.isdir(f) else None
            r = self._v_make("root", f, f, data[2] if data else 0)
            t.addTopLevelItem(r)
            if data:
                self._v_fill(r, data, off)
        files = [p for p in self.cfg["video_files"] if os.path.isfile(p) and not self._is_locked_path(p)]
        if files:
            r = self._v_make("files", "::files", "單獨加入的影片", len(files))
            t.addTopLevelItem(r)
            for _n, p in self._v_sorted([(os.path.basename(q), q) for q in files]):
                self._v_leaf(r, p, os.path.splitext(_n)[0], off)
        t.blockSignals(False)
        t.blockSignals(True)                      # 展開時不要觸發存檔，最後統一整理
        for it in self._v_dirs():
            it.setExpanded(it.data(0, Qt.UserRole) in self._v_open)
            self._v_label(it)
        t.blockSignals(False)
        self._v_filter()
        self._scan_sig_ok["video"] = self._scan_sig("video")

    def _v_filter(self):
        """搜尋框: 只留下名稱有符合的影片 (資料夾自動展開)；然後重新算「要播的清單」"""
        q = self.search.text().strip().lower()

        def walk(it):
            if it.data(0, Qt.UserRole + 2) == "file":
                ok = (not q) or q in os.path.basename(it.data(0, Qt.UserRole)).lower()
            else:
                ok = False
                for i in range(it.childCount()):
                    if walk(it.child(i)):
                        ok = True
                if q and ok:
                    it.setExpanded(True)
                    self._v_label(it)
                ok = ok or not q
            it.setHidden(not ok)
            return ok

        self.vtree.setUpdatesEnabled(False)
        for i in range(self.vtree.topLevelItemCount()):
            walk(self.vtree.topLevelItem(i))
        self.vtree.setUpdatesEnabled(True)
        self._v_commit()

    def _v_commit(self):
        """依照勾選狀態重算播放清單 (self.view)，並把「沒勾的影片」存起來"""
        view, off, total = [], [], [0]

        def walk(it):
            if it.data(0, Qt.UserRole + 2) == "file":
                total[0] += 1
                p = it.data(0, Qt.UserRole)
                if it.checkState(0) != Qt.Checked:
                    off.append(p)
                elif not it.isHidden():
                    view.append((self._v_fid(p), p))
            else:
                for i in range(it.childCount()):
                    walk(it.child(i))

        for i in range(self.vtree.topLevelItemCount()):
            walk(self.vtree.topLevelItem(i))
        self.view = view
        self.cfg["video_off"] = off
        save_cfg(self.cfg)
        if total[0]:
            self.v_count_lbl.setText(f"　已勾選 {total[0] - len(off)} / 共 {total[0]} 部")
        else:
            self.v_count_lbl.setText("　把影片資料夾拖進這個清單，或按「＋ 加入資料夾」")

    def _v_set_all(self, on):
        for i in range(self.vtree.topLevelItemCount()):
            self.vtree.topLevelItem(i).setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self._v_commit()

    def _v_expand_changed(self, it):
        p = it.data(0, Qt.UserRole)
        (self._v_open.add if it.isExpanded() else self._v_open.discard)(p)
        self.cfg["video_open"] = sorted(self._v_open)
        self._v_label(it)

    def _v_clicked(self, it, _c):
        """點影片名稱 = 播放；點資料夾 = 展開 / 收合；點最左邊的勾選框 = 只勾選，不播放"""
        pos = self.vtree.viewport().mapFromGlobal(QCursor.pos())
        if pos.x() <= self.vtree.visualItemRect(it).left() + 30:
            return
        now = time.time()
        last_it, last_t = self._v_last
        self._v_last = (it, now)
        if last_it is it and now - last_t < QApplication.doubleClickInterval() / 1000:
            return                                  # 雙擊的第二下，不要重複動作
        if it.data(0, Qt.UserRole + 2) != "file":
            it.setExpanded(not it.isExpanded())
            return
        if it.checkState(0) != Qt.Checked:          # 點到沒勾的影片: 順便幫你勾起來
            it.setCheckState(0, Qt.Checked)
            self._v_commit()
        p = it.data(0, Qt.UserRole)
        for i, (_, vp) in enumerate(self.view):
            if vp == p:
                self.play_index(i)
                return

    def _v_highlight(self, path):
        it = self._v_items.get(path)
        if it is None:
            return
        p = it.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()
        self.vtree.setCurrentItem(it)
        self.vtree.scrollToItem(it)

    @staticmethod
    def _v_under(p, folder):
        a, b = os.path.normcase(p), os.path.normcase(folder).rstrip("\\/")
        return a.startswith(b + os.sep)

    def _v_add_paths(self, paths, expand=True):
        """把拖進來 / 選到的資料夾與影片檔加進清單 (資料夾會自動展開)"""
        if self.cfg["video_open"] is None:
            self._v_open |= set(self.cfg["video_folders"])
        for p in paths:
            p = os.path.normpath(p)
            if os.path.isdir(p):
                if any(p == f or self._v_under(p, f) for f in self.cfg["video_folders"]):
                    pass                                      # 已經在清單裡 (或在某個已加入的資料夾裡面)
                else:
                    self.cfg["video_folders"].append(p)
                if expand:
                    self._v_open.add(p)
            elif p.lower().endswith(VIDEO_EXTS) and os.path.isfile(p):
                if p not in self.cfg["video_files"] and not any(self._v_under(p, f) for f in self.cfg["video_folders"]):
                    self.cfg["video_files"].append(p)
                self.cfg["video_off"] = [x for x in self.cfg["video_off"] if x != p]
        self.cfg["video_open"] = sorted(self._v_open)
        save_cfg(self.cfg)
        self._v_reload()

    def _v_add_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "選擇影片資料夾")
        if d:
            self._v_add_paths([d])

    def _v_add_files_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "選擇影片檔", "", "影片 (" + " ".join("*" + e for e in VIDEO_EXTS) + ")")
        if fs:
            self._v_add_paths(fs)

    def _v_menu(self, pos):
        it = self.vtree.itemAt(pos)
        if it is None:
            return
        kind, path = it.data(0, Qt.UserRole + 2), it.data(0, Qt.UserRole)
        m = QMenu(self)
        if kind == "root":
            m.addAction("從清單移除這個資料夾 (不會刪檔案)", lambda: self._v_remove("video_folders", path))
        elif kind == "files":
            m.addAction("清除所有單獨加入的影片 (不會刪檔案)", lambda: self._v_remove("video_files", None))
        elif kind == "file" and path in self.cfg["video_files"]:
            m.addAction("從清單移除這部影片 (不會刪檔案)", lambda: self._v_remove("video_files", path))
        if m.isEmpty():
            return
        m.exec(self.vtree.viewport().mapToGlobal(pos))

    def _v_remove(self, key, path):
        self.cfg[key] = [] if path is None else [x for x in self.cfg[key] if x != path]
        save_cfg(self.cfg)
        self._v_reload()

    def _v_meta(self):
        """播放器讀到影片資料後，把解析度顯示在歌名那一行"""
        if self.mode != "video" or not self.cur:
            return
        try:
            from PySide6.QtMultimedia import QMediaMetaData
            r = self.vplayer.metaData().value(QMediaMetaData.Key.Resolution)
            if r is not None and r.width() > 0:
                self.now_lbl.setText("正在播放: " + os.path.splitext(os.path.basename(self.cur[1]))[0] + f"   [{r.width()}×{r.height()}]")
        except Exception:
            pass

    # ---------------- 音樂 / 影片 模式 ----------------
    def _exts(self):
        return VIDEO_EXTS if self.mode == "video" else EXTS

    def _toggle_mode(self):
        self.set_mode("music" if self.mode == "video" else "video")

    def set_mode(self, mode, first=False):
        """切換音樂 / 影片模式: 先停掉現在播的，換清單 (同樣的勾選資料夾)，影片模式會多出畫面。"""
        if mode == "video" and not VIDEO_OK:
            if FROZEN:
                why = "這個 EXE 打包時沒有包進 QtMultimedia。\n請用裝好 PySide6-Addons 的環境重新打包，並加上 --hidden-import PySide6.QtMultimedia --hidden-import PySide6.QtMultimediaWidgets。"
            else:
                why = "已嘗試自動安裝但還是載入失敗，請關閉播放器後重新開啟一次。"
            msg = why + (f"\n\n錯誤原因:\n{MM_ERR}" if MM_ERR else "")
            msg += "\n\n如果你用的是 Windows N / KN 版，要先到「設定 > 應用程式 > 選用功能」安裝「媒體功能套件 (Media Feature Pack)」。"
            QMessageBox.information(self, "無法播放影片", msg)
            mode = "music"
        if not first and mode == self.mode:
            return
        lap = _Lap("切換模式 → " + mode)
        if not first:
            self._stop_all()
            self.cur, self.paused, self.pos, self.length = None, False, 0.0, 0.0
        lap.mark("停止播放")
        self.mode = mode
        self.cfg["mode"] = mode
        vid = mode == "video"
        self.video_panel.setVisible(vid)
        self.mode_btn.setText("🎬 影片" if vid else "🎵 音樂")
        self.mode_btn.setToolTip("目前是影片播放器，點一下切回音樂" if vid else "目前是音樂播放器，點一下切換成影片")
        self.mode_btn.setProperty("vid", "1" if vid else "0")
        self.mode_btn.style().unpolish(self.mode_btn)
        self.mode_btn.style().polish(self.mode_btn)
        self.tree.headerItem().setText(1, "影片名稱" if vid else "歌名")
        self.tree.setVisible(not vid)                    # 影片模式沒有排行榜，改用可勾選的資料夾清單
        self.video_box.setVisible(vid)
        self.sort_cb.setVisible(not vid)
        self.sort_lbl.setVisible(not vid)
        self.count_lbl.setVisible(not vid)
        self._shuf_label()                           # 影片模式: 只有 照順序 / 平均亂跳
        self.stop_btn.setVisible(vid)
        self.list_btn.setVisible(vid)
        self.mark_btn.setVisible(vid)
        self._mark_ui()
        self.fs_btn.setVisible(vid and VIDEO_OK)
        self.tool_r2w.setVisible(not vid)            # 影片模式: 收起背景 / 桌布那一排，畫面更大
        lap.mark("切換元件")
        self._apply_video_layout()
        lap.mark("版面")
        self._apply_drawer(animate=not first)             # 進影片模式: 抽屜自動收起來，把空間讓給畫面；回音樂模式: 恢復原本的開關
        lap.mark("抽屜")
        if vid:
            self._hook_video_children()
        self._apply_folders_open()
        lap.mark("資料夾面板")
        self.search.setPlaceholderText("輸入影片名稱關鍵字" if vid else "輸入歌名關鍵字")
        self.now_lbl.setText("(未播放)")
        if not first:
            self.search.blockSignals(True)
            self.search.setText("")
            self.search.blockSignals(False)
            save_cfg(self.cfg)
            lap.mark("存設定")
            self._switch_refresh()                    # 這個模式的清單掃過、設定也沒變，就直接用 (不重掃硬碟)
            lap.mark("清單")
        lap.done()

    # ---------------- 影片介面 (像 MPC-HC) ----------------
    def _apply_video_layout(self):
        """影片模式: 左邊大畫面、右邊清單 (可收合)；音樂模式: 清單佔滿"""
        vid = self.mode == "video"
        self.mid.setDirection(QBoxLayout.LeftToRight if vid else QBoxLayout.TopToBottom)
        if vid:
            self.listp.setFixedWidth(max(340, self.listp.minimumSizeHint().width() + 20))     # 清單窄一點 (但不小於上面那排按鈕需要的寬度)
            self.listp.setVisible(bool(self.cfg["video_list_on"]))
        else:
            self.listp.setMinimumWidth(0)
            self.listp.setMaximumWidth(16777215)
            self.listp.setVisible(True)

    def _toggle_vlist(self, on):
        self.cfg["video_list_on"] = bool(on)
        save_cfg(self.cfg)
        self._apply_video_layout()

    # ---------------- 資料夾鎖 (播放器內密碼鎖 + 硬碟隱藏) ----------------
    def _lock_norm(self):
        return [os.path.normcase(os.path.normpath(p)) for p in self.cfg["lock"]["folders"]]

    def _is_locked_path(self, p):
        """這個路徑在被鎖的資料夾裡 (或就是它)，而且目前沒有解鎖 → True，掃描時要略過"""
        if self._unlocked or not self.cfg["lock"]["folders"]:
            return False
        k = os.path.normcase(os.path.normpath(p))
        for f in self._lock_norm():
            if k == f or k.startswith(f.rstrip("\\/") + os.sep):
                return True
        return False

    def _pw_ok(self, pw):
        import hmac
        L = self.cfg["lock"]
        if not L["salt"] or not L["hash"]:
            return False
        return hmac.compare_digest(_pw_hash(pw, bytes.fromhex(L["salt"])), L["hash"])

    def _ask_pw(self, title, text):
        pw, ok = QInputDialog.getText(self, title, text, QLineEdit.EchoMode.Password)
        return pw if ok else None

    def _lock_new_pw(self):
        a = self._ask_pw("設定密碼", "請設定一組密碼 (之後解鎖都要用它，忘記了沒辦法找回):")
        if not a:
            return False
        b = self._ask_pw("設定密碼", "再輸入一次確認:")
        if b is None:
            return False
        if a != b:
            QMessageBox.warning(self, "密碼不一樣", "兩次輸入的密碼不一樣，沒有設定。")
            return False
        salt = os.urandom(16)
        self.cfg["lock"]["salt"] = salt.hex()
        self.cfg["lock"]["hash"] = _pw_hash(a, salt)
        save_cfg(self.cfg)
        return True

    def _lock_ask_verify(self):
        """問密碼。對了才回傳 True；按「忘記密碼」會走強制解除 (做完一律回傳 False，呼叫的人不用再往下做)"""
        dlg = PwDialog(self, "輸入密碼", "請輸入密碼:")
        ok = dlg.exec()
        if dlg.forgot:
            self._lock_force_reset()
            return False
        if not ok:
            return False
        if self._pw_ok(dlg.text()):
            return True
        QMessageBox.warning(self, "密碼不對", "密碼不正確。\n如果忘記了，輸入密碼時按左下角的「🆘 忘記密碼」就可以解除鎖定。")
        return False

    def _lock_force_reset(self):
        """忘記密碼: 不用密碼，直接解除全部鎖定、清掉密碼，硬碟上的隱藏也恢復"""
        L = self.cfg["lock"]
        n = len(L["folders"])
        ans = QMessageBox.question(
            self, "忘記密碼",
            (f"要解除全部 {n} 個資料夾的鎖定，並且清掉密碼嗎？\n\n" if n else "目前沒有鎖定任何資料夾，要把密碼清掉嗎？\n\n")
            + "• 被鎖的資料夾會重新出現在清單裡\n• 硬碟上的隱藏會恢復\n• 之後想再鎖，要重新設一組新密碼\n\n"
              "注意：這樣任何人打開播放器都能解除鎖定。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        for p in list(L["folders"]):
            if os.path.isdir(p):
                restore_on_disk(p, L["orig"].get(p, 0))
        L["folders"], L["orig"], L["salt"], L["hash"] = [], {}, "", ""
        L["open_until"], self._tmp_until = 0, 0
        self._tmp_timer.stop()
        save_cfg(self.cfg)
        self._unlocked = False
        self._lock_refresh()
        QMessageBox.information(self, "資料夾鎖", "已解除全部鎖定，密碼也清掉了。")

    def _lock_change_pw(self):
        if self._lock_ask_verify():
            self._lock_new_pw()

    def _lock_auth(self):
        """要管理鎖之前: 還沒設密碼就先設一個；已經設了就要先輸入密碼 (這次已解鎖就免)"""
        if not self.cfg["lock"]["hash"]:
            return self._lock_new_pw()
        return True if self._unlocked else self._lock_ask_verify()

    def _lock_ui(self):
        n = len(self.cfg["lock"]["folders"])
        for b in getattr(self, "_lock_btns", []):
            b.setText("🔒 重新上鎖" if self._unlocked else f"🔓 解鎖 ({n})")
            b.setEnabled(n > 0 or self._unlocked)
            b.setToolTip("按一下立刻把鎖定的資料夾藏起來" if self._unlocked else "輸入密碼，這次執行期間看得到被鎖的資料夾")
        self._tmp_update_ui()

    def _lock_refresh(self):
        if self.cur and self._is_locked_path(self.cur[1]):
            self.stop_play()                       # 正在播的就是被鎖的內容: 先停掉
        self._load_folders()
        self.refresh_tracks()
        self._lock_ui()

    def _lock_toggle(self):
        if self._unlocked and self._tmp_until:
            self._tmp_close()                          # 臨時開放中按「重新上鎖」: 連硬碟上的隱藏也一起恢復
            return
        if self._unlocked:
            self._unlocked = False
            self._lock_refresh()
            return
        if not self.cfg["lock"]["folders"]:
            QMessageBox.information(self, "資料夾鎖", "還沒有鎖定任何資料夾。\n請先按「⚙ 鎖定設定…」，打勾要鎖的資料夾。")
            return
        if self._lock_ask_verify():
            self._unlocked = True
            self._lock_refresh()

    # ---------------- 臨時開放: 輸入密碼後，被鎖的資料夾在硬碟上暫時看得到 (可以用檔案總管放新檔案進去)，時間到自動藏回去 ----------------
    def _tmp_dirs(self):
        return [p for p in self.cfg["lock"]["folders"] if os.path.isdir(p)]

    def _tmp_hide_disk(self):
        for p in self.cfg["lock"]["folders"]:
            if os.path.isdir(p):
                hide_on_disk(p)                        # 只把隱藏設回去，不動 orig (鎖之前的原始狀態)

    def _tmp_update_ui(self):
        left = max(0, int(self._tmp_until - time.time())) if self._tmp_until else 0
        for b in getattr(self, "_tmp_btns", []):
            if self._tmp_until:
                b.setText("📂 開放中 %d:%02d" % (left // 60, left % 60))
                b.setToolTip("被鎖的資料夾現在在硬碟上看得到。點一下: 打開資料夾 / 延長時間 / 立刻藏起來")
                b.setEnabled(True)
            else:
                b.setText("📂 臨時開放…")
                b.setToolTip("輸入密碼後，被鎖的資料夾在硬碟上暫時看得到，可以用檔案總管放新檔案進去；時間到自動藏回去")
                b.setEnabled(bool(self.cfg["lock"]["folders"]))

    def _tmp_click(self):
        if not self._tmp_until:
            self.lock_temp_open()
            return
        m = QMenu(self)
        for p in self._tmp_dirs():
            m.addAction("📂 打開 " + (os.path.basename(p.rstrip("\\/")) or p), lambda p=p: self._tmp_explore(p))
        m.addSeparator()
        m.addAction("⏱ 再延長 %d 分鐘" % int(self.cfg.get("lock_open_min", 15)), self._tmp_extend)
        m.addAction("🔒 立刻重新上鎖", self._tmp_close)
        m.exec(QCursor.pos())

    def _tmp_explore(self, p):
        try:
            if hasattr(os, "startfile"):
                os.startfile(p)
        except Exception:
            pass

    def lock_temp_open(self):
        L = self.cfg["lock"]
        if not L["folders"]:
            QMessageBox.information(self, "資料夾鎖", "還沒有鎖定任何資料夾。\n請先按「⚙ 鎖定設定…」，打勾要鎖的資料夾。")
            return
        if not self._lock_auth():                      # 沒設過密碼會先設；這次已經解鎖過就免輸入
            return
        choices = ["5 分鐘", "15 分鐘", "30 分鐘", "60 分鐘"]
        cur = "%d 分鐘" % int(self.cfg.get("lock_open_min", 15))
        text, ok = QInputDialog.getItem(self, "臨時開放", "被鎖的資料夾要在硬碟上開放多久？\n時間到會自動藏回去 (剛好有檔案在複製的話，會先延後)。",
                                        choices, choices.index(cur) if cur in choices else 1, False)
        if not ok:
            return
        mins = int(text.split()[0])
        self.cfg["lock_open_min"] = mins
        for p in L["folders"]:
            if os.path.isdir(p):
                restore_on_disk(p, L["orig"].get(p, 0))          # 硬碟上恢復成鎖之前的樣子 = 檔案總管看得到
        self._tmp_until = time.time() + mins * 60
        L["open_until"] = self._tmp_until                        # 記下來: 程式中途被關掉，下次開啟會立刻藏回去
        save_cfg(self.cfg)
        self._tmp_warned = False
        self._unlocked = True                                    # 播放器裡也一起解鎖，剛放進去的檔案馬上看得到
        self._lock_refresh()
        self._tmp_timer.start()
        dirs = self._tmp_dirs()
        if len(dirs) <= 3:
            for p in dirs:
                self._tmp_explore(p)                             # 順便幫你打開檔案總管

    def _tmp_extend(self):
        if not self._tmp_until:
            return
        self._tmp_until = max(self._tmp_until, time.time()) + int(self.cfg.get("lock_open_min", 15)) * 60
        self.cfg["lock"]["open_until"] = self._tmp_until
        save_cfg(self.cfg)
        self._tmp_warned = False
        self._tmp_update_ui()

    def _tmp_close(self, notify=False):
        if not self._tmp_until:
            return
        self._tmp_hide_disk()
        self._tmp_until = 0
        self.cfg["lock"]["open_until"] = 0
        save_cfg(self.cfg)
        self._tmp_timer.stop()
        if self._tmp_box is not None:
            try:
                self._tmp_box.close()
            except RuntimeError:
                pass
            self._tmp_box = None
        self._unlocked = False
        self._lock_refresh()                                     # 播放器裡重新上鎖 (正在播被鎖的內容會停掉)
        if notify:
            self._tmp_notify("臨時開放時間到了，被鎖的資料夾已經自動藏回去。")

    def _tmp_notify(self, msg):
        tray = getattr(self, "tray", None)
        try:
            if tray:
                tray.showMessage(APP_NAME, msg, QSystemTrayIcon.Information, 6000)
                return
        except Exception:
            pass
        self.now_lbl.setText(msg)

    def _tmp_busy(self):
        """被鎖的資料夾裡，最近 60 秒內有檔案被新增或寫入 (多半是還在複製) → True。最多檢查 3 秒，檢查不完就當作沒有"""
        limit, t0 = time.time() - 60, time.time()
        for d in self._tmp_dirs():
            for r, ds, fs in os.walk(d):
                if time.time() - t0 > 3:
                    return False
                for n in [""] + ds + fs:
                    try:
                        st = os.stat(os.path.join(r, n) if n else r)
                    except OSError:
                        continue
                    if max(st.st_mtime, st.st_ctime) > limit:
                        return True
        return False

    def _tmp_tick(self):
        if not self._tmp_until:
            self._tmp_timer.stop()
            return
        left = self._tmp_until - time.time()
        if left <= 0:
            if self._tmp_busy():                                 # 有檔案剛被寫入 (可能還在複製大檔案): 先不藏，延後 5 分鐘
                self._tmp_until = time.time() + 300
                self.cfg["lock"]["open_until"] = self._tmp_until
                save_cfg(self.cfg)
                self._tmp_warned = False
                self._tmp_notify("資料夾裡剛有檔案被寫入 (可能還在複製)，先延後 5 分鐘再藏起來。")
            else:
                self._tmp_close(notify=True)
                return
        elif left <= 60 and not self._tmp_warned:
            self._tmp_warned = True
            self._tmp_warn()
        self._tmp_update_ui()

    def _tmp_warn(self):
        mins = int(self.cfg.get("lock_open_min", 15))
        box = QMessageBox(QMessageBox.Information, "臨時開放", "被鎖的資料夾 1 分鐘後會自動藏回去。\n(如果正在播放裡面的歌或影片，也會停止播放)",
                          QMessageBox.NoButton, self)
        b = box.addButton("再延長 %d 分鐘" % mins, QMessageBox.AcceptRole)
        box.addButton("知道了", QMessageBox.RejectRole)
        box.buttonClicked.connect(lambda btn, b=b: self._tmp_extend() if btn is b else None)
        box.setAttribute(Qt.WA_DeleteOnClose)
        self._tmp_box = box
        box.show()                                               # 不擋住畫面 (非強制回答)

    def _tmp_shutdown(self):
        """程式要關閉了: 還在臨時開放的話，先把資料夾藏回去 (關掉程式之後就沒人會倒數了)"""
        if self._tmp_until:
            self._tmp_hide_disk()
            self._tmp_until = 0
            self.cfg["lock"]["open_until"] = 0
            save_cfg(self.cfg)

    def lock_manage(self):
        if not self._lock_auth():
            return
        seen, paths = set(), []
        for p in list(self.cfg["folders"]) + list(self.cfg["video_folders"]) + list(self.cfg["lock"]["folders"]):
            p = os.path.normpath(p)
            if os.path.normcase(p) not in seen:
                seen.add(os.path.normcase(p))
                paths.append(p)
        if not paths:
            QMessageBox.information(self, "資料夾鎖", "清單裡還沒有資料夾，請先把音樂或影片資料夾加進清單。")
            return
        dlg = LockDialog(self, paths, set(self._lock_norm()), self._lock_change_pw)
        if dlg.exec():
            self._lock_apply(dlg.checked())

    def _lock_apply(self, checked):
        if self._tmp_until:
            self._tmp_close()                          # 改鎖定設定之前，先結束臨時開放 (把硬碟上的隱藏先恢復，免得狀態亂掉)
        L = self.cfg["lock"]
        old = {os.path.normcase(os.path.normpath(p)): os.path.normpath(p) for p in L["folders"]}
        new = {os.path.normcase(os.path.normpath(p)): os.path.normpath(p) for p in checked}
        added = [new[k] for k in new if k not in old]
        removed = [old[k] for k in old if k not in new]
        bad = []
        for p in added:                                  # 新鎖的: 硬碟上設成隱藏，記下原本的狀態
            if os.path.isdir(p):
                ok, bits = hide_on_disk(p)
                L["orig"][p] = bits
                if not ok:
                    bad.append(p)
        for p in removed:                                # 解除的: 硬碟上的隱藏恢復成原本的樣子
            if os.path.isdir(p):
                restore_on_disk(p, L["orig"].get(p, 0))
            L["orig"].pop(p, None)
        L["folders"] = list(new.values())
        save_cfg(self.cfg)
        if added or not L["folders"]:
            self._unlocked = False                       # 剛鎖好的資料夾，馬上就藏起來
        self._lock_refresh()
        msg = []
        if added:
            msg.append(f"已鎖定 {len(added)} 個資料夾。需要看的時候按「🔓 解鎖」輸入密碼。")
        if removed:
            msg.append(f"已解除 {len(removed)} 個資料夾的鎖定。")
        if bad and IS_WIN:
            msg.append("這幾個資料夾無法在硬碟上設成隱藏 (可能權限不足)，但在播放器裡一樣是鎖住的:\n" + "\n".join(bad))
        if msg:
            QMessageBox.information(self, "資料夾鎖", "\n\n".join(msg))

    def _toggle_search(self):
        self.cfg["search_open"] = not self.cfg["search_open"]
        save_cfg(self.cfg)
        if not self.cfg["search_open"]:
            self.search.setText("")                 # 收起來的時候一併清掉關鍵字，清單恢復完整
        self._apply_search()
        if self.cfg["search_open"]:
            self.search.setFocus()

    def _apply_search(self):
        on = bool(self.cfg["search_open"])
        self.search_lbl.setVisible(on)
        self.search.setVisible(on)
        self.search_btn.setToolTip("收起搜尋列" if on else "展開搜尋列")
        self.search_btn.setProperty("rep", "1" if on else "0")
        self.search_btn.style().unpolish(self.search_btn)
        self.search_btn.style().polish(self.search_btn)

    def _toggle_vtools(self):
        self.cfg["video_tools_open"] = not self.cfg["video_tools_open"]
        save_cfg(self.cfg)
        self._apply_vtools()

    def _apply_vtools(self):
        on = bool(self.cfg["video_tools_open"])
        self.v_tools_bar.setText("▼" if on else "▲")
        self.v_tools_bar.setToolTip("收起下面的按鈕" if on else "展開下面的按鈕 (下載影片…)")
        self.v_tools_box.setVisible(on)

    def _autopause_changed(self, on):
        self.cfg["auto_pause"] = bool(on)
        save_cfg(self.cfg)

    def _app_state(self, st):
        """切到別的程式 / 縮小到工作列 / 縮進系統匣: 正在放的影片自動暫停 (回來後要自己按播放)"""
        if st == Qt.ApplicationActive:
            return
        if self.mode == "video" and self.cur and not self.paused and self.cfg["auto_pause"]:
            self.toggle()

    def stop_play(self):
        """⏹ 停止: 停掉現在播的，畫面與進度條歸零 (清單不動)"""
        self._stop_all()
        self.cur, self.paused, self.pos, self.length = None, False, 0.0, 0.0
        self.now_lbl.setText("(未播放)")
        self._mark_ui()

    def _toggle_fullscreen(self):
        if VIDEO_OK and self.mode == "video":
            self._set_fullscreen(not self.video_view.isFullScreen())

    def _set_fullscreen(self, on):
        if not VIDEO_OK:
            return
        vv = self.video_view
        if on and self.mode != "video":
            return
        if vv.isFullScreen() != on:
            vv.setFullScreen(on)
        if on:
            vv.setFocus()
            self._fs_show_bar()
            self._fs_timer.start()
        else:
            self._fs_timer.stop()
            self.fsbar.hide()
            vv.unsetCursor()
            if self.mode == "video":
                vv.setFocus()

    def _fs_show_bar(self):
        scr = self.video_view.screen() or QApplication.primaryScreen()
        g = scr.geometry()
        b = self.fsbar
        b.style_it(getattr(self, "th", {}).get("accent", "#5865f2"))
        b.setGeometry(g.x(), g.y() + g.height() - b.height(), g.width(), b.height())
        b.show()
        b.raise_()
        self._fs_sync()

    def _fs_motion(self):
        """全螢幕時滑鼠一動: 叫出控制列和滑鼠游標，一陣子沒動再收起來"""
        if not (VIDEO_OK and self.video_view.isFullScreen()):
            return
        self.video_view.unsetCursor()
        if not self.fsbar.isVisible():
            self._fs_show_bar()
        self._fs_timer.start()

    def _fs_idle(self):
        if not (VIDEO_OK and self.video_view.isFullScreen()):
            return
        if self.fsbar.underMouse() or self.fsbar.seek.dragging:
            self._fs_timer.start()                  # 滑鼠還在控制列上，不收
            return
        self.fsbar.hide()
        self.video_view.setCursor(Qt.BlankCursor)

    def _fs_seek_moved(self, v):
        if self.fsbar.seek.dragging and self.length:
            self.fsbar.cur_lbl.setText(fmt(v / 1000 * self.length))

    def _fs_sync(self):
        b = getattr(self, "fsbar", None)
        if b is None or not b.isVisible():
            return
        b.play_btn.setText("▶" if (self.paused or not self.cur) else "❚❚")
        b.title.setText(os.path.splitext(os.path.basename(self.cur[1]))[0] if self.cur else "(未播放)")
        if not b.seek.dragging:
            b.seek.blockSignals(True)
            if self.cur:
                b.cur_lbl.setText(fmt(self.pos))
                b.tot_lbl.setText(fmt(self.length))
                b.seek.setValue(int(min(1.0, self.pos / self.length) * 1000) if self.length else 0)
            else:
                b.cur_lbl.setText("0:00")
                b.tot_lbl.setText("0:00")
                b.seek.setValue(0)
            b.seek.blockSignals(False)

    def _video_key(self, e):
        """影片畫面的鍵盤 (跟 MPC-HC 一樣): 空白=播放/暫停  F/Enter=全螢幕  Esc=離開全螢幕
        ←/→=倒退/快轉10秒 (Shift 5秒)  ↑/↓=音量  M=靜音  PgUp/PgDn=上一部/下一部  L=清單"""
        k = e.key()
        small = bool(e.modifiers() & Qt.ShiftModifier)
        if k == Qt.Key_Escape:
            if self.video_view.isFullScreen():
                self._set_fullscreen(False)
                return True
            return False
        if k == Qt.Key_Space:
            self.toggle()
        elif k in (Qt.Key_F, Qt.Key_Return, Qt.Key_Enter):
            self._toggle_fullscreen()
        elif k == Qt.Key_Left:
            self._seek_rel(-5 if small else -10)
        elif k == Qt.Key_Right:
            self._seek_rel(5 if small else 10)
        elif k == Qt.Key_Up:
            self.vol.setValue(self.vol.value() + 5)
        elif k == Qt.Key_Down:
            self.vol.setValue(self.vol.value() - 5)
        elif k == Qt.Key_M:
            if self.vol.value() > 0:
                self._mute_prev = self.vol.value()
                self.vol.setValue(0)
            else:
                self.vol.setValue(getattr(self, "_mute_prev", 70) or 70)
        elif k == Qt.Key_PageUp:
            self.prev()
        elif k == Qt.Key_PageDown:
            self.next()
        elif k == Qt.Key_L and not self.video_view.isFullScreen():
            self.list_btn.toggle()
        else:
            return False
        return True

    def _video_wheel(self, dy):
        self.vol.setValue(self.vol.value() + (5 if dy > 0 else -5))
        return True

    # ---- 直接把影片拖進播放器 ----
    def _v_play_path(self, path):
        """播這一部影片: 先在清單裡找 (大小寫不分)；找不到 (被濾掉、副檔名不在清單支援內…) 就臨時加到清單最前面照播"""
        path = os.path.normpath(path)
        key = os.path.normcase(path)
        for i, (_, vp) in enumerate(self.view):
            if os.path.normcase(vp) == key:
                self.play_index(i)
                return True
        if not os.path.isfile(path):
            return False
        self.view.insert(0, (self._v_fid(path), path))
        self.play_index(0)
        return True

    def _v_drop_play(self, paths):
        """影片檔 / 資料夾拖進來: 加進清單，並且馬上開始播第一部"""
        try:
            if self.mode != "video":
                self.set_mode("video")
                if self.mode != "video":
                    return
            paths = [os.path.normpath(p) for p in paths if p]
            if self.search.text():
                self.search.setText("")             # 清掉搜尋，免得新加的影片被濾掉
            self._v_add_paths(paths)
            first = next((p for p in paths if os.path.isfile(p) and p.lower().endswith(VIDEO_EXTS)), None)
            if first is None:
                for p in paths:
                    if os.path.isdir(p):
                        first = next((vp for _, vp in self.view if self._v_under(vp, p)), None)
                        if first:
                            break
            if first is None:
                first = next((p for p in paths if os.path.isfile(p)), None)     # 副檔名不認得: 照樣試著播，交給解碼器決定
            if first is None:
                self.now_lbl.setText("拖進來的東西裡找不到影片檔")
                return
            if not self._v_play_path(first):
                self.now_lbl.setText("無法播放: " + os.path.basename(first))
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.now_lbl.setText(f"拖進來播放失敗: {e}")

    def _hook_video_children(self):
        """QVideoWidget 裡面還有自己的畫面元件蓋在上面，拖放有時會被它吃掉。
        把畫面和它底下所有元件都登記成可拖放，並用事件過濾器接手，確保把影片拖到黑框框上一定會播"""
        if not VIDEO_OK:
            return
        vv = self.video_view
        for ch in [vv] + vv.findChildren(QWidget):
            if not ch.property("_drophook"):
                ch.setProperty("_drophook", True)
                ch.setAcceptDrops(True)
                ch.installEventFilter(self)

    _VK_LETTERS = (Qt.Key_F, Qt.Key_M, Qt.Key_L, Qt.Key_J, Qt.Key_K, Qt.Key_T)

    def _global_video_key(self, e):
        """影片模式的快捷鍵。以前要「影片畫面有焦點」才有用，一點到清單或按鈕就按 F 沒反應 (清單還會當成找檔名)。
        現在整個視窗都有效；打字的輸入框完全不攔；清單 / 拉桿有焦點時只攔字母和數字鍵，方向鍵留給它們自己用。"""
        try:
            if QApplication.activeWindow() not in (self, self.video_view):
                return False
            if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
                return False
            fw = QApplication.focusWidget()
            if fw is not None:
                if any(fw.inherits(n) for n in ("QLineEdit", "QTextEdit", "QPlainTextEdit", "QAbstractSpinBox", "QComboBox")):
                    return False
                if fw.inherits("QAbstractItemView") or fw.inherits("QAbstractSlider"):
                    k = int(e.key())
                    if not (k in [int(x) for x in self._VK_LETTERS] or int(Qt.Key_0) <= k <= int(Qt.Key_9)):
                        return False
            return bool(self._video_key(e))
        except Exception as ex:
            LOG.warning("影片快捷鍵處理失敗: %s", ex)
            return False

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.KeyPress and VIDEO_OK and self.mode == "video" and self._global_video_key(ev):
            return True
        if t in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop) and obj.property("_drophook"):
            md = ev.mimeData()
            if md is not None and md.hasUrls():
                ev.acceptProposedAction()
                if t == QEvent.Drop:
                    paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
                    if paths:
                        QTimer.singleShot(0, lambda p=paths: self._v_drop_play(p))      # 先讓檔案總管放手，再處理
                return True
        return super().eventFilter(obj, ev)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if not paths:
            e.ignore()
            return
        e.acceptProposedAction()
        QTimer.singleShot(0, lambda p=paths: self._handle_drop(p))

    def _handle_drop(self, paths):
        if self.mode == "video" or any(p.lower().endswith(VIDEO_EXTS) for p in paths):
            self._v_drop_play(paths)
        else:
            self.open_external(paths)

    # ---------------- 影片「記住位置」: 只有按了 🔖 的影片才會記，下次播就接著看 ----------------
    def _mark_ui(self):
        marks = self.cfg["video_marks"]
        on = bool(self.cur) and self.mode == "video" and self.cur[0] in marks
        self.mark_btn.blockSignals(True)
        self.mark_btn.setChecked(on)
        self.mark_btn.blockSignals(False)
        if on:
            m = marks[self.cur[0]]
            self.mark_btn.setToolTip(f"這部影片已記住位置 ({fmt(m.get('pos', 0))})。暫停、停止、關閉程式、切到音樂、換影片時會自動更新，"
                                     f"下次播放自動接著看。再按一次 = 取消記住。\n超過 {MARK_KEEP_DAYS} 天沒看會自動清掉")
        else:
            self.mark_btn.setToolTip("按一下: 記住這部影片現在看到的位置。之後暫停、關閉、切到音樂都會自動更新，下次播放自動接著看。\n"
                                     "沒按的影片不會記。")

    def _mark_click(self):
        marks = self.cfg["video_marks"]
        if not (self.cur and self.mode == "video"):
            self.mark_btn.setChecked(False)
            self.now_lbl.setText("先播一部影片，再按「記住位置」")
            return
        fid = self.cur[0]
        if fid in marks:
            del marks[fid]
            save_cfg(self.cfg)
            LOG.info("取消記住位置: %s", os.path.basename(self.cur[1]))
        else:
            marks[fid] = {"pos": 0, "ts": time.time(), "name": os.path.basename(self.cur[1])}
            self._save_mark("按下標記")
            LOG.info("記住位置: %s", os.path.basename(self.cur[1]))
        self._mark_ui()

    def _save_mark(self, why=""):
        """把目前影片的位置存起來 (只對有按 🔖 的影片)。看到快結尾就當作看完，下次從頭"""
        try:
            if self.mode != "video" or not self.cur or not self.vplayer:
                return
            m = self.cfg["video_marks"].get(self.cur[0])
            if m is None:
                return
            pos = self._v_pos_now()
            dur = self.vplayer.duration() / 1000
            if dur and pos >= dur - 10:                   # 快看完了 = 看完: 下次從頭
                m["pos"], m["ts"] = 0, time.time()
            elif pos > 0:
                m["pos"], m["ts"] = int(pos), time.time()
            else:
                if why:
                    LOG.info("記住位置(%s): 位置讀到 0，不更新 (%s)", why, m.get("name", ""))
                return                                    # 位置讀到 0 (剛換片 / 剛停止): 不要蓋掉之前記的
            save_cfg(self.cfg)
            if why:
                LOG.info("記住位置(%s): %s → %s", why, m.get("name", ""), fmt(m["pos"]))
        except Exception as e:
            LOG.warning("記住位置失敗: %s", e)

    def _apply_resume(self):
        """影片載入後，跳到上次記住的位置。載入前播放器可能還不能跳 (isSeekable 為假)，
        所以不是跳一次就算數: _tick 會一直確認，沒跳到就再跳，最多等 15 秒"""
        sec = getattr(self, "_v_resume", None)
        if not sec:
            return
        try:
            if not self.vplayer.isSeekable():
                return
            self._v_resume_n = getattr(self, "_v_resume_n", 0) + 1
            self.vplayer.setPosition(int(sec * 1000))
            LOG.info("接續位置: 第 %d 次跳到 %s", self._v_resume_n, fmt(sec))
            if self._v_resume_n == 1:
                self.now_lbl.setText(self.now_lbl.text() + f"　(已接續上次位置 {fmt(sec)})")
        except Exception as e:
            LOG.warning("接續位置失敗: %s", e)

    def _resume_check(self):
        """_tick 呼叫: 確認真的跳到了就收工；還沒跳到就再試"""
        sec = getattr(self, "_v_resume", None)
        if not sec:
            return
        if abs(self.pos - sec) < 5:
            self._v_resume = None
            LOG.info("接續位置: 已確認在 %s", fmt(self.pos))
        elif getattr(self, "_v_resume_n", 0) >= 10 or time.time() - getattr(self, "_v_resume_t0", 0) > 15:
            LOG.warning("接續位置: 放棄 (試了 %d 次，目前在 %s，目標 %s)", getattr(self, "_v_resume_n", 0), fmt(self.pos), fmt(sec))
            self._v_resume = None
        else:
            self._apply_resume()

    def _stop_all(self):
        self._save_mark("停止/切換")
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass
        if self.vplayer:
            self._set_fullscreen(False)
            self.vplayer.stop()
            self._v_seek = None
            self.vplayer.setSource(QUrl())

    def _set_play_vol(self, f):
        """音量 (0~1): 音樂與影片兩邊一起設，報時壓低音量也一樣"""
        try:
            pygame.mixer.music.set_volume(f)
        except Exception:
            pass
        if self.vaudio:
            self.vaudio.setVolume(f)

    def _v_duration(self, ms):
        if self.mode == "video" and ms > 0:
            self.length = ms / 1000
            self.tot_lbl.setText(fmt(self.length))
            self._apply_resume()

    def _v_status(self, st):
        if st in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            self._apply_resume()
        if self.mode == "video" and self.cur and st == QMediaPlayer.MediaStatus.EndOfMedia:
            QTimer.singleShot(0, self._auto_next)

    def _v_error(self, err, msg):
        if self.mode == "video" and self.cur:
            self.now_lbl.setText(f"無法播放: {os.path.basename(self.cur[1])} ({msg or err})")

    def _update_vol_icon(self, v):
        self.vol_btn.setText("🔇" if v == 0 else "🔈" if v < 34 else "🔉" if v < 67 else "🔊")

    def _set_vol(self, v):
        self._set_play_vol(v / 100)
        self.vol_lbl.setText(f"{v}%")
        self._update_vol_icon(v)
        self.cfg["volume"] = v
        fb = getattr(self, "fsbar", None)
        if fb is not None:
            fb.vol.blockSignals(True)
            fb.vol.setValue(v)
            fb.vol.blockSignals(False)
            fb.vol_lbl.setText("🔇" if v == 0 else "🔈" if v < 34 else "🔉" if v < 67 else "🔊")

    def _show_vol_popup(self):
        b = self.vol_btn
        pos = b.mapToGlobal(QPoint(b.width() // 2 - self.pop.width() // 2, -self.pop.height() - 6))
        self.pop.move(pos)
        self.pop.show()

    def wheelEvent(self, e):
        if self.vol_btn.underMouse():
            self.vol.setValue(self.vol.value() + (5 if e.angleDelta().y() > 0 else -5))
            e.accept()
            return
        super().wheelEvent(e)

    def _seek_moved(self, v):
        if self.seek.dragging and self.length:
            self.cur_lbl.setText(fmt(v / 1000 * self.length))

    def _seek_done(self, v):
        if not self.cur or not self.length:
            return
        self._seek_to(v / 1000 * self.length)

    def _seek_rel(self, sec):
        """快轉 / 倒退 sec 秒 (影片模式的左右鍵)"""
        if self.cur and self.length:
            sk = getattr(self, "_v_seek", None)
            base = sk[0] if (self.mode == "video" and sk) else self.pos      # 還在跳轉時，接著「上一次要跳的位置」算，連按才會累加
            self._seek_to(base + sec, delay=(self.mode == "video"))

    def _seek_to(self, target, delay=False):
        if not self.cur or not self.length:
            return
        target = max(0.0, min(self.length - 0.5, target))
        try:
            if self.mode == "video":
                if delay:                          # 連按左右鍵: 等手停 0.25 秒才真的跳，不然每按一下就重新解碼一次，越按越慢
                    self._v_seek = [target, time.time(), False]
                    t = getattr(self, "_v_seek_timer", None)
                    if t is None:
                        t = self._v_seek_timer = QTimer(self)
                        t.setSingleShot(True)
                        t.timeout.connect(self._v_seek_fire)
                    t.start(250)
                else:
                    self._v_seek_go(target)
            else:
                pygame.mixer.music.play(start=target)
                if self.paused:
                    pygame.mixer.music.pause()
            self.pos = target
            self.last_tick = time.time()
        except Exception as e:
            self.now_lbl.setText(f"這首歌無法跳轉: {e}")

    def _v_seek_go(self, target):
        """真的叫影片播放器跳。播放器解碼到目標位置之前，問它位置它還是會回舊的，
        所以記下「正在跳到哪」，進度條和時間先停在那裡 (見 _v_pos_now)，不會被拉回去"""
        self.vplayer.setPosition(int(target * 1000))
        self._v_seek = [target, time.time(), True] if self.vplayer.isSeekable() else None

    def _v_seek_fire(self):
        sk = getattr(self, "_v_seek", None)
        if sk and self.cur and self.mode == "video":
            self._v_seek_go(sk[0])

    def _v_pos_now(self):
        """影片目前的位置 (秒)。剛跳轉完、播放器還在解碼時，它回報的還是舊位置，這段時間就先回傳「跳到的位置」；
        等它真的到了目標附近 (或等超過 15 秒放棄) 才改回問播放器"""
        p = self.vplayer.position() / 1000
        sk = getattr(self, "_v_seek", None)
        if not sk:
            return p
        target, t0, fired = sk
        if fired and (abs(p - target) <= 2.5 or time.time() - t0 > 15):
            LOG.info("影片跳轉: 到 %s 花了 %.1f 秒%s", fmt(target), time.time() - t0, "" if abs(p - target) <= 2.5 else " (逾時，沒等到)")
            self._v_seek = None
            return p
        return target

    def _tick(self):
        now = time.time()
        if self.cur and not self.paused:
            dt = now - self.last_tick
            self.play_start += dt
            self.pos += dt
            if not self.counted and self.mode != "video" and self.play_start >= COUNT_AFTER_S:
                self.counted = True
                self.stats.add_play(self.cur[0])
            if self.mode == "video":
                self.pos = self._v_pos_now()                   # 影片的進度問播放器 (跳轉中先停在目標位置；播完由 _v_status 通知)
                if getattr(self, "_v_resume", None):
                    self._resume_check()
                elif now - getattr(self, "_mark_t", 0) > 15:
                    self._mark_t = now
                    self._save_mark()                   # (接續位置還沒完成時不存，免得把舊位置蓋成 0)
            elif not pygame.mixer.music.get_busy():
                self._auto_next()
        elif self.cur and self.paused and self.mode == "video" and getattr(self, "_v_seek", None):
            p = self._v_pos_now()                      # 暫停中跳轉: 也要等它到了才解除「跳轉中」
            if not getattr(self, "_v_seek", None):
                self.pos = p
        self.last_tick = now
        self._clock_tick()
        if not self.seek.dragging:
            self.seek.blockSignals(True)
            if self.cur:
                self.cur_lbl.setText(("⏳ " if (self.mode == "video" and getattr(self, "_v_seek", None)) else "") + fmt(self.pos))     # ⏳ = 正在解碼跳轉
                self.seek.setValue(int(min(1.0, self.pos / self.length) * 1000) if self.length else 0)
            else:                                   # 停止播放/清單播完: 進度條歸零
                self.cur_lbl.setText("0:00")
                self.tot_lbl.setText("0:00")
                self.seek.setValue(0)
            self.seek.blockSignals(False)
        self._fs_sync()

    def _hotkeys(self):
        self.hot = Hot()
        self.hot.prev.connect(self.prev)
        self.hot.toggle.connect(self.toggle)
        self.hot.next.connect(self.next)
        try:
            import keyboard
            keyboard.add_hotkey("f9", self.hot.prev.emit)
            keyboard.add_hotkey("f10", self.hot.toggle.emit)
            keyboard.add_hotkey("f11", self.hot.next.emit)
        except Exception:
            pass

    # ---------------- 系統匣 (最小化後收進右下角的圖示盒) ----------------
    def _setup_tray(self):
        self._quitting = getattr(self, "_quitting", False)
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        t = QSystemTrayIcon(app_icon(), self)
        t.setToolTip(APP_NAME)
        m = QMenu()
        m.addAction("顯示播放器", self._tray_show)
        m.addSeparator()
        m.addAction("⏮ 上一首", self.prev)
        m.addAction("⏯ 播放 / 暫停", self.toggle)
        m.addAction("⏭ 下一首", self.next)
        m.addSeparator()
        self._act_c2t = QAction("按 ✕ 時縮到系統匣 (不關閉)", m)
        self._act_c2t.setCheckable(True)
        self._act_c2t.setChecked(bool(self.cfg["close_to_tray"]))
        self._act_c2t.toggled.connect(lambda on: self.cfg.__setitem__("close_to_tray", on))
        m.addAction(self._act_c2t)
        m.addAction("結束", self._tray_quit)
        t.setContextMenu(m)
        t.activated.connect(lambda r: self._tray_show() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        t.show()
        self.tray, self._tray_menu = t, m

    # ---------------- 從外面開啟歌曲 / 只開一個播放器 ----------------
    def open_external(self, paths):
        """在檔案總管對一首歌按兩下(或「開啟檔案」)時: 直接播那一首；不在目前清單裡也照播。"""
        files = [os.path.normpath(p) for p in paths if p and p.lower().endswith(EXTS + VIDEO_EXTS) and os.path.isfile(p)]
        if not files:
            return False
        p = files[0]
        want = "video" if p.lower().endswith(VIDEO_EXTS) else "music"
        if want != self.mode:
            self.set_mode(want)
            if self.mode != want:
                return False
        if self.mode == "video":
            self._v_add_paths([p], expand=False)
            return self._v_play_path(p)
        fid = self.stats.fid(p)
        self.stats.touch(fid, p)
        self.stats.db.commit()
        if p in self.cfg["hidden_paths"]:
            self.cfg["hidden_paths"] = [x for x in self.cfg["hidden_paths"] if x != p]      # 你親自點的歌，就不再隱藏
        if not any(t[1] == p for t in self.all_tracks):
            self.all_tracks.append((fid, p))                  # 不在勾選的資料夾裡: 這次執行期間臨時加進清單
        self.search.setText("")
        self._filter_tracks()
        for i, (_, vp) in enumerate(self.view):
            if vp == p:
                self.play_index(i)
                return True
        return False

    def _tray_show(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_quit(self):
        self._quitting = True
        self.close()

    def _min_taskbar(self):
        """標題列的「─」: 一般縮到工作列 (不進系統匣)。"""
        self._skip_tray = True
        self.showMinimized()
        QTimer.singleShot(800, lambda: setattr(self, "_skip_tray", False))

    def _to_tray_or_min(self):
        """標題列的「▼」: 直接縮到系統匣；這台電腦沒有系統匣就退回一般最小化。"""
        if getattr(self, "tray", None):
            self._to_tray()
        else:
            self._min_taskbar()

    def _to_tray(self):
        if not self.tray:
            return
        self.hide()
        if not self.cfg["tray_tip_shown"]:
            self.cfg["tray_tip_shown"] = True
            self.tray.showMessage(APP_NAME, "播放器縮到右下角的圖示了，音樂繼續播放。點一下圖示就能叫出來。", QSystemTrayIcon.Information, 5000)

    def changeEvent(self, e):
        if e.type() == e.Type.WindowStateChange and self.isMinimized() and getattr(self, "tray", None) and not self._quitting and not getattr(self, "_skip_tray", False):
            QTimer.singleShot(0, self._to_tray)
        super().changeEvent(e)

    def closeEvent(self, e):
        if getattr(self, "tray", None) and self.cfg["close_to_tray"] and not self._quitting:
            e.ignore()
            self._to_tray()
            return
        self._quitting = True
        self._save_mark("關閉程式")
        self._tmp_shutdown()
        save_cfg(self.cfg)
        try:
            if self.tray:
                self.tray.hide()
        except Exception:
            pass
        try:
            self.fsbar.close()
        except Exception:
            pass
        try:
            if self.vplayer:
                self.vplayer.stop()
        except Exception:
            pass
        try:
            pygame.mixer.quit()
        except Exception:
            pass
        super().closeEvent(e)
        QApplication.quit()


if __name__ == "__main__":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TruckPlayer.App")     # 工作列用自己的播放鍵圖示
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)         # 縮到系統匣時不要因為視窗隱藏就結束
    cleanup_old()
    if install_self_if_needed():
        sys.exit(0)
    SRV = "TruckPlayer-single-instance"
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    restarting = os.environ.pop("TRUCK_RESTART", "") == "1"
    deadline = time.time() + (10 if restarting else 0)
    while True:
        sock = QLocalSocket()
        sock.connectToServer(SRV)
        if sock.waitForConnected(400):
            if restarting and time.time() < deadline:      # 剛更新完重開: 舊的還沒關掉，等它離開
                sock.abort()
                time.sleep(0.4)
                continue
            sock.write(("\n".join(args) or "\x00SHOW").encode("utf-8"))       # 已經有一個在跑: 交給它，自己離開
            sock.flush()
            sock.waitForBytesWritten(1500)
            sock.disconnectFromServer()
            sys.exit(0)
        break
    w = Player()
    QLocalServer.removeServer(SRV)
    server = QLocalServer()
    server.listen(SRV)

    def _on_msg():
        c = server.nextPendingConnection()
        if c is None:
            return
        def _read():
            try:
                data = bytes(c.readAll()).decode("utf-8", "ignore")
            except Exception:
                data = ""
            lst = [x for x in data.split("\n") if x and not x.startswith("\x00")]
            if lst:
                w.open_external(lst)
            w._tray_show()
            c.disconnectFromServer()
        c.readyRead.connect(_read)
        if c.bytesAvailable():
            _read()
    server.newConnection.connect(_on_msg)
    w.show()
    if args:
        QTimer.singleShot(300, lambda: w.open_external(args))
    sys.exit(app.exec())
