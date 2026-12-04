# -*- coding: utf-8 -*-
"""
潛淵症 查繃帶與骨折（全自動，不用輸入任何東西）

雙擊執行後會自動：
  1. 找 Barotrauma 資料夾
  2. 在所有 XML 裡逐行搜尋繃帶（antibleeding1/2/3），印出出現的位置與真正的定義
  3. 列出 medical.xml 裡頭到底放了些什麼
  4. 列出遊戲裡「所有傷害狀態」（流血、骨折等）的 identifier 與中英文名稱
  5. 在中英文文字檔裡搜尋「骨折」「fracture」「bone」
  6. 存成「潛淵症_查繃帶結果.txt」（腳本旁邊 + 桌面），複製到剪貼簿，用記事本打開
你只要回到聊天視窗貼上（Ctrl+V）。出錯時，錯誤訊息也會寫進同一個文字檔。
"""
import os
import re
import subprocess
import traceback
import xml.etree.ElementTree as ET

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_NAME = "潛淵症_查繃帶結果.txt"

KNOWN = [
    r"E:\SteamLibrary\steamapps\common\Barotrauma",
    r"C:\Program Files (x86)\Steam\steamapps\common\Barotrauma",
]
SUBPATHS = [
    r"Program Files (x86)\Steam\steamapps\common\Barotrauma",
    r"Program Files\Steam\steamapps\common\Barotrauma",
    r"Steam\steamapps\common\Barotrauma",
    r"SteamLibrary\steamapps\common\Barotrauma",
    r"Games\Steam\steamapps\common\Barotrauma",
    r"Games\SteamLibrary\steamapps\common\Barotrauma",
]
BANDAGE_RE = re.compile(r'identifier\s*=\s*"antibleeding[123]"', re.I)
TEXT_RE = re.compile(r"骨折|fracture|broken bone|bone", re.I)


def find_game():
    for p in KNOWN:
        if os.path.isdir(os.path.join(p, "Content")):
            return p
    for c in range(65, 91):
        root = chr(c) + ":\\"
        if not os.path.isdir(root):
            continue
        for sub in SUBPATHS:
            p = os.path.join(root, sub)
            if os.path.isdir(os.path.join(p, "Content")):
                return p
    return None


def xml_files(folder):
    for dp, _, files in os.walk(folder):
        for fn in files:
            if fn.lower().endswith(".xml"):
                yield os.path.join(dp, fn)


def read_lines(path):
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            return f.read().splitlines()
    except Exception:
        return []


def attr(el, name, default=""):
    name = name.lower()
    for k, v in el.attrib.items():
        if k.lower() == name:
            return v
    return default


def short(s, n=260):
    s = s.strip()
    return s if len(s) <= n else s[:n] + " …"


def section_bandage(game, L):
    L += ["", "【一】繃帶 antibleeding1/2/3 在哪些檔案、哪幾行出現"]
    content = os.path.join(game, "Content")
    shown, defs = 0, []
    for path in xml_files(content):
        lines = read_lines(path)
        hits = [i for i, ln in enumerate(lines) if BANDAGE_RE.search(ln)]
        if not hits:
            continue
        rel = os.path.relpath(path, game)
        L.append("")
        L.append("## %s（%d 處）" % (rel, len(hits)))
        for i in hits:
            if shown < 90:
                L.append("  行%d: %s" % (i + 1, short(lines[i])))
                shown += 1
            ln = lines[i]
            if re.search(r'identifier\s*=\s*"antibleeding1"', ln, re.I) \
                    and not ln.rstrip().endswith("/>") and "<" in ln:
                defs.append((rel, i, lines))
    L += ["", "【二】antibleeding1 看起來像定義的位置（印出後面 70 行）"]
    if not defs:
        L.append("（沒有找到非自閉合的 antibleeding1 行）")
    for rel, i, lines in defs[:2]:
        L += ["", "<!-- %s 行%d 起 -->" % (rel, i + 1)]
        L += lines[i:i + 70]


