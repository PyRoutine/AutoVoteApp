import sys
import os
import time
import io
import re
import datetime
import shutil
import hashlib
import base64
import subprocess
import threading
import uuid
import json
import queue
import glob
import urllib.parse
import ctypes
from __version__ import CURRENT_VERSION

VERSION_INFO_URL = "https://raw.githubusercontent.com/PyRoutine/AutoVoteApp/refs/heads/main/version.json"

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
user_accounts = [] # 儲存格式為 [{'name': '...', 'id': '...', 'login_type': '...'}]
saved_sites = {} # 用來儲存自訂網址的字典
browser_choice = "Edge" # 預設瀏覽器
name_source_mode = 1
all_egift_records = {} # 用來收集所有帳號的 E-Gift
session_egift_count = 0 # 用來紀錄這次任務遇到幾個 E-Gift

# 速率分離與視窗記憶
vote_speed = 2.0  
shot_speed = 0.5
main_window_geom = ""
disc_window_geom = ""
pane_sash_pos = 0
ui_geom_ver = 0
UI_GEOM_VERSION = 3
DEFAULT_SASH_RATIO = 0.51

screenshot_mode = 1 
manual_vote = False
default_vote = "abstain"
login_type = "券商網路下單憑證" 
accept_list = []
opposite_list = []
abstain_list = []
disclaimer_agreed = False
join_draw = False # 是否參加抽獎的預設值

session_results = {}
user_name_map = {}
execution_logs = []
ignore_update_until = 0.0 # 紀錄暫停自動檢查更新的時間戳記
last_selected_site = "【不開啟任何網頁】" # 記憶上次選擇的網頁

os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--log-level=3"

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

def _ensure_selenium():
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

# --- 更嚴謹的硬體金鑰衍生演算法 (與 tkinter 載入並行預熱) ---
def get_hw_key():
    creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        cmd = 'wmic baseboard get serialnumber'
        output = subprocess.check_output(cmd, shell=True, creationflags=creation_flags).decode(errors='ignore')
        hw_id = output.split('\n')[1].strip()
        
        if not hw_id or "To be filled" in hw_id or "None" in hw_id:
            cmd = 'wmic cpu get processorid'
            output = subprocess.check_output(cmd, shell=True, creationflags=creation_flags).decode(errors='ignore')
            hw_id = output.split('\n')[1].strip()
            
        if not hw_id or "To be filled" in hw_id or "None" in hw_id:
             hw_id = str(uuid.getnode())
             
    except:
        try: hw_id = str(uuid.getnode())
        except: hw_id = "Default_Fallback_Seed_12345"
        
    # 加入 Salt 與 10萬次迭代增加破解難度 (使用標準庫 hashlib 與 cryptography PBKDF2HMAC 完全等價)
    salt = b'TDCC_AutoVote_Secure_Salt_V4'
    derived = hashlib.pbkdf2_hmac('sha256', hw_id.encode(), salt, 100000, dklen=32)
    return base64.urlsafe_b64encode(derived)

_cipher_instance = None
_cipher_ready = threading.Event()

def _init_cipher_bg():
    global _cipher_instance
    try:
        from cryptography.fernet import Fernet
        _cipher_instance = Fernet(get_hw_key())
    finally:
        _cipher_ready.set()

threading.Thread(target=_init_cipher_bg, daemon=True).start()

# 在背景計算硬體金鑰的同時載入 Tkinter 並啟用 High-DPI
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from ui_widgets import (
    FONT_UI, FONT_MONO, F_BODY, F_BOLD, F_TITLE, F_MONO, THEME,
    _style_window_titlebar, _apply_window_icon, _center_window,
    RoundedBox, RoundedPill, RoundedButton,
    create_modern_button, create_bordered_text, create_card,
    ScrollableFrame, TextRedirector, configure_ttk_styles,
)
from ui_layout import build_main_widgets

def get_cipher():
    _cipher_ready.wait()
    return _cipher_instance

def encrypt_data(data_str):
    if not data_str: return ""
    return get_cipher().encrypt(data_str.encode()).decode()

def decrypt_data(encrypted_str):
    if not encrypted_str: return ""
    try:
        return get_cipher().decrypt(encrypted_str.encode()).decode()
    except:
        return "" 

def get_anonymous_dirname(user_id):
    if not user_id: return "unknown"
    return hashlib.sha256(user_id.encode()).hexdigest()

# --- 路徑處理函數 ---
def get_app_data_path():
    app_data = os.getenv('APPDATA')
    if not app_data:
        app_data = os.path.expanduser("~")
    config_dir = os.path.join(app_data, "TDCC_AutoVote_Configs")
    if not os.path.exists(config_dir):
        os.makedirs(config_dir)
    return config_dir

CONFIG_DIR = get_app_data_path()

def check_for_updates(auto=False):
    # 啟動背景執行緒來檢查網路，避免卡死主視窗 UI
    threading.Thread(target=_check_for_updates_thread, args=(auto,), daemon=True).start()

def _check_for_updates_thread(auto):
    global ignore_update_until
    
    # 如果是系統自動檢查，且目前時間還在「7天免打擾」期間內，則直接略過
    if auto and time.time() < ignore_update_until:
        return

    try:
        import requests
        timestamp = int(time.time())
        url_with_timestamp = f"{VERSION_INFO_URL}?t={timestamp}"
        
        response = requests.get(url_with_timestamp, timeout=5)
        data = response.json()
        remote_version = data.get("version")
        download_url = data.get("url")
        update_notes = data.get("notes", "無詳細更新說明")

        def parse_version(v):
            return [int(x) for x in v.split('.')]

        if parse_version(remote_version) > parse_version(CURRENT_VERSION):
            # 必須回到主執行緒 (Main Thread) 才能建立 Tkinter 視窗！
            app.after(0, lambda: _show_update_window(remote_version, download_url, update_notes, auto))
        else:
            # 只有手動點擊檢查時，才跳出「已是最新版本」的提示
            if not auto:
                app.after(0, lambda: messagebox.showinfo("檢查更新", f"目前已是最新版本 (v{CURRENT_VERSION})"))
    except Exception as e:
        if not auto:
            app.after(0, lambda err=e: messagebox.showerror("更新失敗", f"無法檢查更新，請確認網路連線。\n({err})"))

def _show_update_window(remote_version, download_url, update_notes, auto):
    update_win = tk.Toplevel()
    update_win.title("軟體更新通知")
    update_win.configure(bg=THEME["bg"])
    update_win.attributes('-topmost', True)
    update_win.minsize(440, 290)
    _apply_window_icon(update_win)
    _style_window_titlebar(update_win, THEME["header_bg"], THEME["text"])

    outer = tk.Frame(update_win, bg=THEME["bg"], padx=18, pady=16)
    outer.pack(fill="both", expand=True)

    card_box = RoundedBox(outer, radius=14, outer_bg=THEME["bg"], fill=THEME["card_bg"], border=THEME["card_border"], pad_x=18, pad_y=16, top_highlight="#FFFFFF")
    card_box.pack(fill="both", expand=True)
    content = card_box.inner

    hdr = tk.Frame(content, bg=THEME["card_bg"])
    hdr.pack(fill="x", pady=(0, 10))
    tk.Frame(hdr, bg=THEME["primary"], width=4, height=18).pack(side="left", padx=(0, 8))
    tk.Label(
        hdr,
        text="發現新版本",
        font=F_TITLE,
        bg=THEME["card_bg"],
        fg=THEME["text"],
        anchor="w",
    ).pack(side="left")

    ver_box = RoundedBox(content, radius=10, outer_bg=THEME["card_bg"], fill=THEME["subtle_bg"], border=THEME["card_border"], pad_x=12, pad_y=8)
    ver_box.pack(fill="x", pady=(0, 12))
    ver_row = ver_box.inner
    tk.Label(
        ver_row,
        text=f"目前版本：v{CURRENT_VERSION}",
        font=F_BODY,
        bg=THEME["subtle_bg"],
        fg=THEME["text_sec"],
    ).pack(side="left")
    tk.Label(
        ver_row,
        text="  ->  ",
        font=F_BOLD,
        bg=THEME["subtle_bg"],
        fg=THEME["text_muted"],
    ).pack(side="left")
    tk.Label(
        ver_row,
        text=f"最新版本：v{remote_version}",
        font=F_BOLD,
        bg=THEME["subtle_bg"],
        fg=THEME["primary"],
    ).pack(side="left")

    tk.Label(
        content,
        text="本次更新內容",
        font=F_BOLD,
        bg=THEME["card_bg"],
        fg=THEME["text_sec"],
        anchor="w",
    ).pack(fill="x", pady=(0, 4))

    notes_box = RoundedBox(content, radius=10, outer_bg=THEME["card_bg"], fill=THEME["subtle_bg"], border=THEME["card_border"], pad_x=10, pad_y=8)
    notes_box.pack(fill="both", expand=True)
    notes_text = tk.Text(
        notes_box.inner,
        height=6,
        font=F_BODY,
        bg=THEME["subtle_bg"],
        fg=THEME["text"],
        relief="flat",
        bd=0,
        padx=2,
        pady=2,
        wrap="word",
    )
    notes_text.insert("1.0", update_notes)
    notes_text.configure(state="disabled")
    notes_text.pack(fill="both", expand=True)

    ignore_var = tk.BooleanVar(value=False)
    if auto:
        ttk.Checkbutton(content, text="7天內不再自動檢查更新", variable=ignore_var, style="Modern.TCheckbutton").pack(anchor="w", pady=(10, 0))

    btn_frame = tk.Frame(content, bg=THEME["card_bg"])
    btn_frame.pack(fill="x", pady=(14, 0))

    def on_yes():
        update_win.destroy()
        perform_update(download_url)

    def on_no():
        if auto and ignore_var.get():
            global ignore_update_until
            ignore_update_until = time.time() + 7 * 24 * 60 * 60
            try: app.save_config()
            except: pass
        update_win.destroy()

    create_modern_button(btn_frame, "立即下載更新", on_yes, variant="primary", padx=18, pady=7).pack(side="right", padx=(8, 0))
    create_modern_button(btn_frame, "稍後再說", on_no, variant="secondary", padx=16, pady=6).pack(side="right")

    update_win.update_idletasks()
    req_w = max(470, update_win.winfo_reqwidth())
    req_h = max(340, update_win.winfo_reqheight())
    _center_window(update_win, req_w, req_h)

            
def perform_update(download_url):
    try:
        import requests
        import concurrent.futures

        current_exe_path = os.path.abspath(sys.executable)
        current_dir = os.path.dirname(current_exe_path)
        current_exe_name = os.path.basename(current_exe_path)
        
        if not getattr(sys, 'frozen', False):
            messagebox.showinfo("提示", "目前在開發環境(py檔)，請打包成 EXE 後再測試自動更新。")
            return

        new_exe_name = urllib.parse.unquote(download_url.split('/')[-1])
        temp_exe_name = "Update_Temp.exe"
        temp_exe_path = os.path.join(current_dir, temp_exe_name)
        bat_path = os.path.join(current_dir, "updater.bat")

        # ==========================================
        # 🎨 建立獨立的現代化下載進度條視窗
        # ==========================================
        progress_win = tk.Toplevel()
        progress_win.title("軟體更新中")
        progress_win.configure(bg=THEME["bg"])
        progress_win.attributes('-topmost', True)
        _apply_window_icon(progress_win)
        _style_window_titlebar(progress_win, THEME["header_bg"], THEME["text"])
        _center_window(progress_win, 410, 200)

        outer = tk.Frame(progress_win, bg=THEME["bg"], padx=16, pady=16)
        outer.pack(fill="both", expand=True)
        card_box = RoundedBox(outer, radius=14, outer_bg=THEME["bg"], fill=THEME["card_bg"], border=THEME["card_border"], pad_x=18, pad_y=16, top_highlight="#FFFFFF")
        card_box.pack(fill="both", expand=True)
        card = card_box.inner

        tk.Label(card, text="正在下載最新版本...", font=F_TITLE, bg=THEME["card_bg"], fg=THEME["text"]).pack(anchor="w", pady=(0, 3))
        tk.Label(card, text="下載完成前請勿關閉程式", font=F_BODY, bg=THEME["card_bg"], fg=THEME["danger"]).pack(anchor="w", pady=(0, 12))
        
        progress_var = tk.DoubleVar()
        progress_bar = ttk.Progressbar(card, variable=progress_var, maximum=100, length=330, style="Modern.Horizontal.TProgressbar")
        progress_bar.pack(fill="x", pady=4)
        
        status_label = tk.Label(card, text="準備連線...", font=F_MONO, bg=THEME["card_bg"], fg=THEME["text_sec"])
        status_label.pack(anchor="w", pady=(6, 0))
        progress_win.update()

        # ==========================================
        # 🚀 加速下載引擎 (多執行緒 + UI 連動)
        # ==========================================
        head_req = requests.head(download_url, allow_redirects=True)
        total_size = int(head_req.headers.get('content-length', 0))
        downloaded_size = 0
        lock = threading.Lock()

        if total_size > 0:
            threads_count = 8
            chunk_size = total_size // threads_count
            
            def download_range(start, end):
                nonlocal downloaded_size
                headers = {'Range': f'bytes={start}-{end}'}
                resp = requests.get(download_url, headers=headers, stream=True)
                data = bytearray()
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        data.extend(chunk)
                        with lock:
                            downloaded_size += len(chunk)
                return data
            
            with concurrent.futures.ThreadPoolExecutor(max_workers=threads_count) as executor:
                futures = []
                for i in range(threads_count):
                    start = i * chunk_size
                    end = start + chunk_size - 1 if i < threads_count - 1 else total_size - 1
                    futures.append(executor.submit(download_range, start, end))
                
                while any(not f.done() for f in futures):
                    with lock:
                        current_dl = downloaded_size
                    percent = (current_dl / total_size) * 100
                    progress_var.set(percent)
                    status_label.config(text=f"已下載: {current_dl/(1024*1024):.1f} MB / {total_size/(1024*1024):.1f} MB ({percent:.1f}%)")
                    progress_win.update()
                    time.sleep(0.05)

                with open(temp_exe_path, 'wb') as f:
                    for future in futures:
                        f.write(future.result())
        else:
            with requests.get(download_url, stream=True) as r:
                r.raise_for_status()
                with open(temp_exe_path, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=1024*1024):
                        f.write(chunk)
                        downloaded_size += len(chunk)
                        progress_bar.config(mode='indeterminate')
                        progress_bar.step(10)
                        status_label.config(text=f"已下載: {downloaded_size/(1024*1024):.1f} MB")
                        progress_win.update()

        # ==========================================
        # 🔄 下載完成，產生 BAT 腳本並重啟
        # ==========================================
        status_label.config(text="✅ 下載完成！正在重新啟動...", fg=THEME["success"])
        progress_var.set(100)
        progress_bar.config(mode='determinate')
        progress_win.update()
        time.sleep(1)
        progress_win.destroy()

        bat_content = f"""@echo off
chcp 65001 > nul
setlocal enabledelayedexpansion

cd /d "{current_dir}"
timeout /t 2 /nobreak > nul

set "retry=0"
:delete_old
if exist "{current_exe_name}" (
    del /f /q "{current_exe_name}"
    if exist "{current_exe_name}" (
        set /a retry+=1
        if !retry! lss 10 (
            timeout /t 1 /nobreak > nul
            goto delete_old
        ) else (
            goto end
        )
    )
)

if exist "{new_exe_name}" del /f /q "{new_exe_name}"
ren "{temp_exe_name}" "{new_exe_name}"
start "" "{new_exe_name}"

:end
del "%~f0"
"""
        with open(bat_path, "w", encoding="utf-8") as bat_file:
            bat_file.write(bat_content)

        subprocess.Popen(bat_path, shell=True, creationflags=subprocess.CREATE_NO_WINDOW)
        sys.exit()

    except Exception as e:
        try: progress_win.destroy() 
        except: pass
        messagebox.showerror("更新失敗", f"下載或替換檔案時發生錯誤：\n{e}")

