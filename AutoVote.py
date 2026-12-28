import sys
import os
import time
import re
import subprocess
import threading
import ctypes
from __version__ import CURRENT_VERSION
from modules import security

# 與 Tkinter 載入並行預熱硬體金鑰
security.start_cipher_prewarm()

os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--log-level=3"

# 在載入 Tkinter 前啟用 High-DPI 支援
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from modules import state, storage, excel_io, updater
from modules.security import (
    get_hw_key, encrypt_data, decrypt_data,
    get_anonymous_dirname, get_app_data_path,
)
from modules.state import (
    UI_GEOM_VERSION, DEFAULT_SASH_RATIO,
    SystemMaintenanceError, LoginTimeoutError,
    log_msg, clean_filename, get_executable_dir,
)
from modules.tdcc_browser import (
    force_quit_driver, get_driver, logout,
    close_tdcc_upload_tab_and_back, pass_active_form, autoLogin,
)
from modules.tdcc_voting import voting, autovote
from modules.tdcc_screenshot import (
    screenshot, auto_screenshot, batch_auto_screenshot,
    scan_egifts_and_save, flush_screenshot_saves,
)
from modules.tdcc_revoke import process_single_revoke, auto_revoke
from modules.storage import (
    load_config_from_disk, save_config_to_disk,
    write_voteinfolist, read_voteinfolist,
    generate_combined_egift_file, generate_session_report,
)
from modules.ui_widgets import (
    FONT_UI, FONT_MONO, F_BODY, F_BOLD, F_TITLE, F_MONO, THEME,
    _style_window_titlebar, _apply_window_icon, _center_window,
    RoundedBox, RoundedPill, RoundedButton,
    create_modern_button, create_bordered_text, create_card,
    ScrollableFrame, TextRedirector, configure_ttk_styles,
)
from modules.ui_layout import build_main_widgets
from modules.ui_dialogs import show_disclaimer_dialog

os.chdir(get_executable_dir())

_active_app = None


def check_for_updates(auto=False):
    target_app = _active_app
    version_url = (
        target_app.edition_cfg["version_info_url"]
        if target_app is not None and hasattr(target_app, "edition_cfg")
        else state.get_edition_config()["version_info_url"]
    )
    # 若本身正在執行開發版 EXE，即使設定未勾也以開發版頻道檢查（方便持續收到新 beta 與最終正式版）
    effective_channel = (
        state.CHANNEL_BETA
        if state.is_beta_mode(CURRENT_VERSION)
        else state.update_channel
    )
    updater.check_for_updates(
        target_app,
        CURRENT_VERSION,
        version_info_url=version_url,
        auto=auto,
        on_ignore_save=(target_app.save_config if target_app is not None else None),
        channel=effective_channel,
    )


