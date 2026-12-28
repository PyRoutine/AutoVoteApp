import sys
import os
import re
import types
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
parallel_workers = 1  # 多帳號並行 Worker 數（1=序列預設, 2=建議並行, 3=高速上限）
active_parallel_workers = 1  # 當前執行中任務的實際並行數（自動降速時會動態降回 1）
main_window_geom = ""
disc_window_geom = ""
pane_sash_pos = 0
ui_geom_ver = 0

# --- 多帳號並行執行緒安全鎖與執行緒隔離 ---
cert_lock = threading.Lock()     # 憑證登入與簽章互斥鎖（避免本機憑證元件與選憑證視窗衝突）
results_lock = threading.Lock()  # 共享結果字典與統計計數鎖
log_lock = threading.Lock()      # 日誌寫入鎖
io_lock = threading.Lock()       # 佇列與 E-Gift 清單寫檔鎖
_thread_local = threading.local()
_global_driver = None


def clamp_parallel_workers(value):
    try:
        n = int(value)
    except Exception:
        n = 1
    return max(1, min(3, n))


def set_worker_tag(tag=""):
    _thread_local.worker_tag = str(tag or "").strip()


def get_worker_tag():
    return getattr(_thread_local, "worker_tag", "")


def get_current_driver():
    if hasattr(_thread_local, "driver"):
        return _thread_local.driver
    if threading.current_thread() is threading.main_thread() or not get_worker_tag():
        return _global_driver
    return None


def set_current_driver(drv):
    global _global_driver
    _thread_local.driver = drv
    if threading.current_thread() is threading.main_thread() or not get_worker_tag():
        _global_driver = drv


def ensure_session_result_bucket(user_id):
    with results_lock:
        if user_id not in session_results:
            session_results[user_id] = {
                'success': [],
                'fail_vote': [],
                'fail_screenshot': [],
                'success_screenshot': [],
            }
        elif 'success_screenshot' not in session_results[user_id]:
            session_results[user_id]['success_screenshot'] = []
        return session_results[user_id]


def append_session_result(user_id, bucket_key, item):
    with results_lock:
        if user_id not in session_results:
            session_results[user_id] = {
                'success': [],
                'fail_vote': [],
                'fail_screenshot': [],
                'success_screenshot': [],
            }
        session_results[user_id].setdefault(bucket_key, []).append(item)


def increment_egift_count(delta=1):
    global session_egift_count
    with results_lock:
        session_egift_count += delta
        return session_egift_count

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
    tag = get_worker_tag()
    prefix = f"[{timestamp}] [{tag}] " if tag else f"[{timestamp}] "
    log_line = f"{prefix}{msg}"
    with log_lock:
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


class _ThreadLocalStateModule(types.ModuleType):
    """將 state.driver 透明代理至執行緒隔離儲存，使既有單執行緒與多 Worker 並行程式碼無縫相容。"""

    @property
    def driver(self):
        return get_current_driver()

    @driver.setter
    def driver(self, value):
        set_current_driver(value)


_mod_self = sys.modules.get(__name__)
if _mod_self is not None and not isinstance(_mod_self, _ThreadLocalStateModule):
    _mod_self.__class__ = _ThreadLocalStateModule