def log_msg(msg):
    global execution_logs
    now = datetime.datetime.now()
    timestamp = now.strftime("%H:%M:%S.") + f"{now.microsecond // 1000:03d}"
    log_line = f"[{timestamp}] {msg}"
    print(log_line)
    execution_logs.append(log_line)

def clean_filename(text):
    return re.sub(r'[\\/*?:"<>|]', "", text).strip()

def get_executable_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    else:
        return os.path.dirname(os.path.abspath(__file__))

os.chdir(get_executable_dir())

def force_quit_driver(driver_instance):
    creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run("taskkill /F /IM msedge.exe /T", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creation_flags)
        subprocess.run("taskkill /F /IM msedgedriver.exe /T", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creation_flags)
    except: pass

# --- 核心功能函數 ---

def get_driver():
    _ensure_selenium()
    edge_options = Options()
    edge_options.page_load_strategy = 'eager' 
    edge_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    edge_options.add_experimental_option('useAutomationExtension', False)
    edge_options.add_argument("--disable-infobars")
    edge_options.add_argument("--disable-notifications")
    edge_options.add_argument("--disable-gpu")   
    edge_options.add_argument("--force-device-scale-factor=1")
    edge_options.add_argument("--disable-features=BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,IsolateOrigins,site-per-process")
    edge_options.add_argument("--disable-web-security")
    edge_options.add_argument("--allow-running-insecure-content")
    edge_options.add_argument("--allow-insecure-localhost")
    edge_options.add_argument("--ignore-certificate-errors")
    edge_options.add_argument("--remote-allow-origins=*")
    prefs = {
        "profile.default_content_setting_values.notifications": 2,
        "profile.managed_default_content_settings.insecure_private_network_requests": 1,
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False
    }
    edge_options.add_experimental_option("prefs", prefs)
    try:
        driver = webdriver.Edge(options=edge_options)
        try:
            screen_w = ctypes.windll.user32.GetSystemMetrics(0)
            screen_h = ctypes.windll.user32.GetSystemMetrics(1)
            
            if screen_w > 1600:
                driver.set_window_position(0, 0)
                driver.set_window_size(1550, 1000)
            else:
                target_w = int(screen_w * 0.9)
                target_h = int(screen_h * 0.9)
                pos_x = int((screen_w - target_w) / 6)
                pos_y = int((screen_h - target_h) / 5)
                driver.set_window_position(pos_x, pos_y)
                driver.set_window_size(target_w, target_h)
        except:
            driver.maximize_window()

        try:
            driver.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {
                "width": 1550,             
                "height": 1000,            
                "deviceScaleFactor": 1,    
                "mobile": False
            })
        except Exception as cdp_e:
            pass 

        return driver
    except Exception as e:
        log_msg(f"瀏覽器啟動遇到問題: {e}")
        raise e
    
def logout():
    global driver
    try:
        if driver:
            log_msg("登出中，請稍候...")
            driver.get("https://stockservices.tdcc.com.tw/evote/logout.html")
            time.sleep(0.1) 
    except: pass

def close_tdcc_upload_tab_and_back(driver_instance, original_window=None, timeout=5):
    try:
        if not original_window:
            original_window = driver_instance.current_window_handle
    except:
        original_window = None

    end_time = time.time() + timeout
    handled = False

    while time.time() < end_time:
        try: handles = driver_instance.window_handles[:]
        except: break

        for handle in handles:
            if handle == original_window: continue
            try: driver_instance.switch_to.window(handle)
            except: continue

            try: current_url = driver_instance.current_url or ""
            except: current_url = ""

            if "/TDCCWEB/upload/" in current_url:
                try: driver_instance.close()
                except: pass
                handled = True
                break

        if handled: break
        time.sleep(0.2)

    try: handles = driver_instance.window_handles[:]
    except: handles = []

    try:
        if original_window and original_window in handles:
            driver_instance.switch_to.window(original_window)
        elif handles:
            driver_instance.switch_to.window(handles[0])
    except: pass    

def pass_active_form():
    global driver, join_draw
    try:
        form_=driver.find_element(By.ID, "msgDialog")
        if "抽獎" in form_.text:
            if join_draw:
                log_msg("🎉 偵測到抽獎視窗！依設定停留 5 分鐘 (300秒) 讓您手動參加...")
                time.sleep(300)
                log_msg("⏳ 5 分鐘結束，關閉提示繼續自動流程...")
            try:
                driver.find_element(By.ID, "msgDialog_okBtn").click()
            except:
                pass
    except:
        pass
        
    try:
        form_btn=driver.find_element(By.ID, "comfirmDialog_skipBtn")
        if "抽獎" in form_btn.text:
            if join_draw:
                log_msg("🎉 偵測到抽獎活動！依設定停留 5 分鐘 (300秒) 讓您手動參加...")
                time.sleep(300)
                log_msg("⏳ 5 分鐘結束，點擊略過繼續自動流程...")
            try:
                form_btn.click()
            except:
                pass
    except:
        pass

def autoLogin(user_ID, current_login_type="券商網路下單憑證"):
    global driver, vote_speed
    _ensure_selenium()
    log_msg(f"正在為您登入帳號: {user_ID} ({current_login_type})")
    
    base_wait = 0.1 * vote_speed
    try:
        driver.set_page_load_timeout(30) 
        driver.set_script_timeout(30)
        driver.implicitly_wait(0.2)
    except: pass

    try: driver.get("https://stockservices.tdcc.com.tw/evote/login/shareholder.html")
    except: pass

    input_timeout = max(2.0, 10.0 * vote_speed)
    start_wait = time.time()
    while time.time() - start_wait < input_timeout:

        try:
            msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
            if msg_btns and msg_btns[0].is_displayed():
                log_msg("首頁偵測到系統對話框 (機器人驗證)，嘗試關閉...")
                msg_btns[0].click()
                time.sleep(0.1)
        except: pass
        
        try:
            robot_close = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
            if robot_close and robot_close[0].is_displayed():
                log_msg("首頁偵測到機器人驗證/系統提示，嘗試關閉...")
                robot_close[0].click()
                time.sleep(0.1)
        except: pass

        try:
            driver.find_element(By.NAME,"pageIdNo").clear()
            driver.find_element(By.NAME,"pageIdNo").send_keys(user_ID)
            break
        except: time.sleep(base_wait)
    
    try: 
        log_msg(f"選擇登入方式: {current_login_type}")
        driver.find_element(By.NAME,"caType").send_keys(current_login_type)
    except: pass
    
    try: driver.find_element(By.ID, 'loginBtn').click()
    except: pass
    
    is_mobile_or_natural = False
    if current_login_type == "券商網路下單憑證":
        HARD_TIMEOUT_SECONDS = 20.0
        log_msg("等待券商憑證驗證 (限時20秒)...")
    else:
        is_mobile_or_natural = True
        HARD_TIMEOUT_SECONDS = 120.0
        log_msg(f"等待{current_login_type} (請注意手機/插卡，限時2分鐘)...")
    
    login_start_time = time.time()
    
    while True:
        if time.time() - login_start_time > HARD_TIMEOUT_SECONDS:
            log_msg(f"登入超時 (超過{int(HARD_TIMEOUT_SECONDS)}秒)，強制換下一個。")
            raise LoginTimeoutError("Timeout")

        time.sleep(base_wait*0.5) 

        try:
            msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
            if msg_btns and msg_btns[0].is_displayed():
                log_msg("登入期間偵測到系統對話框 (機器人驗證)，嘗試關閉...")
                msg_btns[0].click()
                time.sleep(0.1)
                try: 
                    driver.find_element(By.ID, 'loginBtn').click() # 關閉後立刻再按一次登入
                    log_msg("已重新點擊登入按鈕")
                except: pass
        except: pass
        
        try:
            robot_close = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
            if robot_close and robot_close[0].is_displayed():
                log_msg("登入等待期間偵測到機器人驗證/系統提示，嘗試關閉...")
                robot_close[0].click()
                time.sleep(0.1)
                try: 
                    driver.find_element(By.ID, 'loginBtn').click() # 關閉後立刻再按一次登入
                    log_msg("已重新點擊登入按鈕")
                except: pass
        except: pass
        
                
        try:
            try:
                WebDriverWait(driver, 1).until(EC.alert_is_present())
                alert = driver.switch_to.alert
                log_msg(f"偵測到網頁訊息，嘗試關閉...")
                alert.accept() 
                raise LoginTimeoutError("Cert Error Alert")
            except TimeoutException:
                pass
        except LoginTimeoutError: raise
        except: pass

        try:
            current_url = driver.current_url
            login_success = False
            
            if is_mobile_or_natural:
                if "tc_estock_welshas" in current_url:
                    login_success = True
            else:
                if "login/shareholder" not in current_url:
                    login_success = True

            if login_success:
                if "tc_estock_welshas" not in current_url:
                     driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                
                try: driver.execute_script("document.body.style.zoom = '100%'")
                except: pass
                break
        except: pass

        try:
            if "系統維護中" in driver.find_element(By.TAG_NAME,'body').text:
                raise SystemMaintenanceError("System Maintenance")
        except SystemMaintenanceError: raise
        except: pass

        # ------------------- 登入後的雜項彈窗清理 (包含Email抽獎、同意條款等) -------------------
        for _ in range(3): # 循環3次，對付連續跳出的多重彈窗
            # 1. 通用系統確認按鈕
            try: 
                btn = driver.find_element(By.ID, "comfirmDialog_okBtn")
                if btn.is_displayed(): btn.click(); time.sleep(0.5)
            except: pass
            
            # 2. 抽獎/Email 專用略過按鈕
            try:
                skip_btn = driver.find_element(By.ID, "comfirmDialog_skipBtn")
                if skip_btn.is_displayed(): skip_btn.click(); time.sleep(0.5)
            except: pass
            
            # 3. 找尋「略過」、「稍後」、「不參加」等文字按鈕 (對付各種 Email 填寫變化)
            try:
                text_btns = driver.find_elements(By.XPATH, "//button[contains(text(),'略過')] | //button[contains(text(),'稍後')] | //button[contains(text(),'不參加')] | //a[contains(text(),'略過')] | //a[contains(text(),'稍後')]")
                for tb in text_btns:
                    if tb.is_displayed():
                        tb.click()
                        time.sleep(0.5)
                        break
            except: pass

            # 4. 同意條款流程 (閱讀條款 -> 打勾 -> 同意)
            try:
                agree_link = driver.find_element(By.CSS_SELECTOR, 'a[id="agreeLink"]')
                if agree_link.is_displayed():
                    original_window = driver.current_window_handle
                    old_handles = set(driver.window_handles)
                    agree_link.click()
                    for _ in range(20):
                        try:
                            if len(set(driver.window_handles) - old_handles) > 0: break
                        except: pass
                        time.sleep(0.2)
                    close_tdcc_upload_tab_and_back(driver, original_window=original_window, timeout=5)
                    time.sleep(0.5)
            except: pass

            try:
                agree_terms = driver.find_element(By.CSS_SELECTOR, 'input[id="agreeTerms"]')
                if agree_terms.is_displayed() and not agree_terms.is_selected():
                    agree_terms.click(); time.sleep(0.5)
            except: pass

            try:
                agree_btn = driver.find_element(By.CSS_SELECTOR, 'a[class="btnAgree btn-style btn-b btn-lg"]')
                if agree_btn.is_displayed(): agree_btn.click(); time.sleep(0.5)
            except: pass

            # 5. 其他莫名其妙的 btn1
            try:
                btn1 = driver.find_element(By.NAME, 'btn1')
                if btn1.is_displayed(): btn1.click(); time.sleep(0.5)
            except: pass

def process_single_revoke():
    global driver, vote_speed
    base_wait = 0.1 * vote_speed
    try:
        log_msg("進入撤銷確認頁面...")
        time.sleep(base_wait)
        
        miss_count = 0  # 新增：用來記錄連續找不到按鈕的次數
        
        for step in range(1, 20): 
            confirm_clicked = False
            time.sleep(base_wait)
            
            # 尋找第一種：一般網頁按鈕
            btns = driver.find_elements(By.XPATH, "//button[contains(text(),'確認')] | //a[contains(text(),'確認')] | //button[contains(text(),'確定')] | //input[@value='確認' or @value='確定']")
            for btn in btns:
                try:
                    if btn.is_displayed():
                        btn.click()
                        confirm_clicked = True
                        log_msg(f"已點擊確認 (網頁按鈕)。")
                        break
                except: pass
                
            # 尋找第二種：系統提示視窗
            if not confirm_clicked:
                try:
                    msg_btn = driver.find_element(By.ID, "msgDialog_okBtn")
                    if msg_btn.is_displayed():
                        msg_btn.click()
                        confirm_clicked = True
                        log_msg(f"已同意確認 (系統提示視窗)。")
                except: pass

            # 尋找第三種：瀏覽器原生警告彈窗
            if not confirm_clicked:
                try:
                    alert = driver.switch_to.alert
                    alert_text = alert.text
                    alert.accept()
                    confirm_clicked = True
                    log_msg(f"已同意確認 (瀏覽器警告)，內容: [{alert_text}]")
                except: pass

            # 💡 智慧跳過邏輯：
            if confirm_clicked:
                miss_count = 0  # 如果有點到按鈕，代表還在確認流程中，重置計數器
            else:
                miss_count += 1 # 沒找到按鈕，累積失敗次數
                
            # 為了避免網頁只是稍微延遲，我們容忍「連續 2 次」找不到
            # 如果連續 2 次都沒按鈕，就認定確認流程已經結束，直接跳出迴圈
            if miss_count >= 3:
                log_msg("已無更多確認按鈕，直接進入下一步...")
                break

        log_msg("等待手動介入選擇憑證... (請在跳出的視窗中操作)")
        log_msg("程式正在背景偵測彈出的視窗，並會自動幫您點擊最後的確認按鈕...")
        
        timeout_wait = 100 
        start_wait = time.time()
        
        initial_windows = driver.window_handles
        logged_windows = set(initial_windows)
        logged_modals = set()

        while time.time() - start_wait < timeout_wait:
            try:
                current_windows = driver.window_handles
                for w in current_windows:
                    if w not in logged_windows:
                        driver.switch_to.window(w)
                        w_title = driver.title
                        w_url = driver.current_url
                        w_text = driver.find_element(By.TAG_NAME, "body").text.replace('\n', ' ')[:100] 
                        log_msg(f"[偵測到新視窗] 標題: {w_title}")
                        log_msg(f"   - 網址: {w_url}")
                        log_msg(f"   - 內容預覽: {w_text}...")
                        logged_windows.add(w)
                        driver.switch_to.window(initial_windows[0]) 
            except Exception:
                try: driver.switch_to.window(initial_windows[0])
                except: pass

            try:
                dialogs = driver.find_elements(By.CSS_SELECTOR, "div.modal, div.dialog, div[role='dialog'], iframe")
                for d in dialogs:
                    if d.is_displayed():
                        d_text = d.text.strip().replace('\n', ' ')
                        if d_text and d_text not in logged_modals and len(d_text) > 5:
                            log_msg(f"[偵測到網頁對話框] 內容: {d_text[:100]}...")
                            logged_modals.add(d_text)
            except: pass

            try:
                final_msg_btn = driver.find_element(By.ID, "msgDialog_okBtn")
                if final_msg_btn.is_displayed():
                    final_msg_btn.click()
                    log_msg("已自動點擊憑證簽署後的最後確認按鈕 (msgDialog)！")
                    time.sleep(base_wait)
            except: pass

            try:
                final_alert = driver.switch_to.alert
                alert_msg = final_alert.text
                final_alert.accept()
                log_msg(f"已自動同意憑證簽署後的警告視窗: [{alert_msg}]")
                time.sleep(base_wait)
            except: pass

            # --- 🚀 終極優化：精準偵測撤銷成功頁面 ---
            try:
                current_url = driver.current_url
                body_text = driver.find_element(By.TAG_NAME, "body").text
                
                # 利用你提供的關鍵網址與文字，精準判定是否已經到了最後一步
                if "01_repeal.html" in current_url or "資料處理成功" in body_text:
                    log_msg("✅ 偵測到「資料處理成功」最終確認頁面！")
                    
                    final_btns = driver.find_elements(By.XPATH, "//button[contains(text(),'確認')] | //a[contains(text(),'確認')] | //input[@value='確認' or @value='確定']")
                    for f_btn in final_btns:
                        if f_btn.is_displayed():
                            try:
                                f_btn.click() # 先嘗試一般點擊
                            except:
                                driver.execute_script("arguments[0].click();", f_btn) # 被擋住就用 JS 強制點擊
                            log_msg("已點擊確認，撤銷完成！")
                            time.sleep(base_wait)
                            return True # ✨ 核心關鍵：點完馬上判定成功跳出迴圈，不用等畫面慢慢跳轉回列表！
            except: pass
            # ------------------------------------------

            # 保留原本的防呆機制，如果因為某些原因直接跳回列表，也能判定成功
            try:
                if "tc_estock_welshas" in driver.current_url and driver.find_elements(By.NAME, 'qryStockId'):
                    log_msg("偵測到已返回列表頁面，接續下一筆。")
                    time.sleep(base_wait)
                    return True
            except: pass
            
            time.sleep(base_wait)
            
        log_msg("等待手動操作與最後確認超時！")
        return False
        
    except Exception as e:
        log_msg(f"撤銷流程發生錯誤: {e}")
        return False

