import sys
import os
import re
import datetime
import threading
from modules.security import get_app_data_path

EDITION_FULL = "full"
EDITION_LITE = "lite"

CHANNEL_STABLE = "stable"
CHANNEL_BETA = "beta"

VERSION_INFO_URL = "https://raw.githubusercontent.com/PyRoutine/AutoVoteApp/refs/heads/main/version.json"
LITE_VERSION_INFO_URL = "https://raw.githubusercontent.com/PyRoutine/AutoVoteApp/refs/heads/main/version_lite.json"
BETA_VERSION_INFO_URL = "https://raw.githubusercontent.com/PyRoutine/AutoVoteApp/refs/heads/main/version_beta.json"
LITE_BETA_VERSION_INFO_URL = "https://raw.githubusercontent.com/PyRoutine/AutoVoteApp/refs/heads/main/version_lite_beta.json"

EDITION_CONFIG = {
    EDITION_FULL: {
        "title": "股東e票通 - 輕鬆投自動化助手",
        "subtitle": "本地端硬體金鑰加密 / 自動投票、補圖與憑證存檔",
        "welcome_desc": "本程式為輔助投票+截圖小幫手，資料皆留存於電腦內，請放心使用",
        "version_info_url": VERSION_INFO_URL,
        "beta_version_info_url": BETA_VERSION_INFO_URL,
        "exe_prefix": "AutoVote",
        "version_json": "version.json",
        "beta_version_json": "version_beta.json",
    },
    EDITION_LITE: {
        "title": "股東e票通 - 補圖與 E-Gift 小幫手",
        "subtitle": "本地端硬體金鑰加密 / 單筆補圖、E-Gift 掃描與憑證存檔",
        "welcome_desc": "本程式為補圖與 E-Gift 掃描小幫手，資料皆留存於電腦內，請放心使用",
        "version_info_url": LITE_VERSION_INFO_URL,
        "beta_version_info_url": LITE_BETA_VERSION_INFO_URL,
        "exe_prefix": "AutoVoteLite",
        "version_json": "version_lite.json",
        "beta_version_json": "version_lite_beta.json",
    },
}

app_edition = EDITION_FULL


def get_edition_config(edition=None):
    key = edition or app_edition
    return EDITION_CONFIG.get(key, EDITION_CONFIG[EDITION_FULL])


def is_beta_version(version_str):
    text = str(version_str or "").lower()
    return any(tag in text for tag in ("-beta", "-dev", "-rc", "beta"))


def is_beta_mode(version_str=None):
    return (update_channel == CHANNEL_BETA) or is_beta_version(version_str)

UI_GEOM_VERSION = 3
DEFAULT_SASH_RATIO = 0.51


# --- 自定義異常 ---
class SystemMaintenanceError(Exception):
    pass


class LoginTimeoutError(Exception):
    pass


# --- 全域變數初始化 ---
debug = 0
driver = None
voteinfolist = {}
base_path = "./screenshots/"
user_accounts = []  # 儲存格式為 [{'name': '...', 'id': '...', 'login_type': '...'}]
saved_sites = {}  # 用來儲存自訂網址的字典
browser_choice = "Edge"  # 預設瀏覽器
name_source_mode = 1
all_egift_records = {}  # 用來收集所有帳號的 E-Gift
session_egift_count = 0  # 用來紀錄這次任務遇到幾個 E-Gift

# 速率分離與視窗記憶
vote_speed = 2.0
shot_speed = 0.5
enable_cdp_block = True
main_window_geom = ""
disc_window_geom = ""
pane_sash_pos = 0
ui_geom_ver = 0

screenshot_mode = 1
manual_vote = False
default_vote = "abstain"
login_type = "券商網路下單憑證"
accept_list = []
opposite_list = []
abstain_list = []
disclaimer_agreed = False
join_draw = False  # 是否參加抽獎的預設值

session_results = {}
user_name_map = {}
execution_logs = []
ignore_update_until = 0.0  # 紀錄暫停自動檢查更新的時間戳記
update_channel = CHANNEL_STABLE  # 更新頻道：stable（正式版）或 beta（開發版測試頻道）
last_selected_site = "【不開啟任何網頁】"  # 記憶上次選擇的網頁

CONFIG_DIR = get_app_data_path()

# --- Selenium 延遲載入 (加速程式開啟) ---
_selenium_lock = threading.Lock()
_selenium_loaded = False
webdriver = None
Options = None
By = None
StaleElementReferenceException = Exception
EC = None
WebDriverWait = None
TimeoutException = TimeoutError


def ensure_selenium():
    global _selenium_loaded, webdriver, Options, By, StaleElementReferenceException, EC, WebDriverWait, TimeoutException
    if _selenium_loaded:
        return
    with _selenium_lock:
        if _selenium_loaded:
            return
        from selenium import webdriver as _webdriver
        from selenium.webdriver.edge.options import Options as _Options
        from selenium.webdriver.common.by import By as _By
        from selenium.common.exceptions import (
            StaleElementReferenceException as _StaleEx,
            TimeoutException as _TimeoutEx,
        )
        from selenium.webdriver.support import expected_conditions as _EC
        from selenium.webdriver.support.ui import WebDriverWait as _WebDriverWait
        webdriver = _webdriver
        Options = _Options
        By = _By
        StaleElementReferenceException = _StaleEx
        EC = _EC
        WebDriverWait = _WebDriverWait
        TimeoutException = _TimeoutEx
        _selenium_loaded = True


def log_msg(msg):
    now = datetime.datetime.now()
    timestamp = now.strftime("%H:%M:%S.") + f"{now.microsecond // 1000:03d}"
    log_line = f"[{timestamp}] {msg}"
    execution_logs.append(log_line)
    try:
        print(log_line)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        safe_line = log_line.encode(enc, errors="replace").decode(enc, errors="replace")
        try:
            print(safe_line)
        except Exception:
            pass
    except Exception:
        pass


def clean_filename(text):
    return re.sub(r'[\\/*?:"<>|]', "", text).strip()


def get_executable_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    else:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
