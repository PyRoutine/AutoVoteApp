import os
import re
import sys
import time
import threading
import subprocess
import urllib.parse
import tkinter as tk
from tkinter import ttk, messagebox
from modules import state
from modules.ui_widgets import (
    F_BODY, F_BOLD, F_MONO, F_TITLE, THEME,
    RoundedBox, create_modern_button,
    _apply_window_icon, _style_window_titlebar, _center_window,
)


def parse_version(v):
    """解析版本號，支援正式版（如 5.5）與開發版（如 5.5-beta.1）。

    排序規則：5.4 < 5.5-beta.1 < 5.5-beta.2 < 5.5 < 5.6-beta.1
    """
    text = str(v or "").strip().lstrip("vV")
    m = re.match(r'^(\d+(?:\.\d+)*)(?:[-_.]?(?:beta|dev|rc)\.?(\d+)?)?$', text, re.IGNORECASE)
    if not m:
        nums = tuple(int(x) for x in re.findall(r'\d+', text)) or (0,)
        is_stable = 0 if state.is_beta_version(text) else 1
        return (nums, is_stable, 0)
    core = tuple(int(x) for x in m.group(1).split('.'))
    has_pre = bool(re.search(r'(?:beta|dev|rc)', text, re.IGNORECASE))
    if has_pre:
        pre_num = int(m.group(2)) if m.group(2) is not None else 0
        return (core, 0, pre_num)
    return (core, 1, 0)


def check_for_updates(app, current_version, version_info_url=None, auto=False, on_ignore_save=None, channel=None):
    # 啟動背景執行緒來檢查網路，避免卡死主視窗 UI
    cfg = state.get_edition_config()
    stable_url = version_info_url or cfg.get("version_info_url", state.VERSION_INFO_URL)
    beta_url = cfg.get("beta_version_info_url", state.BETA_VERSION_INFO_URL)
    target_channel = channel or state.update_channel
    threading.Thread(
        target=_check_for_updates_thread,
        args=(app, current_version, stable_url, beta_url, target_channel, auto, on_ignore_save),
        daemon=True,
    ).start()


def _fetch_version_json(requests_mod, url, timestamp):
    resp = requests_mod.get(f"{url}?t={timestamp}", timeout=5)
    if resp.status_code != 200:
        return None
    data = resp.json()
    if not isinstance(data, dict) or not data.get("version") or not data.get("url"):
        return None
    return data


def _check_for_updates_thread(app, current_version, stable_url, beta_url, channel, auto, on_ignore_save=None):
    # 如果是系統自動檢查，且目前時間還在「7天免打擾」期間內，則直接略過
    if auto and time.time() < state.ignore_update_until:
        return

    try:
        import requests
        timestamp = int(time.time())

        candidates = []
        stable_data = _fetch_version_json(requests, stable_url, timestamp)
        if stable_data:
            stable_data["_channel"] = state.CHANNEL_STABLE
            candidates.append(stable_data)

        if channel == state.CHANNEL_BETA and beta_url:
            try:
                beta_data = _fetch_version_json(requests, beta_url, timestamp)
                if beta_data:
                    beta_data["_channel"] = state.CHANNEL_BETA
                    candidates.append(beta_data)
            except Exception:
                # 若尚未發布開發版 json，安靜回退至正式版清單
                pass

        if not candidates:
            raise RuntimeError("無法取得遠端版本資訊")

        best = max(candidates, key=lambda item: parse_version(item.get("version")))
        remote_version = best.get("version")
        download_url = best.get("url")
        update_notes = best.get("notes", "無詳細更新說明")
        is_remote_beta = (best.get("_channel") == state.CHANNEL_BETA) or state.is_beta_version(remote_version)

        if parse_version(remote_version) > parse_version(current_version):
            # 必須回到主執行緒 (Main Thread) 才能建立 Tkinter 視窗！
            app.after(
                0,
                lambda: _show_update_window(
                    app,
                    current_version,
                    remote_version,
                    download_url,
                    update_notes,
                    auto,
                    on_ignore_save,
                    is_beta=is_remote_beta,
                ),
            )
        else:
            # 只有手動點擊檢查時，才跳出「已是最新版本」的提示
            if not auto:
                ch_label = "開發版測試頻道" if channel == state.CHANNEL_BETA else "正式版頻道"
                app.after(
                    0,
                    lambda: messagebox.showinfo(
                        "檢查更新",
                        f"目前已是最新版本 (v{current_version})\n目前更新頻道：{ch_label}",
                    ),
                )
    except Exception as e:
        if not auto:
            app.after(0, lambda err=e: messagebox.showerror("更新失敗", f"無法檢查更新，請確認網路連線。\n({err})"))