def auto_revoke(user_id, mode, stock_list):
    global driver
    base_wait = 0.1 * vote_speed
    try:
        if "tc_estock_welshas" not in driver.current_url:
            driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
        
        for _ in range(50): 
            if driver.find_elements(By.NAME,'qryStockId'): break
            time.sleep(base_wait)

        if mode == "specific":
            for stock_id in stock_list:
                log_msg(f"正在搜尋並嘗試撤銷代號: {stock_id}")
                
               # --- 【優化：處理留 Email 或抽獎等干擾視窗】 ---
                pass_active_form() 
                for _ in range(3): # 降為 3 次即可
                    clicked_anything = False
                    try:
                        skip_btns = driver.find_elements(By.ID, "comfirmDialog_skipBtn")
                        if skip_btns and skip_btns[0].is_displayed(): skip_btns[0].click(); clicked_anything = True
                        
                        msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                        if msg_btns and msg_btns[0].is_displayed(): msg_btns[0].click(); clicked_anything = True
                        
                        robot_close = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                        if robot_close and robot_close[0].is_displayed(): robot_close[0].click(); clicked_anything = True
                    except: pass
                    
                    if not clicked_anything:
                        break # 如果這次迴圈沒有發現任何彈窗，直接跳出，不要傻等！
                    time.sleep(base_wait)
                # ----------------------------------------------
                
                driver.find_element(By.NAME,'qryStockId').clear()
                driver.find_element(By.NAME,'qryStockId').send_keys(stock_id)
                
                # --- 【強化：雙重保險點擊查詢】 ---
                search_btn = driver.find_element(By.CSS_SELECTOR,'a[onclick="qryByStockId();"]')
                try:
                    search_btn.click() # 一般點擊
                except:
                    # 如果還是被看不見的元素擋住，改用 JS 強制觸發，無視遮罩
                    driver.execute_script("arguments[0].click();", search_btn)
                # ----------------------------------
                
                time.sleep(base_wait)
                
                try:
                    rows = driver.find_elements(By.TAG_NAME,'tr')
                    if len(rows) > 1 and str(stock_id) in rows[1].text:
                        
                        # --- 【新增防護：準備點擊撤銷前，再清一次突然跳出來的遮罩】 ---
                        try:
                            msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                            if msg_btns and msg_btns[0].is_displayed(): msg_btns[0].click()
                            
                            robot_close = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                            if robot_close and robot_close[0].is_displayed(): robot_close[0].click()
                            time.sleep(base_wait)
                        except: pass
                        # --------------------------------------------------------

                        revoke_links = rows[1].find_elements(By.XPATH, ".//a[contains(text(),'撤銷')]")
                        if revoke_links:
                            # --- 【強化：加入 JS 強制點擊，就算被擋住硬點】 ---
                            try:
                                revoke_links[0].click()
                            except:
                                driver.execute_script("arguments[0].click();", revoke_links[0])
                            # -----------------------------------------------
                            
                            is_success = process_single_revoke()
                            if is_success:
                                session_results[user_id]['success'].append(str(stock_id))
                            else:
                                session_results[user_id]['fail_vote'].append(str(stock_id))
                        else:
                            log_msg(f"[{stock_id}] 找不到撤銷按鈕，可能尚未投票或無法撤銷。")
                            session_results[user_id]['fail_vote'].append(f"{stock_id} (無法撤銷)")
                    else:
                        log_msg(f"找不到代號: {stock_id}")
                except Exception as e:
                    log_msg(f"搜尋或點擊 [{stock_id}] 時出錯: {e}")
                
                if "tc_estock_welshas" not in driver.current_url:
                     driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                     time.sleep(base_wait)

        elif mode == "all":
            log_msg("開始掃描並撤銷所有已投票項目...")
            while True:
                found_revoke = False
                
                # --- 【優化：掃描前先處理留 Email 或抽獎等干擾視窗】 ---
                pass_active_form()
                for _ in range(3):
                    clicked_anything = False
                    try:
                        skip_btns = driver.find_elements(By.ID, "comfirmDialog_skipBtn")
                        if skip_btns and skip_btns[0].is_displayed(): skip_btns[0].click(); clicked_anything = True
                        
                        msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                        if msg_btns and msg_btns[0].is_displayed(): msg_btns[0].click(); clicked_anything = True
                        
                        robot_close = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                        if robot_close and robot_close[0].is_displayed(): robot_close[0].click(); clicked_anything = True
                    except: pass
                    
                    if not clicked_anything:
                        break # 沒有彈窗直接跳出
                    time.sleep(base_wait)
                # ---------------------------------------------------------

                try:
                    # 🚀 神級優化：直接用 XPATH 叫瀏覽器找出「有撤銷按鈕」的列，不用一行一行慢慢找了！
                    target_rows = driver.find_elements(By.XPATH, "//tr[.//a[contains(text(),'撤銷')]]")
                    if target_rows:
                        for row in target_rows:
                            try:
                                revoke_links = row.find_elements(By.XPATH, ".//a[contains(text(),'撤銷')]")
                                if revoke_links and revoke_links[0].is_displayed():
                                    row_text = row.text.split(" ")
                                    t_id = row_text[0]
                                    log_msg(f"發現可撤銷項目: {t_id}")
                                    
                                    # --- 【新增強化：加入 JS 強制點擊，無視遮罩硬點】 ---
                                    try:
                                        revoke_links[0].click()
                                    except:
                                        driver.execute_script("arguments[0].click();", revoke_links[0])
                                    # -------------------------------------------------
                                    
                                    found_revoke = True
                                    is_success = process_single_revoke()
                                    if is_success:
                                        session_results[user_id]['success'].append(str(t_id))
                                    else:
                                        session_results[user_id]['fail_vote'].append(str(t_id))
                                        
                                    # --- 🚀 配速優化：手動命令瀏覽器光速回到列表頁 ---
                                    if "tc_estock_welshas" not in driver.current_url:
                                        driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                                        time.sleep(base_wait)
                                    # -----------------------------------------------------
                                    break
                            except StaleElementReferenceException:
                                continue
                except Exception as e:
                    log_msg(f"掃描列表錯誤: {e}")
                
                if not found_revoke:
                    log_msg("------ 本帳號已無可撤銷項目 ------")
                    break

        return 0
    except Exception as e:
        log_msg(f"撤銷任務失敗: {e}")
        return 1

def voting():
    global default_vote, manual_vote, accept_list, opposite_list, abstain_list, driver, vote_speed
    try: driver.implicitly_wait(0)
    except: pass
    base_wait = 0.1 * vote_speed
    start_time = time.time()
    max_vote_time = max(30.0, 300.0 * vote_speed)

    log_msg("進入投票頁面，開始偵測按鈕與流程...")

    # 用來避免某些重複洗頻的 Log
    logged_hidden_robot = False

    while time.time() - start_time < max_vote_time: 
        try:
            time.sleep(base_wait) 
            
            # 1. 處理機器人驗證與系統提示框 ($.modal.close)
            try:
                robot_close = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="$.modal.close();return false;"]')
                if robot_close:
                    if robot_close[0].is_displayed():
                        log_msg("偵測到『機器人驗證或系統提示』視窗！嘗試點擊關閉...")
                        robot_close[0].click()
                        log_msg("已發送關閉指令。")
                        time.sleep(base_wait * 3)
                        continue
                    elif not logged_hidden_robot:
                        log_msg("發現機器人驗證按鈕")
                        logged_hidden_robot = True # 只印一次避免洗畫面
            except Exception as e:
                log_msg(f"處理機器人驗證時發生錯誤: {e}")

            # 2. 處理「略過」按鈕
            try:
                ignore_btns = driver.find_elements(By.CSS_SELECTOR, 'button[onclick*="ignoreVote"]')
                if ignore_btns and ignore_btns[0].is_displayed():
                    log_msg("偵測到『略過』按鈕，嘗試點擊...")
                    ignore_btns[0].click()
                    log_msg("已點擊略過。")
                    time.sleep(base_wait * 5)
                    continue
            except Exception as e:
                pass # 避免干擾主流程

            # 3. 處理「選擇權未行使」等特殊頁面
            try:
                body_list = driver.find_elements(By.TAG_NAME, "body")
                if body_list:
                    body_text = body_list[0].text
                    if "選擇權" in body_text and "未行使" in body_text:
                        clicked_backup = False
                        code_btns = driver.find_elements(By.CSS_SELECTOR, "button[onclick*='Next'], button[onclick*='goNext'], a[onclick*='Next']")
                        for btn in code_btns:
                            if btn.is_displayed():
                                log_msg("處理選擇權頁面，點擊下一步 (代碼綁定)...")
                                btn.click(); clicked_backup = True; break
                        
                        if not clicked_backup:
                            text_btns = driver.find_elements(By.XPATH, "//button[contains(text(),'下一步')] | //a[contains(text(),'下一步')]")
                            if text_btns and text_btns[0].is_displayed():
                                log_msg("處理選擇權頁面，點擊下一步 (文字綁定)...")
                                text_btns[0].click(); clicked_backup = True
                        
                        if clicked_backup:
                            time.sleep(base_wait * 2)
                            continue
            except StaleElementReferenceException: continue 
            except: pass

            # 4. 處理一般訊息對話框 (msgDialog)
            try:
                msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                if msg_btns and msg_btns[0].is_displayed():
                    log_msg("偵測到系統訊息對話框，嘗試點擊確認...")
                    msg_btns[0].click()
                    continue
            except: pass

            # 5. 處理完成按鈕 (doProcess) -> 這是成功投完的最後一步
            try:
                finish_btns = driver.find_elements(By.CSS_SELECTOR, 'button[onclick="doProcess();"]')
                if finish_btns and finish_btns[0].is_displayed():
                    log_msg("偵測到『完成投票』按鈕，點擊送出！")
                    finish_btns[0].click()
                    return True # 成功結束
            except: pass

            # 6. 執行投票動作 (點擊贊成/反對/棄權)
            clicked_vote = False
            try:
                js_script = ""
                if default_vote == "accept":
                    js_script = "var a = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(1)'); if(a) { a.click(); return true; } else { return false; }"
                elif default_vote == "opposite":
                    js_script = "var a = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(2)'); if(a) { a.click(); return true; } else { return false; }"
                elif default_vote == "abstain":
                    js_script = "var a = document.querySelector('table.c-votelist_docSection tr:nth-child(2) td:nth-child(2) a:nth-child(3)'); if(a) { a.click(); return true; } else { return false; }"
                
                if js_script:
                    if driver.execute_script(js_script): 
                        if not getattr(driver, '_logged_vote_action', False): # 簡單防止重複洗頻
                            log_msg(f"已透過腳本執行預設投票")
                            driver._logged_vote_action = True
                        clicked_vote = True

                if manual_vote:
                     rows = driver.find_elements(By.XPATH,'//td/input[@type="radio"]/../..')
                     for row in rows:
                         txt = row.text
                         if any(k in txt for k in accept_list):
                             r_btns = row.find_elements(By.CSS_SELECTOR, 'input[value="A"]')
                             if r_btns: r_btns[0].click(); clicked_vote = True
                         elif any(k in txt for k in opposite_list):
                             r_btns = row.find_elements(By.CSS_SELECTOR, 'input[value="O"]')
                             if r_btns: r_btns[0].click(); clicked_vote = True
                         elif any(k in txt for k in abstain_list):
                             r_btns = row.find_elements(By.CSS_SELECTOR, 'input[value="C"]')
                             if r_btns: r_btns[0].click(); clicked_vote = True
                     if clicked_vote:
                         log_msg("已依據關鍵字清單執行手動投票。")
            except: pass

            if clicked_vote: time.sleep(base_wait)

            # 7. 處理推進流程的按鈕 (確認投票結果、下一步)
            action_taken = False
            
            # 7-1. 確認投票結果
            confirm_btns = driver.find_elements(By.XPATH, "//button[contains(text(),'確認投票結果')] | //a[contains(text(),'確認投票結果')]")
            for btn in confirm_btns:
                try:
                    if btn.is_displayed():
                        log_msg("準備點擊『確認投票結果』...")
                        btn.click()
                        action_taken = True
                        break
                except StaleElementReferenceException: continue 

            # 7-2. 下一步
            if not action_taken:
                next_btns = driver.find_elements(By.XPATH, "//button[contains(text(),'下一步')] | //a[contains(text(),'下一步')]")
                for btn in next_btns:
                    try:
                        if btn.is_displayed():
                            log_msg("準備點擊『下一步』...")
                            btn.click()
                            action_taken = True
                            time.sleep(base_wait * 2)
                            break 
                    except StaleElementReferenceException: continue

            # 7-3. 其他腳本觸發的流程按鈕
            if not action_taken:
                selectors = ['button[onclick="voteObj.checkVote(); return false;"]', 'button[onclick="voteObj.ignoreVote();voteObj.goNext(); return false;"]', 'button[onclick="voteObj.checkMeetingPartner(); return false;"]']
                for sel in selectors:
                    btns = driver.find_elements(By.CSS_SELECTOR, sel)
                    for btn in btns:
                        try:
                            if btn.is_displayed():
                                log_msg("點擊系統流程輔助按鈕...")
                                btn.click()
                                action_taken = True
                                break 
                        except StaleElementReferenceException: continue
                    if action_taken: break
            
            # 8. 處理放棄按鈕 (防呆)
            if not action_taken:
                gu_btn = driver.find_elements(By.CSS_SELECTOR, 'a[href="javascript:giveUp();"]')
                if gu_btn and gu_btn[0].is_displayed():
                    log_msg("發現『放棄』按鈕，執行點擊...")
                    gu_btn[0].click()

        except StaleElementReferenceException:
            # 這是 Selenium 常見狀況，代表網頁正在刷新，元素失效，直接繼續下一次迴圈即可
            continue
        except Exception as e:
            # 捕捉其他未預期的錯誤，但不中斷迴圈
            pass

    log_msg("投票流程超時，未能完成該筆投票。")
    return False