def section_medical_file(game, L):
    path = os.path.join(game, "Content", "Items", "Medical", "medical.xml")
    L += ["", "【三】Content/Items/Medical/medical.xml 的結構"]
    if not os.path.isfile(path):
        L.append("（檔案不存在）")
        return
    lines = read_lines(path)
    L.append("總行數：%d；前 12 行：" % len(lines))
    L += ["  " + short(x, 200) for x in lines[:12]]
    try:
        root = ET.parse(path).getroot()
    except Exception as e:
        L.append("解析失敗：%s" % e)
        return
    L.append("根元素：<%s>，直接子元素共 %d 個，前 60 個：" % (root.tag, len(list(root))))
    for c in list(root)[:60]:
        if isinstance(c.tag, str):
            L.append("  <%s> identifier=%s 屬性數=%d 子元素數=%d" % (
                c.tag, attr(c, "identifier") or "-", len(c.attrib), len(list(c))))


def load_texts(game):
    """回傳 {語言資料夾名: {小寫key: 文字}}。"""
    out = {}
    texts = os.path.join(game, "Content", "Texts")
    for folder, _, files in os.walk(texts):
        lang = os.path.relpath(folder, texts).split(os.sep)[0]
        for fn in files:
            if not fn.lower().endswith(".xml"):
                continue
            try:
                root = ET.parse(os.path.join(folder, fn)).getroot()
            except Exception:
                continue
            d = out.setdefault(lang, {})
            for el in root:
                if isinstance(el.tag, str):
                    d.setdefault(el.tag.lower(), (el.text or "").strip())
    return out


def section_afflictions(game, texts, L):
    L += ["", "【四】所有傷害狀態（identifier | 類型 | 英文名 | 中文名）"]
    en = texts.get("English", {})
    zh_key = next((k for k in texts if "chinese" in k.lower() and "trad" in k.lower()), None) \
        or next((k for k in texts if "chinese" in k.lower()), None)
    zh = texts.get(zh_key, {}) if zh_key else {}
    L.append("（中文語言資料夾：%s）" % (zh_key or "沒找到"))
    n = 0
    for path in xml_files(os.path.join(game, "Content")):
        if "affliction" not in os.path.basename(path).lower():
            continue
        try:
            root = ET.parse(path).getroot()
        except Exception:
            continue
        for el in root:
            if not isinstance(el.tag, str):
                continue
            ident = attr(el, "identifier")
            if not ident:
                continue
            key = "afflictionname." + (attr(el, "translationoverride") or ident).lower()
            L.append("  %s | %s | %s | %s" % (ident, attr(el, "type") or el.tag,
                                              en.get(key, ""), zh.get(key, "")))
            n += 1
    L.append("共 %d 個" % n)


def section_text_search(texts, game, L):
    L += ["", "【五】文字檔中含「骨折 / fracture / bone」的項目（最多 40 筆）"]
    n = 0
    for lang, d in texts.items():
        for k, v in d.items():
            if TEXT_RE.search(v) or TEXT_RE.search(k):
                L.append("  [%s] %s = %s" % (lang, k, short(v, 120)))
                n += 1
                if n >= 40:
                    return
    if n == 0:
        L.append("（一筆都沒有）")


def copy_clipboard(text):
    try:
        subprocess.run("clip", input=b"\xff\xfe" + text.encode("utf-16le"),
                       shell=True, check=True)
        return True
    except Exception:
        pass
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        r.clipboard_clear()
        r.clipboard_append(text)
        r.update()
        return True
    except Exception:
        return False


def write_out(text):
    paths = [os.path.join(BASE_DIR, OUT_NAME)]
    desk = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(desk):
        paths.append(os.path.join(desk, OUT_NAME))
    for p in paths:
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception:
            pass


def main():
    game = find_game()
    if not game:
        text = "找不到 Barotrauma 資料夾。請把這段話貼給 AI。"
    else:
        L = ["遊戲資料夾：%s" % game]
        section_bandage(game, L)
        section_medical_file(game, L)
        texts = load_texts(game)
        section_afflictions(game, texts, L)
        section_text_search(texts, game, L)
        text = "\n".join(L)
    write_out(text)
    copy_clipboard(text)
    os.startfile(os.path.join(BASE_DIR, OUT_NAME))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = "執行出錯，請把下面整段貼給 AI：\n\n" + traceback.format_exc()
        write_out(err)
        copy_clipboard(err)
        try:
            os.startfile(os.path.join(BASE_DIR, OUT_NAME))
        except Exception:
            pass