class App(tk.Tk):
    def __init__(self, edition=state.EDITION_FULL):
        global _active_app
        super().__init__()
        _active_app = self
        self.edition = edition
        state.app_edition = edition
        self.edition_cfg = state.get_edition_config(edition)
        self.withdraw()
        title_suffix = " [開發版]" if state.is_beta_version(CURRENT_VERSION) else ""
        self.title(self.edition_cfg["title"] + title_suffix)

        # 預先載入設定，以取得儲存的視窗大小
        self.load_config()
        self._upgrading_geom = (state.ui_geom_ver < UI_GEOM_VERSION)

        # 套用記憶的主視窗大小，並防止視窗超出螢幕邊界
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        default_w = min(1180, int(sw * 0.92))
        default_h = min(920, max(580, int((sh - 88) * 0.94)))
        min_w = min(840, int(sw * 0.85))
        min_h = min(680, int(sh * 0.75))
        max_h = max(min_h, sh - 88)
        applied_geom = False
        if state.main_window_geom:
            m = re.match(r'^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$', state.main_window_geom.strip())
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

        log_msg(f"=== 歡迎使用 {self.edition_cfg['title']} (v{CURRENT_VERSION}) ===")
        if state.is_beta_mode(CURRENT_VERSION):
            log_msg("🧪 目前處於【開發版模式 (Beta)】，測試穩定後將發布至正式版。")
        log_msg(self.edition_cfg["welcome_desc"])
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
        abs_path = os.path.abspath(state.base_path)
        if not os.path.exists(abs_path):
            os.makedirs(abs_path)
        try:
            subprocess.Popen(f'explorer "{abs_path}"')
        except Exception as e:
            log_msg(f"開啟截圖資料夾失敗: {e}")

    def on_closing(self):
        state.main_window_geom = self.geometry()
        if hasattr(self, 'pane'):
            try:
                state.pane_sash_pos = self.pane.sashpos(0)
            except Exception:
                pass
        self.save_config()
        self.destroy()

    def show_disclaimer(self, force_show=False):
        return show_disclaimer_dialog(self, force_show=force_show)

    def load_config(self):
        load_config_from_disk()
        self.vote_speed_var = tk.StringVar(value=str(state.vote_speed))
        self.shot_speed_var = tk.StringVar(value=str(state.shot_speed))
        self.screenshot_mode_var = tk.IntVar(value=state.screenshot_mode)
        self.name_source_mode_var = tk.IntVar(value=state.name_source_mode)
        self.join_draw_var = tk.BooleanVar(value=state.join_draw)
        self.revoke_mode_var = tk.StringVar(value="specific")
        self.browser_choice_var = tk.StringVar(value=state.browser_choice)
        self.beta_channel_var = tk.BooleanVar(value=(state.update_channel == state.CHANNEL_BETA))

    def on_toggle_beta_channel(self):
        state.update_channel = (
            state.CHANNEL_BETA if self.beta_channel_var.get() else state.CHANNEL_STABLE
        )
        if hasattr(self, "beta_badge_pill"):
            if state.is_beta_mode(CURRENT_VERSION):
                if not self.beta_badge_pill.winfo_ismapped():
                    self.beta_badge_pill.pack(side="left", padx=(6, 0))
            else:
                self.beta_badge_pill.pack_forget()
        mode_text = "開發版模式 (Beta 測試頻道)" if state.update_channel == state.CHANNEL_BETA else "正式版頻道 (穩定)"
        log_msg(f"🔄 更新頻道已切換為：{mode_text}")
        self.save_config()

    def save_config(self):
        try:
            state.main_window_geom = self.geometry()
            if hasattr(self, 'pane'):
                state.pane_sash_pos = self.pane.sashpos(0)
        except Exception:
            pass

        try:
            try:
                v_val = float(self.vote_speed_var.get())
                state.vote_speed = v_val
                s_val = float(self.shot_speed_var.get())
                state.shot_speed = s_val
            except ValueError:
                messagebox.showerror("設定錯誤", "速度倍率請輸入有效的數字")
                return
            state.screenshot_mode = self.screenshot_mode_var.get()
            state.name_source_mode = self.name_source_mode_var.get()
            state.join_draw = self.join_draw_var.get()
            state.browser_choice = self.browser_choice_var.get()
            if hasattr(self, 'beta_channel_var'):
                state.update_channel = (
                    state.CHANNEL_BETA if self.beta_channel_var.get() else state.CHANNEL_STABLE
                )

            if hasattr(self, 'selected_site'):
                state.last_selected_site = self.selected_site.get()

            save_config_to_disk()
        except Exception as e:
            log_msg(f"儲存設定失敗: {e}")

    # 速率微調輔助函數
    def _adj_val(self, var, delta):
        try:
            curr_val = float(var.get()) if var.get() else 1.0
            new_val = round(curr_val + delta, 1)
            if new_val < 0.1:
                new_val = 0.1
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
            state_val = select_all_var.get()
            for v in vars_dict.values():
                v.set(state_val)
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
        all_candidates = (
            (getattr(self, "auto_scroll_frame", None), self.check_vars_auto),
            (getattr(self, "single_scroll_frame", None), self.check_vars_single),
            (getattr(self, "revoke_scroll_frame", None), self.check_vars_revoke),
        )
        frames = [(frame, var_dict) for frame, var_dict in all_candidates if frame is not None]

        for frame, var_dict in frames:
            for w in frame.winfo_children():
                w.destroy()
            var_dict.clear()

        accounts = state.user_accounts
        if not accounts:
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
            for acc in accounts:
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

        rows = max(1, (len(accounts) + 3) // 4)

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
        for idx, acc in enumerate(accounts):
            tag = "even" if idx % 2 == 0 else "odd"
            self.user_tree.insert("", "end", values=(acc['name'], acc['id'], acc['login_type']), tags=(tag,))

    def add_or_update_user(self):
        name = self.entry_uname.get().strip()
        uid = self.entry_uid.get().strip().upper()
        login = self.combo_ulogin.get().strip()

        if not name or not uid:
            messagebox.showwarning("提示", "姓名與身分證不能空白！")
            return

        for acc in state.user_accounts:
            if acc['id'] != uid and acc['name'] == name:
                messagebox.showerror("錯誤", f"姓名「{name}」已存在於其他帳號中，請使用不同的名稱！")
                return

        target_idx = -1
        for i, acc in enumerate(state.user_accounts):
            if acc['id'] == uid:
                target_idx = i
                break

        if target_idx != -1:
            old_name = state.user_accounts[target_idx]['name']
            if not messagebox.askyesno("重複確認", f"身分證「{uid}」已經存在 (原姓名：{old_name})。\n\n請問是否要覆蓋更新此帳號的資料？"):
                return
            state.user_accounts[target_idx]['name'] = name
            state.user_accounts[target_idx]['login_type'] = login
            log_msg(f"✅ 已更新帳號資料: {name} ({uid})")
        else:
            state.user_accounts.append({'name': name, 'id': uid, 'login_type': login})
            log_msg(f"✅ 已新增帳號: {name} ({uid})")

        self.save_config()
        self.refresh_user_lists()
        self.entry_uname.delete(0, tk.END)
        self.entry_uid.delete(0, tk.END)

    def delete_selected_user(self):
        selected = self.user_tree.selection()
        if not selected:
            return

        uid = str(self.user_tree.item(selected[0])['values'][1])
        state.user_accounts = [acc for acc in state.user_accounts if str(acc['id']) != uid]

        self.save_config()
        self.refresh_user_lists()
        log_msg(f"🗑️ 已刪除帳號: {uid}")

    def generate_excel_template(self):
        try:
            save_path = excel_io.create_account_template()
            messagebox.showinfo("成功", f"空白範本已產生！\n\n檔案位置：\n{save_path}")
            log_msg("📄 已自動產生 Excel 匯入範本")
        except Exception as e:
            messagebox.showerror("錯誤", f"產生範本時發生錯誤:\n{e}\n\n(請確認環境是否有安裝 openpyxl 套件)")

    def import_from_excel(self):
        file_path = filedialog.askopenfilename(
            title="選擇 Excel 檔案",
            filetypes=[("Excel 檔案", "*.xlsx *.xls"), ("所有檔案", "*.*")],
        )
        if not file_path:
            return

        try:
            has_rows, parsed_rows = excel_io.parse_accounts_from_excel(file_path)
            if not has_rows:
                messagebox.showinfo("匯入成功", "Excel 檔案內無資料。")
                return

            imported_count, updated_count = excel_io.merge_accounts(state.user_accounts, parsed_rows)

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
                if (not getattr(self, "_upgrading_geom", False)) and 280 <= state.pane_sash_pos <= total_w - 220:
                    self.pane.sashpos(0, state.pane_sash_pos)
                else:
                    self.pane.sashpos(0, int(total_w * DEFAULT_SASH_RATIO))
        except Exception:
            pass

    def create_widgets(self):
        build_main_widgets(
            self,
            current_version=CURRENT_VERSION,
            config_dir=state.CONFIG_DIR,
            abs_shot_path=os.path.abspath(state.base_path),
            last_selected_site=state.last_selected_site,
            on_check_updates=lambda: check_for_updates(auto=False),
            edition=self.edition,
        )

    # ================= 網址管理與後續動作 =================
    def update_site_list(self):
        site_names = list(state.saved_sites.keys())

        tab1_options = ["【不開啟任何網頁】"] + site_names
        self.site_combo['values'] = tab1_options

        if state.last_selected_site in tab1_options:
            self.selected_site.set(state.last_selected_site)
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

            if name in state.saved_sites and not messagebox.askyesno("重複確認", f"網站名稱「{name}」已存在，是否要覆蓋更新設定？"):
                return
            state.saved_sites[name] = {"type": "5205", "url": url, "email": email, "password": password}
        else:
            if not name or not url:
                messagebox.showwarning("提示", "名稱和網址都不能是空的喔！")
                return
            if name in state.saved_sites and not messagebox.askyesno("重複確認", f"網站名稱「{name}」已存在，是否要覆蓋更新網址？"):
                return
            state.saved_sites[name] = url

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
            if target in state.saved_sites:
                del state.saved_sites[target]
                self.save_config()
                self.update_site_list()
                log_msg(f"🗑️ 已刪除網站: {target}")

    def _finish_task(self, task_start_time=None, total_items=0):
        # 1. 獲取介面上的選擇與統計
        target_name = self.selected_site.get()
        browser = self.browser_choice_var.get()
        total_screenshots = sum(len(res.get('success_screenshot', [])) for res in state.session_results.values())
        has_shots = total_screenshots > 0

        # --- 關鍵邏輯 A：如果有截圖，且使用者選擇 5205 自動上傳 ---
        if target_name == "5205" and has_shots:
            site_data = state.saved_sites.get("5205", {})
            user_email = site_data.get("email", "") if isinstance(site_data, dict) else ""
            user_pass = site_data.get("password", "") if isinstance(site_data, dict) else ""

            if user_email and user_pass:
                self.set_task_status("5205 自動上傳中", busy=True)

                def run_upload_and_finish():
                    try:
                        from private import upload_5205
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
                url_data = state.saved_sites.get(target_name, "")
                url = url_data if isinstance(url_data, str) else url_data.get("url", "")
                if url:
                    try:
                        if browser == "Edge":
                            subprocess.Popen(f'start msedge "{url}"', shell=True)
                        elif browser == "Chrome":
                            subprocess.Popen(f'start chrome "{url}"', shell=True)
                    except Exception:
                        pass

            self.after(1000, self._open_folder_and_notify)
        else:
            log_msg("本次任務無截圖紀錄。")
            self._pop_topmost_message("任務搞定！報告已經產生！\n\n(提示：本次無執行截圖)")

    def _open_folder_and_notify(self):
        abs_path = os.path.abspath(state.base_path)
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
        if state.session_egift_count > 0:
            egift_tab_name = "補圖與 E-Gift" if self.edition == state.EDITION_LITE else "撤銷與 E-Gift"
            msg += f"\n\n🎁 提醒：本次任務共發現 {state.session_egift_count} 筆符合 E-Gift 資格的公司！\n👉 請記得前往「{egift_tab_name}」分頁手動更新清單喔！"

        fail_count = sum(len(res.get('fail_vote', [])) + len(res.get('fail_screenshot', [])) for res in state.session_results.values())

        if fail_count > 0:
            msg = msg.replace("任務搞定！", "任務執行結束！")
            warning_msg = f"{msg}\n\n⚠️ 注意：偵測到 {fail_count} 筆「投票」或「截圖」失敗！\n👉 請務必查看 LOG 報告檔確認詳細失敗原因，並視情況重新跑一次。"
            messagebox.showwarning("任務結束 (有部分失敗)", warning_msg)
        else:
            messagebox.showinfo("完成", msg)

    def start_mode_1(self):
        self.save_config()
        target_accounts = [acc for acc in state.user_accounts if self.check_vars_auto.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts:
            return messagebox.showwarning("提示", "請勾選至少一個帳號！")

        self._clear_log_console()
        self.set_task_status("自動任務執行中", busy=True)
        threading.Thread(target=self.run_logic_mode_1, args=(target_accounts,), daemon=True).start()

    def start_mode_2(self):
        self.save_config()
        target_accounts = [acc for acc in state.user_accounts if self.check_vars_single.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts:
            return messagebox.showwarning("提示", "請勾選至少一個補圖帳號！")
        stocks = self.stock_list_entry.get("1.0", tk.END).strip()
        if not stocks:
            return messagebox.showwarning("錯誤", "請輸入股票代號")

        self._clear_log_console()
        self.set_task_status("單筆補圖中", busy=True)
        threading.Thread(target=self.run_logic_mode_2, args=(target_accounts, stocks), daemon=True).start()

    def start_mode_3(self):
        self.save_config()
        target_accounts = [acc for acc in state.user_accounts if self.check_vars_revoke.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts:
            return messagebox.showwarning("提示", "請勾選至少一個撤銷帳號！")
        mode = self.revoke_mode_var.get()
        stocks_str = self.revoke_stock_list.get("1.0", tk.END).strip()
        stock_list = re.findall(r'\d+', stocks_str)
        if mode == "all" and stock_list:
            return messagebox.showerror("衝突", "選擇全部撤銷請清空下方代號欄位。")
        if mode == "specific" and not stock_list:
            return messagebox.showerror("錯誤", "請輸入指定股票代號")

        self._clear_log_console()
        self.set_task_status("撤銷執行中", busy=True)
        threading.Thread(target=self.run_logic_mode_3, args=(target_accounts, mode, stock_list), daemon=True).start()

    def run_logic_mode_1(self, target_accounts):
        state.session_results = {}
        state.user_name_map = {}
        start_time = time.time()
        total_items = 0
        log_msg("=== 自動任務開始 ===")
        if not os.path.exists(state.base_path):
            os.makedirs(state.base_path)

        read_voteinfolist(state.voteinfolist)
        for acc in target_accounts:
            uid = acc['id']
            if uid not in state.voteinfolist:
                state.voteinfolist[uid] = {}
            elif isinstance(state.voteinfolist[uid], list):
                state.voteinfolist[uid] = {sid: 0 for sid in state.voteinfolist[uid]}

        maintenance_flag = False

        try:
            if state.driver is None:
                state.driver = get_driver()
        except Exception as e:
            log_msg(f"瀏覽器初始啟動失敗: {e}")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts:
            state.user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                user_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag:
                    break
                if not user_id:
                    continue

                try:
                    state.driver.current_url
                except Exception:
                    log_msg("瀏覽器意外關閉，正在重新啟動...")
                    try:
                        state.driver = get_driver()
                    except Exception:
                        log_msg("重啟失敗，跳過此帳號")
                        continue

                try:
                    log_msg(f"--- 正在處理: {user_id} ---")
                    try:
                        autoLogin(user_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("!!! 系統維護中，暫停任務 !!!")
                        maintenance_flag = True
                        break
                    except LoginTimeoutError:
                        log_msg("登入逾時或憑證卡死，將重啟瀏覽器...")
                        if user_id not in state.session_results:
                            state.session_results[user_id] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}
                        state.session_results[user_id]['fail_vote'].append("登入失敗(逾時/卡死)")
                        force_quit_driver(state.driver)
                        state.driver = None
                        continue

                    pending_dict = state.voteinfolist.get(user_id, {})
                    if pending_dict:
                        log_msg(f"發現上次遺留的截圖任務，共 {len(pending_dict)} 張，優先處理重試...")

                        def _on_pending_done(stock_id, ret_code):
                            nonlocal total_items
                            total_items += 1
                            if ret_code == 0:
                                state.voteinfolist[user_id].pop(stock_id, None)
                            else:
                                state.voteinfolist[user_id][stock_id] = state.voteinfolist[user_id].get(stock_id, 0) + 1
                                if state.voteinfolist[user_id][stock_id] > 1:
                                    log_msg(f"[{stock_id}] 截圖已重試失敗，放棄後續重試，避免鬼打牆。")
                                    state.voteinfolist[user_id].pop(stock_id, None)
                            write_voteinfolist(state.voteinfolist, user_id=user_id)

                        batch_auto_screenshot(user_id, list(pending_dict.keys()), on_item_done=_on_pending_done)

                    if autovote(user_id) != 0:
                        log_msg(f"{user_id} 投票過程有點小問題")

                    current_dict = state.voteinfolist.get(user_id, {})
                    new_items = {k: v for k, v in current_dict.items() if v == 0}

                    if new_items:
                        log_msg(f"開始進行新投票的截圖，共 {len(new_items)} 張...")

                        def _on_new_done(stock_id, ret_code):
                            nonlocal total_items
                            total_items += 1
                            if ret_code == 0:
                                state.voteinfolist[user_id].pop(stock_id, None)
                            else:
                                state.voteinfolist[user_id][stock_id] = state.voteinfolist[user_id].get(stock_id, 0) + 1
                            write_voteinfolist(state.voteinfolist, user_id=user_id)

                        batch_auto_screenshot(user_id, list(new_items.keys()), on_item_done=_on_new_done)
                    elif not pending_dict:
                        log_msg("沒有需要截圖的項目。")

                    logout()

                except Exception as e:
                    log_msg(f"帳號 {user_id} 執行遇到狀況: {e}")
                    force_quit_driver(state.driver)
                    state.driver = None

        finally:
            flush_screenshot_saves()
            force_quit_driver(state.driver)
            state.driver = None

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
        state.session_results = {}
        state.user_name_map = {}
        start_time = time.time()
        total_items = 0

        log_msg(f"=== 開始補圖，共 {len(target_accounts)} 個帳號 ===")
        stock_list = re.findall(r'\d+', stocks_str)
        if not stock_list:
            log_msg("沒有有效的股票代號")
            self.set_task_status("待機就緒", busy=False)
            return

        maintenance_flag = False
        try:
            if state.driver is None:
                state.driver = get_driver()
        except Exception:
            log_msg("瀏覽器啟動失敗")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts:
            state.user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                target_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag:
                    break
                try:
                    state.driver.current_url
                except Exception:
                    log_msg("瀏覽器意外關閉，重啟中...")
                    try:
                        state.driver = get_driver()
                    except Exception:
                        continue

                try:
                    log_msg(f"--- 補圖帳號: {target_id} (使用: {current_login_type}) ---")
                    try:
                        autoLogin(target_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("系統維護中，停止任務")
                        maintenance_flag = True
                        break
                    except LoginTimeoutError:
                        log_msg("登入逾時，將重啟瀏覽器...")
                        state.session_results.setdefault(target_id, {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []})
                        state.session_results[target_id]['fail_vote'].append("登入失敗")
                        force_quit_driver(state.driver)
                        state.driver = None
                        continue

                    def _on_mode2_done(stock_id, ret_code):
                        nonlocal total_items
                        total_items += 1

                    batch_auto_screenshot(target_id, stock_list, on_item_done=_on_mode2_done)

                    logout()
                except Exception as e:
                    log_msg(f"{target_id} 執行失敗: {e}")
                    force_quit_driver(state.driver)
                    state.driver = None
        finally:
            flush_screenshot_saves()
            force_quit_driver(state.driver)
            state.driver = None

        log_msg("=== 補圖任務結束 ===")
        self.after(0, lambda: self._finish_task(start_time, total_items))

    def run_logic_mode_3(self, target_accounts, mode, stock_list):
        state.session_results = {}
        state.user_name_map = {}
        start_time = time.time()

        log_msg(f"=== 開始撤銷任務 ({'全部' if mode=='all' else '指定'})，共 {len(target_accounts)} 個帳號 ===")

        maintenance_flag = False
        try:
            if state.driver is None:
                state.driver = get_driver()
        except Exception:
            log_msg("瀏覽器啟動失敗")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts:
            state.user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                target_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag:
                    break
                try:
                    state.driver.current_url
                except Exception:
                    log_msg("瀏覽器意外關閉，重啟中...")
                    try:
                        state.driver = get_driver()
                    except Exception:
                        continue

                if target_id not in state.session_results:
                    state.session_results[target_id] = {'success': [], 'fail_vote': [], 'fail_screenshot': [], 'success_screenshot': []}

                try:
                    log_msg(f"--- 撤銷帳號: {target_id} (使用: {current_login_type}) ---")
                    try:
                        autoLogin(target_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("系統維護中，停止任務")
                        maintenance_flag = True
                        break
                    except LoginTimeoutError:
                        log_msg("登入逾時，將重啟瀏覽器...")
                        force_quit_driver(state.driver)
                        state.driver = None
                        continue

                    auto_revoke(target_id, mode, stock_list)
                    logout()
                except Exception as e:
                    log_msg(f"{target_id} 執行失敗: {e}")
                    force_quit_driver(state.driver)
                    state.driver = None
        finally:
            force_quit_driver(state.driver)
            state.driver = None

        total_items = sum(len(res.get('success', [])) for res in state.session_results.values())
        log_msg("=== 撤銷任務結束 ===")
        self.after(0, lambda: self._finish_task(start_time, total_items))

    def start_egift_scan(self):
        self.save_config()
        source_vars = self.check_vars_single if self.edition == state.EDITION_LITE else self.check_vars_revoke
        target_accounts = [acc for acc in state.user_accounts if source_vars.get(acc['id'], tk.BooleanVar()).get()]
        if not target_accounts:
            return messagebox.showwarning("提示", "請勾選至少一個帳號！")

        self._clear_log_console()
        self.set_task_status("E-Gift 掃描中", busy=True)
        threading.Thread(target=self.run_logic_egift_scan, args=(target_accounts,), daemon=True).start()

    def run_logic_egift_scan(self, target_accounts):
        state.session_results = {}
        state.user_name_map = {}

        log_msg(f"=== 開始 E-Gift 獨立掃描，共 {len(target_accounts)} 個帳號 ===")
        maintenance_flag = False

        try:
            if state.driver is None:
                state.driver = get_driver()
        except Exception:
            log_msg("瀏覽器啟動失敗")
            self.set_task_status("待機就緒", busy=False)
            return

        for acc in target_accounts:
            state.user_name_map[acc['id']] = acc['name']

        try:
            for acc in target_accounts:
                target_id = acc['id']
                current_login_type = acc['login_type']

                if maintenance_flag:
                    break
                try:
                    state.driver.current_url
                except Exception:
                    log_msg("瀏覽器意外關閉，重啟中...")
                    try:
                        state.driver = get_driver()
                    except Exception:
                        continue

                try:
                    log_msg(f"--- 準備掃描: {target_id} (使用: {current_login_type}) ---")
                    try:
                        autoLogin(target_id, current_login_type)
                    except SystemMaintenanceError:
                        log_msg("系統維護中，停止任務")
                        maintenance_flag = True
                        break
                    except LoginTimeoutError:
                        log_msg("登入逾時，將重啟瀏覽器...")
                        force_quit_driver(state.driver)
                        state.driver = None
                        continue

                    scan_egifts_and_save(target_id)
                    logout()
                except Exception as e:
                    log_msg(f"{target_id} 執行失敗: {e}")
                    force_quit_driver(state.driver)
                    state.driver = None
        finally:
            force_quit_driver(state.driver)
            state.driver = None

        log_msg("=== E-Gift 獨立掃描任務結束 ===")

        def _done_egift():
            self.set_task_status("待機就緒", busy=False)
            messagebox.showinfo("掃描完成", "E-Gift 清單掃描完畢！\n請至程式資料夾查看【E-Gift領取清單.txt】")

        self.after(0, _done_egift)


if __name__ == "__main__":
    edition = state.EDITION_LITE if "--lite" in sys.argv[1:] else state.EDITION_FULL
    app = App(edition=edition)
    app.mainloop()