def autovote(user_ID):
    global driver, voteinfolist, session_results, vote_speed
    try: driver.implicitly_wait(0)
    except: pass
    
    if user_ID not in session_results:
        session_results[user_ID] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}

    failed_attempts = set()
    base_wait = 0.1 * vote_speed

    try:
        log_msg("開始自動掃描未投票項目...")
        pass_active_form()
        if "tc_estock_welshas" not in driver.current_url:
            driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
        
        for _ in range(50): 
            if driver.find_elements(By.NAME,'qryStockId'): break
            time.sleep(base_wait)
            
        log_msg("------ 列表掃描中 ------")
        page_turn_count = 0  # === ✨ 新增：翻頁計數器 ===
        
        while True:
            pass_active_form()
            try:
                # 🚀 神級優化：直接用 XPATH 一次性篩選出包含「未投票」文字的列
                target_rows = driver.find_elements(By.XPATH, "//tr[contains(., '未投票')]")
                target_row = None; target_stock_id = ""; target_stock_name = ""

                if target_rows:
                    for row in target_rows:
                        try:
                            row_text = row.text
                            if "未投票" in row_text:
                                parts = row_text.split(" ")
                                s_id = parts[0]
                                if s_id in failed_attempts: continue
                                target_row = row
                                target_stock_id = s_id
                                target_stock_name = parts[1] if len(parts) > 1 else ""
                                break
                        except StaleElementReferenceException:
                             continue 

                if target_row:
                    log_msg(f"發現未投票: {target_stock_id} {target_stock_name}")
                    
                    # === 局部重試機制 (解決 StaleElement 導致的漏投) ===
                    retry_count = 0
                    success_this_row = False
                    
                    while retry_count < 3 and not success_this_row:
                        try:
                            # 重新定位該行元素，避免上一秒抓到的 target_row 已經過期失效
                            current_rows = driver.find_elements(By.XPATH, f"//tr[contains(., '{target_stock_id}') and contains(., '未投票')]")
                            if not current_rows:
                                log_msg(f"[{target_stock_id}] 畫面已找不到該筆未投票，可能已處理或跳頁...")
                                break # 跳出局部重試
                                
                            safe_row = current_rows[0]
                            tds = safe_row.find_elements(By.TAG_NAME,'td')
                            
                            if len(tds) > 3:
                                btns = tds[3].find_elements(By.TAG_NAME,'a')
                                if btns:
                                    try:
                                        btns[0].click() 
                                    except Exception:
                                        driver.execute_script("arguments[0].click();", btns[0])
                                    
                                    time.sleep(base_wait * 2) 
                                    
                                    msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                                    if msg_btns and msg_btns[0].is_displayed():
                                        try: msg_btns[0].click()
                                        except: pass

                                    is_success = voting()
                                    record_text = f"{target_stock_id} {target_stock_name}".strip()
                                    
                                    if is_success:
                                        if user_ID not in voteinfolist: voteinfolist[user_ID] = {}
                                        if isinstance(voteinfolist[user_ID], list): 
                                            voteinfolist[user_ID] = {sid: 0 for sid in voteinfolist[user_ID]}
                                        
                                        if target_stock_id not in voteinfolist[user_ID]:
                                            voteinfolist[user_ID][target_stock_id] = 0
                                        write_voteinfolist(voteinfolist)
                                        session_results[user_ID]['success'].append(record_text)
                                        log_msg(f"[{target_stock_id}] 投票成功！")
                                    else:
                                        session_results[user_ID]['fail_vote'].append(record_text)
                                        log_msg(f"[{target_stock_id}] 投票未完成")
                                        failed_attempts.add(target_stock_id)
                                    
                                    success_this_row = True 
                                    
                                    if "tc_estock_welshas" not in driver.current_url:
                                         driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                                         time.sleep(base_wait * 2)
                                else:
                                    raise Exception("找不到進入投票的 <a> 按鈕")
                            else:
                                raise Exception("表格 <td> 欄位數量不足")
                                
                        except StaleElementReferenceException:
                            retry_count += 1
                            log_msg(f"[{target_stock_id}] 元素失效 (畫面刷新)，進行第 {retry_count} 次重試...")
                            time.sleep(base_wait * 2)
                        except Exception as e:
                            retry_count += 1
                            log_msg(f"[{target_stock_id}] 單筆處理異常: {e}，進行第 {retry_count} 次重試...")
                            time.sleep(base_wait * 2)
                            
                    if not success_this_row:
                        log_msg(f"[{target_stock_id}] 連續重試 3 次失敗，放棄此筆，繼續下一筆。")
                        failed_attempts.add(target_stock_id)
                        if "tc_estock_welshas" not in driver.current_url:
                            driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
                            time.sleep(base_wait * 2)

                else:
                    # === ✨ 新增：自動翻頁檢查機制 (最多翻 2 頁) ===
                    found_next_page = False
                    
                    if page_turn_count < 2:  # 限制判斷：小於 2 次才允許翻頁
                        try:
                            next_btns = driver.find_elements(By.XPATH, "//a[contains(text(),'下一頁') or contains(text(),'下頁')] | //button[contains(text(),'下一頁') or contains(text(),'下頁')] | //input[@value='下一頁' or @value='下頁']")
                            
                            for btn in next_btns:
                                if btn.is_displayed():
                                    btn_class = btn.get_attribute("class") or ""
                                    if "disable" not in btn_class.lower():
                                        page_turn_count += 1 # 翻頁前計數 +1
                                        log_msg(f"目前頁面無未投票，翻至第 {page_turn_count + 1} 頁檢查 (剩餘額度: {2 - page_turn_count})...")
                                        try:
                                            btn.click()
                                        except:
                                            driver.execute_script("arguments[0].click();", btn)
                                        time.sleep(base_wait * 3)
                                        found_next_page = True
                                        break
                        except Exception as page_e:
                            log_msg(f"翻頁檢查時發生錯誤: {page_e}")
                    else:
                        log_msg("已達最大自動翻頁限制 (2頁)，停止往下掃描以節省時間。")
                        
                    if found_next_page:
                        continue 
                    else:
                        log_msg(f"------ 頁面掃描完畢，本帳號無待辦事項 ------")
                        break
            except Exception as e:
                log_msg(f"列表掃描錯誤: {e}"); return 1
        return 0
    except Exception as e:
        log_msg(f"Autovote 執行失敗: {e}"); return 1

def screenshot(user_id, info, override_name=None):
    global base_path, screenshot_mode, driver, user_name_map, shot_speed # <--- 修正：將 time_speed 改為 shot_speed
    try:
        from PIL import Image
        driver.execute_script("""
            document.body.style.width = '1600px';      
            document.body.style.minWidth = '1600px';   
            document.body.style.marginLeft = '0px';
            document.body.style.zoom = '1.1'; 
        """)
        time.sleep(0.2 * shot_speed) # <--- 修正：套用分離後的截圖等待速度

        x_start, y_start = 255, 170
        width_rect, height_rect = 1248, 339
        
        body_el = driver.find_element(By.TAG_NAME, "body")
        png_data = body_el.screenshot_as_png
        
        img = Image.open(io.BytesIO(png_data))
        
        left = x_start
        top = y_start
        right = x_start + width_rect
        bottom = y_start + height_rect
        
        cropped_img = img.crop((left, top, min(img.width, right), min(img.height, bottom)))
        
        display_name = override_name if override_name else user_name_map.get(user_id, str(user_id))
        stock_name = info[1].replace('*','')
        stock_name = clean_filename(stock_name)
        if len(stock_name) > 20: stock_name = stock_name[:20]

        date_prefix = datetime.datetime.now().strftime("%Y%m%d")

        if screenshot_mode == 1:
            save_dir = os.path.join(base_path, display_name)
            filename = f"{date_prefix}_{info[0]}_{stock_name}.png"
        else:
            safe_display_name = display_name if len(display_name) < 10 else display_name[:10]
            save_dir = base_path
            filename = f"{date_prefix}_{info[0]}_{stock_name}_{safe_display_name}.png"

        if not os.path.exists(save_dir): os.makedirs(save_dir)
        cropped_img.save(os.path.join(save_dir, filename))
        
        try: img.close()
        except: pass
        
        log_msg(f"截圖已保存: {filename}")
        return 0
    except Exception as e:
        log_msg(f"截圖失敗: {e}")
        return 1

def auto_screenshot(user_id, stock_id):
    global driver, session_results, user_name_map, shot_speed, name_source_mode
    try: driver.implicitly_wait(0.01)
    except: pass
    
    if user_id not in session_results:
        session_results[user_id] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}
    if 'success_screenshot' not in session_results[user_id]:
        session_results[user_id]['success_screenshot'] = []

    base_wait = 0.1 * shot_speed
    try:
        log_msg(f"搜尋股票: {stock_id}")
        pass_active_form()
        if "tc_estock_welshas.html" not in driver.current_url:
            driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
        
        try: driver.execute_script("document.body.style.zoom = '100%'")
        except: pass

        for _ in range(100):
            try:
                driver.find_element(By.NAME,'qryStockId')
                break
            except: time.sleep(base_wait)
            
        driver.find_element(By.NAME,'qryStockId').clear()
        driver.find_element(By.NAME,'qryStockId').send_keys(stock_id)
       # --- 【強化：單筆補圖查詢加入強力點擊】 ---
        search_btn = driver.find_element(By.CSS_SELECTOR,'a[onclick="qryByStockId();"]')
        try:
            search_btn.click() 
        except:
            driver.execute_script("arguments[0].click();", search_btn)
        # ----------------------------------------
        
        # === 🌟 修正一：確保表格完全載入後再計算筆數 ===
        matching_rows_count = 0
        stable_count = 0
        for _ in range(50): 
            time.sleep(base_wait * 2)
            try:
                rows = driver.find_elements(By.TAG_NAME,'tr')
                current_count = 0
                if len(rows) > 1:
                    for r_idx in range(1, len(rows)):
                        if str(stock_id) in rows[r_idx].text:
                            current_count += 1
                            
                if current_count > 0:
                    if current_count == matching_rows_count:
                        stable_count += 1
                        if stable_count >= 2: # 連續確認數量沒有變動，代表已經全部載入
                            break
                    else:
                        matching_rows_count = current_count
                        stable_count = 0
            except: pass
            
        if matching_rows_count == 0:
            log_msg(f"找不到代號: {stock_id}")
            session_results[user_id]['fail_screenshot'].append(stock_id)
            return 2

        final_return_code = 0
        
        for row_index in range(1, matching_rows_count + 1):
            try:
                # 重新抓取列
                rows = driver.find_elements(By.TAG_NAME,'tr')
                if row_index >= len(rows):
                    log_msg(f"第 {row_index} 筆無法定位 (可能表格未載入完整)")
                    break
                    
                current_row = rows[row_index]
                row_status_text = current_row.text
                
                if "未投票" in row_status_text:
                    log_msg(f"[{stock_id}] 第 {row_index} 筆狀態為「未投票」，跳過截圖任務。")
                    session_results[user_id]['fail_screenshot'].append(f"{stock_id} (未投票)")
                    if final_return_code == 0: final_return_code = 2
                    continue

                tds = current_row.find_elements(By.TAG_NAME, 'td')
                if len(tds) >= 5:
                    egift_text = tds[4].text.strip()
                    if "Y" in egift_text:
                        global session_egift_count
                        session_egift_count += 1
                        log_msg(f"[{stock_id}] 第 {row_index} 筆符合 E-Gift 資格，跳過截圖！")
                        report_text = f"{stock_id} (E-Gift免截圖)"
                        session_results[user_id]['success_screenshot'].append(report_text)
                        continue 
                        
                parts = row_status_text.split(" ")
                voteinfo = parts[0:2]
                
                # === 🌟 檔名與重複檢測優化 ===
                if matching_rows_count > 1:
                    voteinfo[1] = f"{voteinfo[1]}-{row_index}"
                
                report_text = f"{voteinfo[0]} {voteinfo[1]}".strip() if len(voteinfo) > 1 else stock_id

                import glob
                stock_id_str = voteinfo[0]
                stock_name_str = clean_filename(voteinfo[1].replace('*',''))
                if len(stock_name_str) > 20: stock_name_str = stock_name_str[:20]
                
                current_user_name = clean_filename(user_name_map.get(user_id, str(user_id)))
                safe_display_name = current_user_name if len(current_user_name) < 10 else current_user_name[:10]

                # ================= 【第一道防線：列表頁提前比對】 =================
                if matching_rows_count == 1:
                    pattern_mode1 = os.path.join(base_path, current_user_name, f"*_{stock_id_str}_{stock_name_str}.png")
                    pattern_mode2 = os.path.join(base_path, f"*_{stock_id_str}_{stock_name_str}_{safe_display_name}.png")

                    if glob.glob(pattern_mode1) or glob.glob(pattern_mode2):
                        log_msg(f"[{stock_id_str}] [{current_user_name}] 圖片已存在，提前跳過截圖。")
                        session_results[user_id]['success_screenshot'].append(f"{report_text} (已存在跳過)")
                        continue
                # ===========================================================================

                page_loaded = False
                for attempt in range(5):
                    try:
                        if driver.find_elements(By.CSS_SELECTOR, 'button[onclick*="back"], input[onclick*="back"]'):
                            page_loaded = True
                            break
                        msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                        if msg_btns and msg_btns[0].is_displayed():
                            msg_btns[0].click()
                            time.sleep(base_wait)
                    except: pass

                    try:
                        current_row = driver.find_elements(By.TAG_NAME,'tr')[row_index]
                        links = current_row.find_elements(By.TAG_NAME,'a')
                        target_link = None
                        for link in links:
                            if "查詢" in link.text:
                                target_link = link
                                break
                        if target_link:
                            if attempt > 0: log_msg(f"第 {attempt+1} 次嘗試進入頁面...")
                            target_link.click()
                            for _ in range(100):
                                if driver.find_elements(By.CSS_SELECTOR, 'button[onclick*="back"], input[onclick*="back"]'):
                                    page_loaded = True
                                    break
                                msg_btns = driver.find_elements(By.ID, "msgDialog_okBtn")
                                if msg_btns and msg_btns[0].is_displayed():
                                    try: msg_btns[0].click()
                                    except: pass
                                time.sleep(base_wait)
                            if page_loaded: break 
                        else:
                            time.sleep(base_wait * 2)
                            continue
                    except: time.sleep(base_wait * 2)

                if not page_loaded:
                    try:
                        nav_btns = driver.find_elements(By.XPATH, "//button | //a | //input[@type='button']")
                        for btn in nav_btns:
                            if not btn.is_displayed(): continue
                            txt = btn.text.strip()
                            val = btn.get_attribute("value")
                            check_str = (txt + str(val)).strip()
                            if "返回" in check_str or "上一頁" in check_str or "列表" in check_str:
                                page_loaded = True
                                break
                    except: pass

                if not page_loaded:
                    log_msg(f"[{stock_id}] 第 {row_index} 筆進入內頁失敗，跳過截圖")
                    session_results[user_id]['fail_screenshot'].append(report_text)
                    if final_return_code == 0: final_return_code = 2
                    continue

                try: driver.execute_script("document.body.style.zoom = '100%'")
                except: pass

                actual_display_name = user_name_map.get(user_id, str(user_id))
                
                if name_source_mode == 2:
                    detected_name = ""
                    start_search = time.time()
                    while time.time() - start_search < 3.0:
                        try:
                            btn = driver.find_element(By.ID, "msgDialog_okBtn")
                            if btn.is_displayed(): btn.click()
                        except: pass
                        try: driver.execute_script("document.body.style.zoom = '100%'")
                        except: pass
                        
                        try:
                            try:
                                name_td = driver.find_element(By.XPATH, "//th[contains(text(), '戶名')]/following-sibling::td")
                                if name_td and name_td.text.strip():
                                    detected_name = name_td.text.strip()
                            except: pass
                            
                            if not detected_name:
                                try:
                                    trs = driver.find_elements(By.TAG_NAME, "tr")
                                    for tr in trs:
                                        if "戶名" in tr.text:
                                            tds = tr.find_elements(By.TAG_NAME, "td")
                                            if tds:
                                                detected_name = tds[-1].text.strip()
                                                break
                                except: pass
                                
                            if not detected_name:
                                body_text = driver.find_element(By.TAG_NAME, "body").text
                                match = re.search(r'戶名\s*[:：]?\s*([^\s　]+)', body_text)
                                if match:
                                    potential_name = match.group(1)
                                    if 2 <= len(potential_name) <= 20:
                                        detected_name = potential_name

                            if detected_name:
                                clean_name = clean_filename(detected_name)
                                actual_display_name = clean_name
                                log_msg(f"成功抓到實際戶名: {clean_name}")
                                break
                        except: pass
                        time.sleep(base_wait)
                else:
                    for _ in range(10):
                        try:
                            btn = driver.find_element(By.ID, "msgDialog_okBtn")
                            if btn.is_displayed():
                                btn.click()
                                break 
                        except: pass
                        time.sleep(base_wait)

                # ================= 【第二道防線：抓到實際戶名後再次比對】 =================
                if matching_rows_count == 1:
                    safe_actual_name = actual_display_name if len(actual_display_name) < 10 else actual_display_name[:10]
                    pattern_mode1_real = os.path.join(base_path, actual_display_name, f"*_{stock_id_str}_{stock_name_str}.png")
                    pattern_mode2_real = os.path.join(base_path, f"*_{stock_id_str}_{stock_name_str}_{safe_actual_name}.png")

                    if glob.glob(pattern_mode1_real) or glob.glob(pattern_mode2_real):
                        log_msg(f"[{stock_id_str}] [{actual_display_name}] 圖片已存在，跳過重複截圖。")
                        session_results[user_id]['success_screenshot'].append(f"{report_text} (已存在跳過)")
                        try: driver.execute_script("arguments[0].click();", driver.find_element(By.CSS_SELECTOR,'button[onclick="back(); return false;"]'))
                        except: pass
                        
                        # === 🌟 修正二：跳過重複截圖時，一樣要等列表重新載入 ===
                        for _ in range(50):
                            time.sleep(base_wait * 2)
                            try:
                                if driver.find_elements(By.NAME, 'qryStockId'):
                                    temp_rows = driver.find_elements(By.TAG_NAME, 'tr')
                                    if len(temp_rows) > row_index: break
                            except: pass
                        continue
                # ===========================================================================

                voteinfo.append("unknown") 
                res = screenshot(user_id, voteinfo, override_name=actual_display_name)
                if res != 0: 
                    session_results[user_id]['fail_screenshot'].append(report_text)
                    final_return_code = 1
                else: 
                    session_results[user_id]['success_screenshot'].append(report_text)
                
                try: driver.execute_script("arguments[0].click();", driver.find_element(By.CSS_SELECTOR,'button[onclick="back(); return false;"]'))
                except: pass
                
                # === 🌟 修正三：確保返回列表後，表格已經重新載入，避免下一個迴圈抓空 ===
                for _ in range(50):
                    time.sleep(base_wait * 2)
                    try:
                        if driver.find_elements(By.NAME, 'qryStockId'):
                            temp_rows = driver.find_elements(By.TAG_NAME, 'tr')
                            if len(temp_rows) > row_index:
                                break
                    except: pass
                # =======================================================================

            except Exception as e:
                log_msg(f"第 {row_index} 筆流程錯誤: {e}")
                fail_record = report_text if 'report_text' in locals() else f"{stock_id} (第 {row_index} 筆)"
                session_results[user_id]['fail_screenshot'].append(fail_record)
                final_return_code = 1
                continue

        return final_return_code
        
    except Exception as e:
        log_msg(f"流程錯誤: {e}")
        fail_record = locals().get('report_text', stock_id)
        session_results[user_id]['fail_screenshot'].append(fail_record)
        return 1
    