def _show_update_window(app, current_version, remote_version, download_url, update_notes, auto, on_ignore_save=None, is_beta=False):
    update_win = tk.Toplevel(app) if app is not None else tk.Toplevel()
    update_win.title("開發版更新通知" if is_beta else "軟體更新通知")
    update_win.configure(bg=THEME["bg"])
    update_win.attributes('-topmost', True)
    update_win.minsize(440, 290)
    _apply_window_icon(update_win)
    _style_window_titlebar(update_win, THEME["header_bg"], THEME["text"])

    outer = tk.Frame(update_win, bg=THEME["bg"], padx=18, pady=16)
    outer.pack(fill="both", expand=True)

    card_box = RoundedBox(
        outer,
        radius=14,
        outer_bg=THEME["bg"],
        fill=THEME["card_bg"],
        border=THEME["card_border"],
        pad_x=18,
        pad_y=16,
        top_highlight="#FFFFFF",
    )
    card_box.pack(fill="both", expand=True)
    content = card_box.inner

    hdr = tk.Frame(content, bg=THEME["card_bg"])
    hdr.pack(fill="x", pady=(0, 10))
    tk.Frame(hdr, bg="#D97706" if is_beta else THEME["primary"], width=4, height=18).pack(side="left", padx=(0, 8))
    tk.Label(
        hdr,
        text="發現新開發版（Beta）" if is_beta else "發現新版本",
        font=F_TITLE,
        bg=THEME["card_bg"],
        fg=THEME["text"],
        anchor="w",
    ).pack(side="left")

    ver_box = RoundedBox(
        content,
        radius=10,
        outer_bg=THEME["card_bg"],
        fill=THEME["subtle_bg"],
        border=THEME["card_border"],
        pad_x=12,
        pad_y=8,
    )
    ver_box.pack(fill="x", pady=(0, 12))
    ver_row = ver_box.inner
    tk.Label(
        ver_row,
        text=f"目前版本：v{current_version}",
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

    notes_box = RoundedBox(
        content,
        radius=10,
        outer_bg=THEME["card_bg"],
        fill=THEME["subtle_bg"],
        border=THEME["card_border"],
        pad_x=10,
        pad_y=8,
    )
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
        ttk.Checkbutton(
            content,
            text="7天內不再自動檢查更新",
            variable=ignore_var,
            style="Modern.TCheckbutton",
        ).pack(anchor="w", pady=(10, 0))

    btn_frame = tk.Frame(content, bg=THEME["card_bg"])
    btn_frame.pack(fill="x", pady=(14, 0))

    def on_yes():
        update_win.destroy()
        perform_update(download_url)

    def on_no():
        if auto and ignore_var.get():
            state.ignore_update_until = time.time() + 7 * 24 * 60 * 60
            try:
                if on_ignore_save is not None:
                    on_ignore_save()
                elif app is not None:
                    app.save_config()
            except Exception:
                pass
        update_win.destroy()

    create_modern_button(btn_frame, "立即下載更新", on_yes, variant="primary", padx=18, pady=7).pack(side="right", padx=(8, 0))
    create_modern_button(btn_frame, "稍後再說", on_no, variant="secondary", padx=16, pady=6).pack(side="right")

    update_win.update_idletasks()
    req_w = max(470, update_win.winfo_reqwidth())
    req_h = max(340, update_win.winfo_reqheight())
    _center_window(update_win, req_w, req_h)
    return update_win


def perform_update(download_url):
    progress_win = None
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
        card_box = RoundedBox(
            outer,
            radius=14,
            outer_bg=THEME["bg"],
            fill=THEME["card_bg"],
            border=THEME["card_border"],
            pad_x=18,
            pad_y=16,
            top_highlight="#FFFFFF",
        )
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
        try:
            if progress_win is not None:
                progress_win.destroy()
        except Exception:
            pass
        messagebox.showerror("更新失敗", f"下載或替換檔案時發生錯誤：\n{e}")