def scan_egifts_and_save(user_id):
    global driver, user_name_map, all_egift_records
    log_msg("=== 開始掃描 E-Gift 領取清單 ===")
    
    # 1. 確保回到總表並強制清除搜尋
    try:
        if "tc_estock_welshas" not in driver.current_url:
            driver.get("https://stockservices.tdcc.com.tw/evote/shareholder/000/tc_estock_welshas.html")
            time.sleep(1)
            
        pass_active_form()
        search_input = driver.find_elements(By.NAME, 'qryStockId')
        if search_input:
            search_input[0].clear()
            search_btn = driver.find_element(By.CSS_SELECTOR, 'a[onclick="qryByStockId();"]')
            driver.execute_script("arguments[0].click();", search_btn)
            
            # 等待表格出現
            for _ in range(100):
                time.sleep(0.05)
                if driver.find_elements(By.ID, 'stockInfo'):
                    break
    except Exception as e:
        pass
        
    user_name = user_name_map.get(user_id, str(user_id))
    user_egift_list = []
    page_count = 1
    
    # === 🌟 速度飆升的關鍵：用 JavaScript 讓瀏覽器自己秒抓資料 ===
    js_parser = """
    var results = [];
    var rows = document.querySelectorAll("table#stockInfo tr");
    for(var i=1; i<rows.length; i++){
        var tds = rows[i].querySelectorAll("td");
        if(tds.length >= 5){
            var egift = tds[4].innerText;
            if(egift.indexOf("Y") !== -1){
                var stock = tds[0].innerText.replace(/\\n/g, ' ').trim();
                var dateStr = "未知日期";
                var lines = egift.split('\\n');
                for(var j=0; j<lines.length; j++){
                    if(lines[j].indexOf('/') !== -1){
                        dateStr = lines[j].trim();
                        break;
                    }
                }
                results.push({"stock": stock, "date": dateStr});
            }
        }
    }
    return results;
    """
    
    while True:
        pass_active_form()
        
        # 1. 執行 JS，瞬間把當頁有 Y 的資料全部抓回來
        try:
            page_data = driver.execute_script(js_parser)
            for item in page_data:
                if item not in user_egift_list:
                    user_egift_list.append(item)
        except Exception as e:
            log_msg(f"掃描發生錯誤: {e}")
            
        # 2. 尋找下一頁按鈕並點擊
        try:
            # 記住現在的「頁碼文字」(例如：共計295筆 頁次：1/15)
            page_info = driver.find_elements(By.XPATH, "//table[@id='tbDisplayTag']//td[contains(text(), '頁次')]")
            current_page_text = page_info[0].text if page_info else ""
            
            next_btns = driver.find_elements(By.XPATH, "//a[contains(text(),'下一頁') or contains(text(),'下頁')] | //img[@alt='下一頁' or @alt='下頁'] | //input[@value='下一頁' or @value='下頁']")
            
            found_next = False
            for btn in next_btns:
                if btn.is_displayed():
                    btn_class = btn.get_attribute("class") or ""
                    parent_class = ""
                    try: parent_class = btn.find_element(By.XPATH, "..").get_attribute("class") or ""
                    except: pass
                    
                    if "disable" not in btn_class.lower() and "disable" not in parent_class.lower():
                        driver.execute_script("arguments[0].click();", btn)
                        found_next = True
                        page_count += 1
                        log_msg(f"翻至第 {page_count} 頁...")
                        
                        # === 🌟 智慧等待：不要死等，只要頁碼文字一變，就馬上跳出繼續抓 ===
                        for _ in range(50): # 最多等 5 秒
                            time.sleep(0.1)
                            new_page_info = driver.find_elements(By.XPATH, "//table[@id='tbDisplayTag']//td[contains(text(), '頁次')]")
                            new_text = new_page_info[0].text if new_page_info else ""
                            if new_text != current_page_text:
                                break # 頁碼變了，代表下一頁載入完成了，馬上開抓！
                        break
                        
            if not found_next:
                break 
        except Exception as e:
            break
            
    # 依照日期升冪排序
    user_egift_list = sorted(user_egift_list, key=lambda x: x['date'])
    
    # 存入全域紀錄中
    all_egift_records[user_name] = user_egift_list
    
    # 產出實體檔案
    generate_combined_egift_file()
    
    log_msg(f"✅ {user_name} 的 E-Gift 掃描完畢，共 {len(user_egift_list)} 筆，已合併更新至清單！")
    
def write_voteinfolist(voteinfolist):
    base = os.path.join(CONFIG_DIR, "queue_data")
    if not os.path.exists(base): os.makedirs(base)
    for id, stock_data in voteinfolist.items():
        safe_dirname = get_anonymous_dirname(id)
        user_path = os.path.join(base, safe_dirname)
        if not os.path.exists(user_path): os.makedirs(user_path)
        with open(os.path.join(user_path, "pending_queue.txt"), 'w', encoding='utf-8') as f:
            if isinstance(stock_data, list):
                f.writelines([f"{sid},0\n" for sid in stock_data])
            else:
                f.writelines([f"{sid},{count}\n" for sid, count in stock_data.items()])
def generate_combined_egift_file():
    global all_egift_records
    
    # 設定存檔路徑為程式執行的相同資料夾，檔名固定
    exe_dir = get_executable_dir()
    file_path = os.path.join(exe_dir, "E-Gift領取清單.txt")
    
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("=== E-Gift 領取清單 ===\n")
            f.write(f"最後更新時間: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("=" * 40 + "\n\n")
            
            if not all_egift_records:
                f.write("目前尚無任何 E-Gift 紀錄。\n")
                return
                
            # 依序寫入每個戶名的資料
            for user_name, egifts in all_egift_records.items():
                f.write(f"【 戶名：{user_name} 】\n")
                f.write("-" * 40 + "\n")
                if egifts:
                    for item in egifts:
                        f.write(f"{item['stock']} - 開始領取日: {item['date']}\n")
                else:
                    f.write("無符合資格的項目。\n")
                f.write("\n") # 戶名之間的空行
    except Exception as e:
        log_msg(f"儲存合併 E-Gift 清單失敗: {e}")
        
def read_voteinfolist(voteinfolist):
    base = os.path.join(CONFIG_DIR, "queue_data")
    if not os.path.exists(base): return
    global user_accounts
    for acc in user_accounts:
        uid = acc['id']
        if not uid: continue
        safe_dirname = get_anonymous_dirname(uid)
        user_path = os.path.join(base, safe_dirname)
        file_path = os.path.join(user_path, "pending_queue.txt")
        if os.path.exists(file_path):
            with open(file_path, 'r', encoding='utf-8') as f:
                stocks_dict = {}
                for line in f.readlines():
                    line = line.strip()
                    if not line: continue
                    if ',' in line:
                        parts = line.split(',')
                        stocks_dict[parts[0]] = int(parts[1])
                    else:
                        stocks_dict[line] = 0
                if stocks_dict: voteinfolist[uid] = stocks_dict

def generate_session_report(start_t=None, end_t=None, count=0):
    global execution_logs, vote_speed, shot_speed, login_type # 引入全域變數
    try:
        log_dir = "Log"
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)
            
        file_name = f"{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_自動化任務報告.txt"
        report_name = os.path.join(log_dir, file_name)
        
        def chunks(lst, n):
            for i in range(0, len(lst), n):
                yield lst[i:i + n]

        with open(report_name, "w", encoding="utf-8") as f:
            f.write("=== 股東e票通 - 自動化任務報告 ===\n")
            f.write(f"時間: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            
            # --- 新增：速率與環境紀錄 ---
            f.write(f"【執行環境設定】\n")
            f.write(f"  - 登入方式: 依各帳號設定獨立切換\n")
            f.write(f"  - 投票操作速率: {vote_speed}\n")
            f.write(f"  - 截圖等待速率: {shot_speed}\n")
            # --------------------------

            if start_t and end_t:
                total_seconds = end_t - start_t
                avg_seconds = total_seconds / count if count > 0 else 0
                f.write(f"總耗時: {total_seconds:.2f} 秒\n")
                f.write(f"處理家數: {count}\n")
                f.write(f"平均每間耗時: {avg_seconds:.2f} 秒\n")
            f.write("\n")
            
            for uid, res in session_results.items():
                d_name = user_name_map.get(uid, uid)
                f.write(f"【帳號: {d_name} ({uid})】\n")
                f.write(f"  - 成功投票/撤銷: {len(res.get('success', []))}\n")
                if res.get('success', []): 
                    for chunk in chunks(res['success'], 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                succ_shots = res.get('success_screenshot', [])
                f.write(f"  - 截圖成功: {len(succ_shots)}\n")
                if succ_shots:
                    for chunk in chunks(succ_shots, 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                f.write(f"  - 截圖失敗: {len(res.get('fail_screenshot', []))}\n")
                if res.get('fail_screenshot', []): 
                    for chunk in chunks(res['fail_screenshot'], 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                f.write(f"  - 失敗項目: {len(res.get('fail_vote', []))}\n")
                if res.get('fail_vote', []): 
                    for chunk in chunks(res['fail_vote'], 5):
                        f.write(f"    內容: {', '.join(chunk)}\n")
                f.write("-" * 30 + "\n")
            
            f.write("\n\n==========================================\n")
            f.write("           詳細執行歷程          \n")
            f.write("==========================================\n")
            for line in execution_logs:
                f.write(line + "\n")
                
        execution_logs.clear()
        
        log_msg(f"報告與詳細歷程已產生: {report_name}")
    except Exception as e:
        log_msg(f"報告產生失敗: {e}")

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.withdraw()
        self.title("股東e票通 - 輕鬆投自動化助手")
        
        # 預先載入設定，以取得儲存的視窗大小
        self.load_config()
        self._upgrading_geom = (ui_geom_ver < UI_GEOM_VERSION)

        # 套用記憶的主視窗大小，並防止視窗超出螢幕邊界
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        default_w = min(1180, int(sw * 0.92))
        default_h = min(920, max(580, int((sh - 88) * 0.94)))
        min_w = min(840, int(sw * 0.85))
        min_h = min(680, int(sh * 0.75))
        max_h = max(min_h, sh - 88)
        applied_geom = False
        if main_window_geom:
            m = re.match(r'^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$', main_window_geom.strip())
            if m:
                gw, gh, gx, gy = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
                gw = max(min_w, min(gw, sw))
                gh = max(min_h, min(gh, max_h))
                if self._upgrading_geom:
                    if gw < default_w:
                        gw = default_w
                    if gh < default_h:
                        gh = default_h
                max_x = max(0, sw - gw)
                max_y = max(0, sh - gh - 88)
                if 0 <= gx < sw - 80 and 0 <= gy < sh - 80:
                    gx = max(0, min(gx, max_x))
                    gy = max(0, min(gy, max_y))
                    self.geometry(f"{gw}x{gh}+{gx}+{gy}")
                    applied_geom = True
        if not applied_geom:
            x_cordinate = max(0, (sw - default_w) // 2)
            y_cordinate = max(0, (sh - default_h - 88) // 2)
            self.geometry(f"{default_w}x{default_h}+{x_cordinate}+{y_cordinate}")

        self.minsize(min_w, min_h)
        self.resizable(True, True)
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        _apply_window_icon(self)
        self.configure(bg=THEME["bg"])

        self.configure_styles()
        self.create_widgets()

        self._stdout_redirector = TextRedirector(self.log_text, "stdout")
        self._stderr_redirector = TextRedirector(self.log_text, "stderr")
        sys.stdout = self._stdout_redirector
        sys.stderr = self._stderr_redirector
        self._stdout_redirector.start_polling()
        self._stderr_redirector.start_polling()

        log_msg("=== 歡迎使用 股東e票通 - 輕鬆投自動化助手 ===")
        log_msg("本程式為輔助投票+截圖小幫手，資料皆留存於電腦內，請放心使用")
        log_msg("小提示: 第一次使用請先到 [設定] 頁面輸入帳號喔！")

        self.deiconify()
        self.after(10, lambda: _style_window_titlebar(self, THEME["header_bg"], THEME["text"]))
        self.after(180, self.show_disclaimer)
        self.after(120, lambda: check_for_updates(auto=True))

    def configure_styles(self):
        configure_ttk_styles(self)

    def set_task_status(self, text, busy=False):
        def _apply():
            if not hasattr(self, 'status_badge_lbl'):
                return
            if busy:
                self.status_badge_box.set_colors(fill=THEME["primary_soft"], border=THEME["primary_soft_border"])
                self.status_badge_dot.configure(bg=THEME["primary"])
                self.status_badge_lbl.configure(text=text, bg=THEME["primary_soft"], fg=THEME["primary"])
            else:
                self.status_badge_box.set_colors(fill=THEME["success_soft"], border=THEME["success_border"])
                self.status_badge_dot.configure(bg=THEME["success"])
                self.status_badge_lbl.configure(text=text, bg=THEME["success_soft"], fg=THEME["success"])
        if threading.current_thread() is threading.main_thread():
            _apply()
        else:
            self.after(0, _apply)

    def open_screenshots_folder(self):
        abs_path = os.path.abspath(base_path)
        if not os.path.exists(abs_path):
            os.makedirs(abs_path)
        try:
            subprocess.Popen(f'explorer "{abs_path}"')
        except Exception as e:
            log_msg(f"開啟截圖資料夾失敗: {e}")
        
    def on_closing(self):
        global main_window_geom, pane_sash_pos
        main_window_geom = self.geometry()
        if hasattr(self, 'pane'):
            try: pane_sash_pos = self.pane.sashpos(0)
            except: pass
        self.save_config()
        self.destroy()

    def show_disclaimer(self, force_show=False):
        global disclaimer_agreed, disc_window_geom
        if disclaimer_agreed and not force_show: return
            
        disclaimer_win = tk.Toplevel(self)
        disclaimer_win.title("免責聲明與使用提示")
        disclaimer_win.configure(bg=THEME["bg"])
        _apply_window_icon(disclaimer_win)
        _style_window_titlebar(disclaimer_win, THEME["header_bg"], THEME["text"])
        
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        applied_disc = False
        if disc_window_geom:
            m = re.match(r'^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$', disc_window_geom.strip())
            if m:
                gw, gh, gx, gy = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
                if 0 <= gx < sw - 80 and 0 <= gy < sh - 80:
                    disclaimer_win.geometry(f"{gw}x{gh}+{gx}+{gy}")
                    applied_disc = True
        if not applied_disc:
            _center_window(disclaimer_win, 590, 585, parent=self)
            
        disclaimer_win.resizable(True, True)
        disclaimer_win.minsize(440, 440)
        disclaimer_win.transient(self)
        
        def on_disclaimer_close():
            global disc_window_geom
            disc_window_geom = disclaimer_win.geometry()
            self.save_config()
            disclaimer_win.destroy()
        
        if not disclaimer_agreed:
            disclaimer_win.grab_set()
            def on_force_close():
                global disc_window_geom
                disc_window_geom = disclaimer_win.geometry()
                self.save_config()
                self.destroy()
            disclaimer_win.protocol("WM_DELETE_WINDOW", on_force_close)
        else:
            disclaimer_win.protocol("WM_DELETE_WINDOW", on_disclaimer_close)

        outer = tk.Frame(disclaimer_win, bg=THEME["bg"], padx=16, pady=14)
        outer.pack(fill="both", expand=True)

        card_box = RoundedBox(
            outer,
            radius=14,
            outer_bg=THEME["bg"],
            fill=THEME["card_bg"],
            border=THEME["card_border"],
            pad_x=20,
            pad_y=16,
            top_highlight="#FFFFFF",
        )
        card_box.pack(fill="both", expand=True)
        container = card_box.inner

        hdr = tk.Frame(container, bg=THEME["card_bg"])
        hdr.pack(fill="x", pady=(0, 2))
        tk.Frame(hdr, bg=THEME["primary"], width=4, height=18).pack(side="left", padx=(0, 8))
        tk.Label(
            hdr,
            text="免責聲明與使用提示",
            font=F_TITLE,
            bg=THEME["card_bg"],
            fg=THEME["text"],
            anchor="w",
        ).pack(side="left")
        tk.Label(
            container,
            text="請在開始使用前確認以下安全與授權條款",
            font=F_BODY,
            bg=THEME["card_bg"],
            fg=THEME["text_muted"],
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        sections_wrap = tk.Frame(container, bg=THEME["card_bg"])
        sections_wrap.pack(fill="both", expand=True)
        content_labels = []

        def add_section(title, content):
            sbox = RoundedBox(
                sections_wrap,
                radius=10,
                outer_bg=THEME["card_bg"],
                fill=THEME["subtle_bg"],
                border=THEME["card_border"],
                pad_x=12,
                pad_y=8,
            )
            sbox.pack(fill="x", pady=4)
            box = sbox.inner
            tk.Label(
                box,
                text=title,
                font=F_BOLD,
                bg=THEME["subtle_bg"],
                fg=THEME["primary"],
                anchor="w",
                justify="left",
            ).pack(fill="x")
            c = tk.Label(
                box,
                text=content,
                font=F_BODY,
                bg=THEME["subtle_bg"],
                fg=THEME["text_sec"],
                anchor="w",
                justify="left",
                wraplength=470,
            )
            c.pack(fill="x", pady=(2, 0))
            content_labels.append(c)

        add_section("一、安全保證", "此軟體程式碼為 Python 腳本指令。所有操作皆在您的「本地電腦端」執行，絕無上傳個人資料或傳輸密碼至網路之行為，請安心使用。")
        add_section("二、本地儲存", "程式記憶之檔案皆經加密處理並儲存於您的電腦路徑中，詳細路徑可於「系統資訊」頁面查看。")
        legal_text = (
            "1. 使用者啟動程式即代表已獲得名單內股東之合法授權。\n"
            "2. 程式將自動點選系統告知條款，使用者視同已閱讀並同意。\n"
            "3. 任何因違反證交法之行為，概由使用者本人承擔全部法律責任。"
        )
        add_section("三、法律聲明與授權確認", legal_text)
        add_section("四、首次使用須知", "第一次使用請務必先前往「設定」分頁，輸入身分證字號等資訊並按下儲存，否則自動化任務將無法正常執行。")

        def _sync_wrap(e):
            w = max(280, e.width - 78)
            for lbl in content_labels:
                lbl.configure(wraplength=w)
        container.bind("<Configure>", _sync_wrap)

        footer_lbl = tk.Label(
            container,
            text="點擊下方按鈕即代表您已了解並同意上述說明。",
            font=F_BODY,
            bg=THEME["card_bg"],
            fg=THEME["text_muted"],
            anchor="w",
        )
        footer_lbl.pack(fill="x", pady=(8, 8))

        btn_frame = tk.Frame(container, bg=THEME["card_bg"])
        btn_frame.pack(fill="x")
        
        if not disclaimer_agreed:
            def on_agree():
                global disclaimer_agreed
                disclaimer_agreed = True
                on_disclaimer_close()
            create_modern_button(btn_frame, "我已同意並開始使用", on_agree, variant="primary", padx=22, pady=8, font=F_BOLD).pack(fill="x")
        else:
            create_modern_button(btn_frame, "關閉視窗", on_disclaimer_close, variant="secondary", padx=22, pady=7).pack(fill="x")

    def load_config(self):
        global user_accounts, vote_speed, shot_speed, screenshot_mode, manual_vote, default_vote, accept_list, opposite_list, abstain_list, disclaimer_agreed, main_window_geom, disc_window_geom, join_draw, ignore_update_until, saved_sites, browser_choice, last_selected_site, name_source_mode, pane_sash_pos, login_type, ui_geom_ver
        conf_path = os.path.join(CONFIG_DIR, 'program_setting.conf')
        vote_conf_path = os.path.join(CONFIG_DIR, 'vote_setting.conf')
        
        if not isinstance(saved_sites, dict): saved_sites = {}

        if os.path.exists(conf_path):
            try:
                with open(conf_path, 'r', encoding='utf8') as f:
                    content = f.read()
                    for line in content.split('\n'):
                        if "screenshot_mode:::" in line: screenshot_mode = int(line.split(":::")[1])
                        if "name_source_mode:::" in line: name_source_mode = int(line.split(":::")[1])
                        if "vote_speed:::" in line: vote_speed = float(line.split(":::")[1])
                        if "shot_speed:::" in line: shot_speed = float(line.split(":::")[1])
                        if "login_type:::" in line: login_type = line.split(":::")[1]
                        if "disclaimer_agreed:::" in line: disclaimer_agreed = (line.split(":::")[1].strip() == 'True') 
                        if "main_window_geom:::" in line: main_window_geom = line.split(":::")[1].strip()
                        if "ui_geom_ver:::" in line:
                            try: ui_geom_ver = int(line.split(":::")[1].strip())
                            except: pass
                        if "disc_window_geom:::" in line: disc_window_geom = line.split(":::")[1].strip()
                        if "join_draw:::" in line: join_draw = (line.split(":::")[1].strip() == 'True')
                        if "ignore_update_until:::" in line: ignore_update_until = float(line.split(":::")[1])
                        if "pane_sash_pos:::" in line: pane_sash_pos = int(line.split(":::")[1])
                        if "browser_choice:::" in line: browser_choice = line.split(":::")[1].strip()
                        if "last_selected_site:::" in line: last_selected_site = line.split(":::")[1].strip()
                        if "saved_sites_enc:::" in line: 
                            try:
                                dec = decrypt_data(line.split(":::")[1])
                                if dec: saved_sites = json.loads(dec)
                            except: pass
                        elif "saved_sites:::" in line: 
                            try: saved_sites = json.loads(line.split(":::")[1])
                            except: saved_sites = {}
                        if "user_accounts:::" in line:
                            try:
                                dec = decrypt_data(line.split(":::")[1])
                                if dec: user_accounts = json.loads(dec)
                            except: pass
                        if "shareholderIDs:::" in line and not user_accounts: 
                            try:
                                dec = decrypt_data(line.split(":::")[1])
                                if dec: 
                                    old_ids = dec.split("|/|")
                                    user_accounts = [{'name': f'帳號{i+1}', 'id': x.strip(), 'login_type': login_type} for i, x in enumerate(old_ids) if x.strip()]
                            except: pass
            except: pass
            
        if os.path.exists(vote_conf_path):
            try:
                with open(vote_conf_path, 'r', encoding='utf8') as f:
                    content = f.read()
                    for line in content.split('\n'):
                        if "default:::" in line: default_vote = line.split(":::")[1]
                        if "manual_vote:::" in line: manual_vote = (line.split(":::")[1] == 'True')
                        if "accept:::" in line: accept_list = [k for k in line.split(":::")[1].split("|/|") if k]
                        if "opposite:::" in line: opposite_list = [k for k in line.split(":::")[1].split("|/|") if k]
                        if "abstain:::" in line: abstain_list = [k for k in line.split(":::")[1].split("|/|") if k]
            except: pass

        self.vote_speed_var = tk.StringVar(value=str(vote_speed))
        self.shot_speed_var = tk.StringVar(value=str(shot_speed))
        self.screenshot_mode_var = tk.IntVar(value=screenshot_mode)
        self.name_source_mode_var = tk.IntVar(value=name_source_mode)
        self.join_draw_var = tk.BooleanVar(value=join_draw) 
        self.revoke_mode_var = tk.StringVar(value="specific")
        self.browser_choice_var = tk.StringVar(value=browser_choice)

    def save_config(self):
        global vote_speed, shot_speed, screenshot_mode, name_source_mode, login_type, disclaimer_agreed, main_window_geom, disc_window_geom, join_draw, ignore_update_until, saved_sites, browser_choice, last_selected_site, pane_sash_pos, ui_geom_ver
        
        ui_geom_ver = UI_GEOM_VERSION
        try:
            main_window_geom = self.geometry()
            if hasattr(self, 'pane'):
                pane_sash_pos = self.pane.sashpos(0)
        except: pass

        try:
            try: 
                v_val = float(self.vote_speed_var.get()); vote_speed = v_val 
                s_val = float(self.shot_speed_var.get()); shot_speed = s_val 
            except ValueError:
                messagebox.showerror("設定錯誤", "速度倍率請輸入有效的數字")
                return
            screenshot_mode = self.screenshot_mode_var.get()
            name_source_mode = self.name_source_mode_var.get()
            join_draw = self.join_draw_var.get() 
            browser_choice = self.browser_choice_var.get() 
            
            if hasattr(self, 'selected_site'):
                last_selected_site = self.selected_site.get()
                
            conf_path = os.path.join(CONFIG_DIR, 'program_setting.conf')
            
            with open(conf_path, 'w', encoding='utf8') as f:
                f.write(f"screenshot_mode:::{screenshot_mode}\n")
                f.write(f"name_source_mode:::{name_source_mode}\n")
                f.write(f"vote_speed:::{vote_speed}\n")
                f.write(f"shot_speed:::{shot_speed}\n")
                f.write(f"login_type:::{login_type}\n")
                f.write(f"disclaimer_agreed:::{disclaimer_agreed}\n") 
                f.write(f"main_window_geom:::{main_window_geom}\n")
                f.write(f"ui_geom_ver:::{UI_GEOM_VERSION}\n")
                f.write(f"disc_window_geom:::{disc_window_geom}\n")
                f.write(f"join_draw:::{join_draw}\n")
                f.write(f"ignore_update_until:::{ignore_update_until}\n")
                f.write(f"pane_sash_pos:::{pane_sash_pos}\n")
                f.write(f"browser_choice:::{browser_choice}\n") 
                f.write(f"last_selected_site:::{last_selected_site}\n")
                encrypted_sites = encrypt_data(json.dumps(saved_sites, ensure_ascii=False))
                f.write(f"saved_sites_enc:::{encrypted_sites}\n")
                encrypted_acc = encrypt_data(json.dumps(user_accounts, ensure_ascii=False))
                f.write(f"user_accounts:::{encrypted_acc}\n")
                f.write("hash:::SECURE_ENCRYPTED_V4\n")
            log_msg("設定已儲存。")
        except Exception as e: log_msg(f"儲存設定失敗: {e}")
    
    # 速率微調輔助函數
    def _adj_val(self, var, delta):
        try:
            curr_val = float(var.get()) if var.get() else 1.0
            new_val = round(curr_val + delta, 1)
            if new_val < 0.1: new_val = 0.1
            var.set(str(new_val))
        except ValueError:
            pass

    def build_user_checklist(self, parent, vars_dict, select_all=True, count_label=None):
        container = RoundedBox(
            parent,
            radius=10,
            outer_bg=THEME["card_bg"],
            fill=THEME["subtle_bg"],
            border=THEME["card_border"],
            pad_x=9,
            pad_y=6,
        )
        container.pack(fill="both", expand=True)
        box = container.inner

        top_bar = tk.Frame(box, bg=THEME["subtle_bg"])
        top_bar.pack(fill="x", pady=(0, 4))

        select_all_var = tk.BooleanVar(value=select_all)

        def _update_badge():
            total = len(vars_dict)
            checked = sum(1 for v in vars_dict.values() if v.get())
            if count_label is not None:
                count_label.configure(text=f"已選 {checked} / {total} 位")
            if total > 0:
                select_all_var.set(checked == total)

        def toggle_all():
            state = select_all_var.get()
            for v in vars_dict.values():
                v.set(state)
            _update_badge()

        tk.Checkbutton(
            top_bar,
            text="全選",
            variable=select_all_var,
            command=toggle_all,
            bg=THEME["subtle_bg"],
            activebackground=THEME["subtle_bg"],
            fg=THEME["text"],
            activeforeground=THEME["text"],
            selectcolor=THEME["card_bg"],
            font=F_BOLD,
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        ).pack(side="left")

        tk.Frame(box, bg=THEME["card_border"], height=1).pack(fill="x", pady=(0, 4))

        base_frame = tk.Frame(box, bg=THEME["subtle_bg"])
        base_frame.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(base_frame, orient="vertical", style="Modern.Vertical.TScrollbar")
        canvas = tk.Canvas(base_frame, height=30, bg=THEME["subtle_bg"], highlightthickness=0, bd=0, yscrollcommand=scrollbar.set)
        scrollbar.config(command=canvas.yview)
        
        scrollable_frame = tk.Frame(canvas, bg=THEME["subtle_bg"])
        scrollable_frame._canvas = canvas
        scrollable_frame._scrollbar = scrollbar
        scrollable_frame._update_badge = _update_badge
        scrollable_frame._select_all_var = select_all_var

        scrollable_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")

        def _on_mousewheel(event):
            if scrollbar.winfo_ismapped():
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
                return "break"
        
        canvas.bind('<Enter>', lambda e: canvas.bind_all("<MouseWheel>", _on_mousewheel))
        canvas.bind('<Leave>', lambda e: canvas.unbind_all("<MouseWheel>"))

        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack_forget()
        
        return scrollable_frame

    def refresh_user_lists(self):
        for w in self.auto_scroll_frame.winfo_children(): w.destroy()
        for w in self.single_scroll_frame.winfo_children(): w.destroy()
        for w in self.revoke_scroll_frame.winfo_children(): w.destroy()
        
        self.check_vars_auto.clear()
        self.check_vars_single.clear()
        self.check_vars_revoke.clear()

        frames = (
            (self.auto_scroll_frame, self.check_vars_auto),
            (self.single_scroll_frame, self.check_vars_single),
            (self.revoke_scroll_frame, self.check_vars_revoke),
        )

        if not user_accounts:
            for frame, _ in frames:
                tk.Label(
                    frame,
                    text="尚未新增帳號，請至「設定」分頁新增或從 Excel 匯入",
                    font=F_BODY,
                    bg=THEME["subtle_bg"],
                    fg=THEME["text_muted"],
                ).grid(row=0, column=0, padx=4, pady=4, sticky="w")
        else:
            max_cols = 4
            col_idx = 0
            row_idx = 0
            for acc in user_accounts:
                uid = acc['id']
                disp_text = f"{acc['name']}"
                for frame, var_dict in frames:
                    var_dict[uid] = tk.BooleanVar(value=True)
                    tk.Checkbutton(
                        frame,
                        text=disp_text,
                        variable=var_dict[uid],
                        command=frame._update_badge,
                        bg=THEME["subtle_bg"],
                        activebackground=THEME["subtle_bg"],
                        fg=THEME["text"],
                        activeforeground=THEME["primary"],
                        selectcolor=THEME["card_bg"],
                        font=F_BODY,
                        relief="flat",
                        bd=0,
                        highlightthickness=0,
                        cursor="hand2",
                    ).grid(row=row_idx, column=col_idx, padx=(0, 14), pady=2, sticky="w")
                col_idx += 1
                if col_idx >= max_cols:
                    col_idx = 0
                    row_idx += 1

        rows = max(1, (len(user_accounts) + 3) // 4)
        def update_scroll_visibility(frame):
            canvas = frame._canvas
            scrollbar = frame._scrollbar
            if rows <= 1:
                new_h = 30
                scrollbar.pack_forget()
            elif rows == 2:
                new_h = 58
                scrollbar.pack_forget()
            else:
                new_h = 64
                scrollbar.pack(side="right", fill="y")
            canvas.config(height=new_h)
            frame._update_badge()

        for frame, _ in frames:
            update_scroll_visibility(frame)

        for item in self.user_tree.get_children():
            self.user_tree.delete(item)
        for idx, acc in enumerate(user_accounts):
            tag = "even" if idx % 2 == 0 else "odd"
            self.user_tree.insert("", "end", values=(acc['name'], acc['id'], acc['login_type']), tags=(tag,))
            
    def add_or_update_user(self):
        name = self.entry_uname.get().strip()
        uid = self.entry_uid.get().strip().upper()
        login = self.combo_ulogin.get().strip()
        
        if not name or not uid:
            messagebox.showwarning("提示", "姓名與身分證不能空白！")
            return
        
        for acc in user_accounts:
            if acc['id'] != uid and acc['name'] == name:
                messagebox.showerror("錯誤", f"姓名「{name}」已存在於其他帳號中，請使用不同的名稱！")
                return

        target_idx = -1
        for i, acc in enumerate(user_accounts):
            if acc['id'] == uid:
                target_idx = i
                break
                
        if target_idx != -1:
            old_name = user_accounts[target_idx]['name']
            if not messagebox.askyesno("重複確認", f"身分證「{uid}」已經存在 (原姓名：{old_name})。\n\n請問是否要覆蓋更新此帳號的資料？"):
                return
            user_accounts[target_idx]['name'] = name
            user_accounts[target_idx]['login_type'] = login
            log_msg(f"✅ 已更新帳號資料: {name} ({uid})")
        else:
            user_accounts.append({'name': name, 'id': uid, 'login_type': login})
            log_msg(f"✅ 已新增帳號: {name} ({uid})")
            
        self.save_config()
        self.refresh_user_lists()
        self.entry_uname.delete(0, tk.END)
        self.entry_uid.delete(0, tk.END)
        
    def delete_selected_user(self):
        selected = self.user_tree.selection()
        if not selected: return
        
        uid = str(self.user_tree.item(selected[0])['values'][1])
        
        global user_accounts
        user_accounts = [acc for acc in user_accounts if str(acc['id']) != uid]
        
        self.save_config()
        self.refresh_user_lists()
        log_msg(f"🗑️ 已刪除帳號: {uid}")

    def generate_excel_template(self):
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment

            headers = ['姓名', '身分證', '登入方式']
            rows_data = [
                ['王小明', 'A123456789', '券商網路下單憑證'],
                ['陳大同', 'B987654321', '自然人憑證'],
                ['張小花', 'F129999950', '行動自然人憑證'],
            ]
            save_path = os.path.join(get_executable_dir(), "帳號匯入範本.xlsx")

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = '匯入範本'
            ws.append(headers)
            for r in rows_data:
                ws.append(r)

            header_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
            header_font = Font(bold=True, color="1E293B")
            for cell in ws[1]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="left", vertical="center")

            for i, col in enumerate(headers):
                max_len = max([len(str(col))] + [len(str(r[i])) for r in rows_data])
                ws.column_dimensions[chr(65 + i)].width = max_len * 2.2 + 2

            wb.save(save_path)
            wb.close()

            messagebox.showinfo("成功", f"空白範本已產生！\n\n檔案位置：\n{save_path}")
            log_msg("📄 已自動產生 Excel 匯入範本")
            
        except Exception as e:
            messagebox.showerror("錯誤", f"產生範本時發生錯誤:\n{e}\n\n(請確認環境是否有安裝 openpyxl 套件)")

    def import_from_excel(self):
        file_path = filedialog.askopenfilename(
            title="選擇 Excel 檔案",
            filetypes=[("Excel 檔案", "*.xlsx *.xls"), ("所有檔案", "*.*")]
        )
        if not file_path:
            return

        try:
            def _cell_str(val):
                if val is None:
                    return ""
                if isinstance(val, float):
                    if val != val:  # NaN
                        return ""
                    if val.is_integer():
                        return str(int(val))
                s = str(val).strip()
                return "" if s.lower() == "nan" else s

            rows = []
            ext = os.path.splitext(file_path)[1].lower()
            if ext == ".xls":
                import xlrd
                wb = xlrd.open_workbook(file_path)
                sheet = wb.sheet_by_index(0)
                for r_idx in range(sheet.nrows):
                    rows.append([sheet.cell_value(r_idx, c_idx) for c_idx in range(sheet.ncols)])
            else:
                import openpyxl
                wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
                try:
                    ws = wb.active
                    for row in ws.iter_rows(values_only=True):
                        rows.append(list(row))
                finally:
                    wb.close()

            if not rows:
                messagebox.showinfo("匯入成功", "Excel 檔案內無資料。")
                return

            first_row = [_cell_str(c) for c in rows[0]]
            has_header = ("姓名" in first_row) or ("身分證" in first_row)
            if has_header:
                name_idx = first_row.index("姓名") if "姓名" in first_row else 0
                uid_idx = first_row.index("身分證") if "身分證" in first_row else 1
                login_idx = first_row.index("登入方式") if "登入方式" in first_row else (2 if len(first_row) > 2 else None)
                data_rows = rows[1:]
            else:
                name_idx, uid_idx = 0, 1
                login_idx = 2
                data_rows = rows

            imported_count = 0
            updated_count = 0
            valid_logins = ["券商網路下單憑證", "自然人憑證", "行動自然人憑證"]
            global user_accounts

            for row in data_rows:
                if not row or len(row) <= max(name_idx, uid_idx):
                    continue
                name = _cell_str(row[name_idx])
                uid = _cell_str(row[uid_idx]).upper()
                if not name or not uid:
                    continue

                if login_idx is not None and len(row) > login_idx:
                    login = _cell_str(row[login_idx])
                else:
                    login = "券商網路下單憑證"
                if login not in valid_logins:
                    login = "券商網路下單憑證"

                target_idx = -1
                for i, acc in enumerate(user_accounts):
                    if acc['id'] == uid:
                        target_idx = i
                        break

                if target_idx != -1:
                    user_accounts[target_idx]['name'] = name
                    user_accounts[target_idx]['login_type'] = login
                    updated_count += 1
                else:
                    user_accounts.append({'name': name, 'id': uid, 'login_type': login})
                    imported_count += 1

            self.save_config()
            self.refresh_user_lists()
            
            msg = f"成功從 Excel 讀取資料！\n\n✅ 新增了 {imported_count} 筆帳號\n🔄 更新了 {updated_count} 筆帳號"
            messagebox.showinfo("匯入成功", msg)
            log_msg(f"📥 Excel 匯入完成: 新增 {imported_count} 筆, 更新 {updated_count} 筆")

        except Exception as e:
            messagebox.showerror("匯入失敗", f"讀取 Excel 時發生錯誤:\n{e}\n\n請確認檔案格式是否正確。")
            log_msg(f"❌ Excel 匯入失敗: {e}")
        
    def _copy_to_clipboard(self, text, notice="已複製到剪貼簿"):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
            log_msg(f"📋 {notice}")
        except Exception:
            pass

    def _open_path_in_explorer(self, path):
        try:
            if not os.path.exists(path):
                os.makedirs(path)
            subprocess.Popen(f'explorer "{os.path.abspath(path)}"')
        except Exception as e:
            log_msg(f"開啟資料夾失敗: {e}")

    def _clear_log_console(self):
        if hasattr(self, "_stdout_redirector"):
            self._stdout_redirector.clear_queue()
        if hasattr(self, "_stderr_redirector"):
            self._stderr_redirector.clear_queue()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state="disabled")

    def _copy_log_console(self):
        content = self.log_text.get("1.0", tk.END).strip()
        if content:
            self._copy_to_clipboard(content, "已複製執行日誌到剪貼簿")

    def _restore_sash_pos(self):
        try:
            total_w = self.pane.winfo_width()
            if total_w <= 1:
                total_w = self.winfo_width() - 24
            if total_w > 400:
                if (not getattr(self, "_upgrading_geom", False)) and 280 <= pane_sash_pos <= total_w - 220:
                    self.pane.sashpos(0, pane_sash_pos)
                else:
                    self.pane.sashpos(0, int(total_w * DEFAULT_SASH_RATIO))
        except Exception:
            pass

    def create_widgets(self):
        build_main_widgets(
            self,
            current_version=CURRENT_VERSION,
            config_dir=CONFIG_DIR,
            abs_shot_path=os.path.abspath(base_path),
            last_selected_site=last_selected_site,
            on_check_updates=lambda: check_for_updates(auto=False),
        )

    # ================= 新增：網址管理與後續動作 =================
    def update_site_list(self):
        site_names = list(saved_sites.keys())
        
        tab1_options = ["【不開啟任何網頁】"] + site_names
        self.site_combo['values'] = tab1_options
        
        if last_selected_site in tab1_options:
            self.selected_site.set(last_selected_site)
        elif self.selected_site.get() not in tab1_options:
            self.selected_site.set("【不開啟任何網頁】")
            
        self.manage_site_combo['values'] = site_names
        if site_names:
            if self.manage_selected_site.get() not in site_names:
                self.manage_selected_site.set(site_names[0])
        else:
            self.manage_selected_site.set("")

    def on_manage_name_change(self, *args):
        """當網址管理名稱輸入 '5205' 時，顯示專用輸入框"""
        name = self.name_var.get().strip()
        
        if name == "5205":
            self.label_url.grid(row=1, column=0, padx=(0, 8), pady=5, sticky="w")
            self.entry_url.grid(row=1, column=1, pady=5, sticky="ew")
            self.label_5205_email.grid(row=2, column=0, padx=(0, 8), pady=5, sticky="w")
            self.entry_5205_email.grid(row=2, column=1, pady=5, sticky="ew")
            self.label_5205_pass.grid(row=3, column=0, padx=(0, 8), pady=5, sticky="w")
            self.entry_5205_pass.grid(row=3, column=1, pady=5, sticky="ew")
        else:
            self.label_url.grid(row=1, column=0, padx=(0, 8), pady=5, sticky="w")
            self.entry_url.grid(row=1, column=1, pady=5, sticky="ew")
            self.label_5205_email.grid_remove()
            self.entry_5205_email.grid_remove()
            self.label_5205_pass.grid_remove()
            self.entry_5205_pass.grid_remove()
            
    def add_site(self):
        name = self.name_var.get().strip()
        url = self.entry_url.get().strip()
        
        if name == "5205":
            email = self.entry_5205_email.get().strip()
            password = self.entry_5205_pass.get().strip()
            
            has_url = bool(url)
            has_account = bool(email or password)
            
            if not has_url and not has_account:
                messagebox.showwarning("提示", "請填寫「網址」或「帳號+密碼」其中一組！")
                return
                
            if has_url and has_account:
                messagebox.showwarning("防呆提示", "【網址】與【帳密】請擇一填寫！\n\n👉 純開網頁：只需填網址\n👉 自動上傳：只需填帳號+密碼 (網址請留空)")
                return
                
            if not has_url and (not email or not password):
                messagebox.showwarning("提示", "要使用自動上傳的話，5205 的帳號和密碼必須完整填寫喔！")
                return

            if name in saved_sites and not messagebox.askyesno("重複確認", f"網站名稱「{name}」已存在，是否要覆蓋更新設定？"):
                return
            saved_sites[name] = {"type": "5205", "url": url, "email": email, "password": password}
        else:
            if not name or not url:
                messagebox.showwarning("提示", "名稱和網址都不能是空的喔！")
                return
            if name in saved_sites and not messagebox.askyesno("重複確認", f"網站名稱「{name}」已存在，是否要覆蓋更新網址？"):
                return
            saved_sites[name] = url
            
        self.save_config()
        self.update_site_list()
        
        self.selected_site.set(name) 
        self.manage_selected_site.set(name)
        
        self.entry_name.delete(0, tk.END)
        self.entry_url.delete(0, tk.END)
        self.entry_5205_email.delete(0, tk.END)
        self.entry_5205_pass.delete(0, tk.END)
        
        log_msg(f"✅ 已加密儲存網站/服務: {name}")

    def delete_site(self):
        target = self.manage_selected_site.get()
        if not target: 
            messagebox.showwarning("提示", "請先選擇要刪除的網站！")
            return
        if messagebox.askyesno("確認", f"確定要在資料庫中刪除「{target}」嗎？"):
            if target in saved_sites:
                del saved_sites[target]
                self.save_config()
                self.update_site_list()
                log_msg(f"🗑️ 已刪除網站: {target}")

    def _finish_task(self, task_start_time=None, total_items=0):
        # 1. 獲取介面上的選擇與統計
        target_name = self.selected_site.get() 
        browser = self.browser_choice_var.get() 
        total_screenshots = sum(len(res.get('success_screenshot', [])) for res in session_results.values())
        has_shots = total_screenshots > 0

        # --- 關鍵邏輯 A：如果有截圖，且使用者選擇 5205 自動上傳 ---
        if target_name == "5205" and has_shots:
            site_data = saved_sites.get("5205", {})
            user_email = site_data.get("email", "") if isinstance(site_data, dict) else ""
            user_pass = site_data.get("password", "") if isinstance(site_data, dict) else ""

            if user_email and user_pass:
                self.set_task_status("5205 自動上傳中", busy=True)
                def run_upload_and_finish():
                    try:
                        import upload_5205
                        os.environ["UPLOAD_5205_EMAIL"] = user_email
                        os.environ["UPLOAD_5205_PASS"] = user_pass
                        os.environ["UPLOAD_5205_BROWSER"] = browser
                        log_msg("🚀 正在啟動 5205 自動上傳...")
                        upload_5205.main(external_log_func=log_msg) 
                        log_msg("✅ 5205 上傳任務已完全結束。")
                    except Exception as e:
                        log_msg(f"❌ 執行上傳時發生錯誤: {e}")
                    finally:
                        task_end_time = time.time() if task_start_time else None
                        generate_session_report(task_start_time, task_end_time, total_items)
                        self.set_task_status("待機就緒", busy=False)
                        self.after(500, self._open_folder_and_notify)
                
                threading.Thread(target=run_upload_and_finish, daemon=True).start()
                return
            else:
                log_msg("⚠️ 5205 未設定帳密，取消自動上傳。")

        # --- 關鍵邏輯 B：如果「沒選 5205」或者「沒帳密」或者「沒截圖」 ---
        self.set_task_status("待機就緒", busy=False)
        task_end_time = time.time() if task_start_time else None
        generate_session_report(task_start_time, task_end_time, total_items)

        if has_shots:
            if target_name != "【不開啟任何網頁】" and target_name != "5205":
                url_data = saved_sites.get(target_name, "")
                url = url_data if isinstance(url_data, str) else url_data.get("url", "")
                if url:
                    try:
                        if browser == "Edge": subprocess.Popen(f'start msedge "{url}"', shell=True)
                        elif browser == "Chrome": subprocess.Popen(f'start chrome "{url}"', shell=True)
                    except: pass
            
            self.after(1000, self._open_folder_and_notify)
        else:
            log_msg("本次任務無截圖紀錄。")
            self._pop_topmost_message("任務搞定！報告已經產生！\n\n(提示：本次無執行截圖)")
            
    def _open_folder_and_notify(self):
        abs_path = os.path.abspath(base_path)
        log_msg("正在為您開啟截圖資料夾...")
        try:
            subprocess.Popen(f'explorer "{abs_path}"')
        except Exception as e:
            log_msg(f"開啟截圖資料夾失敗: {e}")

        self.after(1200, self._resize_folder_and_notify, abs_path)

    def _resize_folder_and_notify(self, abs_path):
        try:
            folder_name = os.path.basename(abs_path)
            hwnd = ctypes.windll.user32.FindWindowW("CabinetWClass", folder_name)
            if not hwnd:
                hwnd = ctypes.windll.user32.FindWindowW(None, folder_name)

            if hwnd:
                sw = ctypes.windll.user32.GetSystemMetrics(0)
                sh = ctypes.windll.user32.GetSystemMetrics(1)
                w, h = sw // 2, sh // 2
                x, y = 50, 50 
                ctypes.windll.user32.SetWindowPos(hwnd, -1, x, y, w, h, 0x0040)
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                self.after(500, lambda: ctypes.windll.user32.SetWindowPos(hwnd, -2, x, y, w, h, 0x0040))
        except Exception as e:
            log_msg(f"資料夾視窗自動排版失敗: {e}")

        self.after(1000, self._pop_topmost_message, "任務搞定！報告已經產生！\n\n網頁與資料夾已為您開啟。")

    def _pop_topmost_message(self, msg):
        self.attributes('-topmost', True)
        self.update()
        self.attributes('-topmost', False)
        global session_egift_count
        if session_egift_count > 0:
            msg += f"\n\n🎁 提醒：本次任務共發現 {session_egift_count} 筆符合 E-Gift 資格的公司！\n👉 請記得前往「撤銷與 E-Gift」分頁手動更新清單喔！"
        
        fail_count = sum(len(res.get('fail_vote', [])) + len(res.get('fail_screenshot', [])) for res in session_results.values())

        if fail_count > 0:
            msg = msg.replace("任務搞定！", "任務執行結束！")
            warning_msg = f"{msg}\n\n⚠️ 注意：偵測到 {fail_count} 筆「投票」或「截圖」失敗！\n👉 請務必查看 LOG 報告檔確認詳細失敗原因，並視情況重新跑一次。"
            messagebox.showwarning("任務結束 (有部分失敗)", warning_msg)
        else:
            messagebox.showinfo("完成", msg)

    def start_mode_1(self):
        self.save_config()
        target_accounts = [acc for acc in user_accounts if self.check_vars_auto.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts: return messagebox.showwarning("提示", "請勾選至少一個帳號！")
        
        self._clear_log_console()
        self.set_task_status("自動任務執行中", busy=True)
        threading.Thread(target=self.run_logic_mode_1, args=(target_accounts,), daemon=True).start()

    def start_mode_2(self):
        self.save_config()  
        target_accounts = [acc for acc in user_accounts if self.check_vars_single.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts: return messagebox.showwarning("提示", "請勾選至少一個補圖帳號！")
        stocks = self.stock_list_entry.get("1.0", tk.END).strip()
        if not stocks: return messagebox.showwarning("錯誤", "請輸入股票代號")
        
        self._clear_log_console()
        self.set_task_status("單筆補圖中", busy=True)
        threading.Thread(target=self.run_logic_mode_2, args=(target_accounts, stocks), daemon=True).start()

    def start_mode_3(self):
        self.save_config()
        target_accounts = [acc for acc in user_accounts if self.check_vars_revoke.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts: return messagebox.showwarning("提示", "請勾選至少一個撤銷帳號！")
        mode = self.revoke_mode_var.get()
        stocks_str = self.revoke_stock_list.get("1.0", tk.END).strip()
        stock_list = re.findall(r'\d+', stocks_str)
        if mode == "all" and stock_list: return messagebox.showerror("衝突", "選擇全部撤銷請清空下方代號欄位。")
        if mode == "specific" and not stock_list: return messagebox.showerror("錯誤", "請輸入指定股票代號")
            
        self._clear_log_console()
        self.set_task_status("撤銷執行中", busy=True)
        threading.Thread(target=self.run_logic_mode_3, args=(target_accounts, mode, stock_list), daemon=True).start()

    def run_logic_mode_1(self, target_accounts):
        global driver, voteinfolist, session_results, user_name_map
        session_results = {}; user_name_map = {} 
        start_time = time.time(); total_items = 0
        log_msg("=== 自動任務開始 ===")
        if not os.path.exists(base_path): os.makedirs(base_path)
        
        read_voteinfolist(voteinfolist)
        for acc in target_accounts:
             uid = acc['id']
             if uid not in voteinfolist: voteinfolist[uid] = {}
             elif isinstance(voteinfolist[uid], list):
                 voteinfolist[uid] = {sid: 0 for sid in voteinfolist[uid]}
                 
        maintenance_flag = False
        
        try:
            if driver is None: driver = get_driver()
        except Exception as e:
            log_msg(f"瀏覽器初始啟動失敗: {e}")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts: user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                user_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag: break
                if not user_id: continue
                
                try: driver.current_url
                except:
                    log_msg("瀏覽器意外關閉，正在重新啟動...")
                    try: driver = get_driver()
                    except: log_msg("重啟失敗，跳過此帳號"); continue

                try:
                    log_msg(f"--- 正在處理: {user_id} ---")
                    try: autoLogin(user_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("!!! 系統維護中，暫停任務 !!!")
                        maintenance_flag = True; break 
                    except LoginTimeoutError: 
                        log_msg("登入逾時或憑證卡死，將重啟瀏覽器...")
                        if user_id not in session_results:
                            session_results[user_id] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}
                        session_results[user_id]['fail_vote'].append("登入失敗(逾時/卡死)")
                        force_quit_driver(driver) 
                        driver = None 
                        continue

                    pending_dict = voteinfolist.get(user_id, {})
                    if pending_dict:
                        log_msg(f"發現上次遺留的截圖任務，共 {len(pending_dict)} 張，優先處理重試...")
                        for stock_id in list(pending_dict.keys()):
                            total_items += 1
                            if auto_screenshot(user_id, stock_id) == 0:
                                del voteinfolist[user_id][stock_id] 
                                write_voteinfolist(voteinfolist)
                            else:
                                voteinfolist[user_id][stock_id] += 1 
                                if voteinfolist[user_id][stock_id] > 1:
                                    log_msg(f"[{stock_id}] 截圖已重試失敗，放棄後續重試，避免鬼打牆。")
                                    del voteinfolist[user_id][stock_id]
                                write_voteinfolist(voteinfolist)

                    if autovote(user_id) != 0: log_msg(f"{user_id} 投票過程有點小問題")
                    
                    current_dict = voteinfolist.get(user_id, {})
                    new_items = {k: v for k, v in current_dict.items() if v == 0}
                    
                    if new_items:
                        log_msg(f"開始進行新投票的截圖，共 {len(new_items)} 張...")
                        for stock_id in list(new_items.keys()):
                            total_items += 1
                            if auto_screenshot(user_id, stock_id) == 0:
                                del voteinfolist[user_id][stock_id]
                                write_voteinfolist(voteinfolist)
                            else:
                                voteinfolist[user_id][stock_id] += 1
                                write_voteinfolist(voteinfolist)
                    elif not pending_dict: 
                        log_msg("沒有需要截圖的項目。")
                        
                    logout()
                    
                except Exception as e:
                    log_msg(f"帳號 {user_id} 執行遇到狀況: {e}")
                    force_quit_driver(driver)
                    driver = None

        finally:
            force_quit_driver(driver)
            driver = None

        end_time = time.time()
        log_msg("=== 投票+截圖任務完成 ===")
        if maintenance_flag: 
            def _warn_maint():
                self.set_task_status("待機就緒", busy=False)
                self.attributes('-topmost', True)
                self.update()
                self.attributes('-topmost', False)
                messagebox.showwarning("暫停", "因為系統維護，目前已終止任務！")
            self.after(0, _warn_maint)
        else: 
            self.after(0, lambda: self._finish_task(start_time, total_items))

    def run_logic_mode_2(self, target_accounts, stocks_str):
        global driver, session_results, user_name_map
        session_results = {}; user_name_map = {} 
        start_time = time.time(); total_items = 0
        
        log_msg(f"=== 開始補圖，共 {len(target_accounts)} 個帳號 ===")
        stock_list = re.findall(r'\d+', stocks_str)
        if not stock_list:
            log_msg("沒有有效的股票代號")
            self.set_task_status("待機就緒", busy=False)
            return
            
        maintenance_flag = False
        try:
            if driver is None: driver = get_driver()
        except: 
            log_msg("瀏覽器啟動失敗")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts: user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                target_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag: break
                try: driver.current_url
                except:
                    log_msg("瀏覽器意外關閉，重啟中...")
                    try: driver = get_driver()
                    except: continue

                try:
                    log_msg(f"--- 補圖帳號: {target_id} (使用: {current_login_type}) ---")
                    try: 
                        autoLogin(target_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("系統維護中，停止任務")
                        maintenance_flag = True; break
                    except LoginTimeoutError: 
                        log_msg("登入逾時，將重啟瀏覽器...")
                        session_results.setdefault(target_id, {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []})
                        session_results[target_id]['fail_vote'].append("登入失敗")
                        force_quit_driver(driver)
                        driver = None
                        continue

                    for stock_id in stock_list:
                        total_items += 1
                        auto_screenshot(target_id, stock_id)

                    logout()
                except Exception as e:
                    log_msg(f"{target_id} 執行失敗: {e}")
                    force_quit_driver(driver)
                    driver = None
        finally:
            force_quit_driver(driver)
            driver = None

        end_time = time.time()
        log_msg("=== 補圖任務結束 ===")
        self.after(0, lambda: self._finish_task(start_time, total_items))

    def run_logic_mode_3(self, target_accounts, mode, stock_list):
        global driver, session_results, user_name_map
        session_results = {}; user_name_map = {} 
        start_time = time.time() 
        
        log_msg(f"=== 開始撤銷任務 ({'全部' if mode=='all' else '指定'})，共 {len(target_accounts)} 個帳號 ===")
        
        maintenance_flag = False
        try:
            if driver is None: driver = get_driver()
        except: 
            log_msg("瀏覽器啟動失敗")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts: user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                target_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag: break
                try: driver.current_url
                except:
                    log_msg("瀏覽器意外關閉，重啟中...")
                    try: driver = get_driver()
                    except: continue

                if target_id not in session_results:
                    session_results[target_id] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}

                try:
                    log_msg(f"--- 撤銷帳號: {target_id} (使用: {current_login_type}) ---")
                    try: 
                        autoLogin(target_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("系統維護中，停止任務")
                        maintenance_flag = True; break
                    except LoginTimeoutError: 
                        log_msg("登入逾時，將重啟瀏覽器...")
                        force_quit_driver(driver)
                        driver = None
                        continue

                    auto_revoke(target_id, mode, stock_list)
                    logout()
                except Exception as e:
                    log_msg(f"{target_id} 執行失敗: {e}")
                    force_quit_driver(driver)
                    driver = None
        finally:
            force_quit_driver(driver)
            driver = None

        total_items = sum(len(res.get('success', [])) for res in session_results.values()) 
        log_msg("=== 撤銷任務結束 ===")
        self.after(0, lambda: self._finish_task(start_time, total_items))
        
    def start_egift_scan(self):
        self.save_config()
        target_accounts = [acc for acc in user_accounts if self.check_vars_revoke.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts: return messagebox.showwarning("提示", "請勾選至少一個帳號！")
        
        self._clear_log_console()
        self.set_task_status("E-Gift 掃描中", busy=True)
        threading.Thread(target=self.run_logic_egift_scan, args=(target_accounts,), daemon=True).start()

    def run_logic_egift_scan(self, target_accounts):
        global driver, session_results, user_name_map
        session_results = {}; user_name_map = {} 
        
        log_msg(f"=== 開始 E-Gift 獨立掃描，共 {len(target_accounts)} 個帳號 ===")
        maintenance_flag = False
        
        try:
            if driver is None: driver = get_driver()
        except: 
            log_msg("瀏覽器啟動失敗")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts: user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                target_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag: break
                try: driver.current_url
                except:
                    log_msg("瀏覽器意外關閉，重啟中...")
                    try: driver = get_driver()
                    except: continue

                try:
                    log_msg(f"--- 準備掃描: {target_id} (使用: {current_login_type}) ---")
                    try: 
                        autoLogin(target_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("系統維護中，停止任務")
                        maintenance_flag = True; break
                    except LoginTimeoutError: 
                        log_msg("登入逾時，將重啟瀏覽器...")
                        force_quit_driver(driver)
                        driver = None
                        continue

                    scan_egifts_and_save(target_id)
                    logout()
                except Exception as e:
                    log_msg(f"{target_id} 執行失敗: {e}")
                    force_quit_driver(driver)
                    driver = None
        finally:
            force_quit_driver(driver)
            driver = None

        log_msg("=== E-Gift 獨立掃描任務結束 ===")
        def _done_egift():
            self.set_task_status("待機就緒", busy=False)
            messagebox.showinfo("掃描完成", "E-Gift 清單掃描完畢！\n請至程式資料夾查看【E-Gift領取清單.txt】")
        self.after(0, _done_egift)

if __name__ == "__main__":
    app = App()
    app.mainloop()
