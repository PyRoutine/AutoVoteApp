import re
import tkinter as tk
from modules import state
from modules.ui_widgets import (
    F_BODY, F_BOLD, F_TITLE, THEME,
    RoundedBox, create_modern_button,
    _apply_window_icon, _style_window_titlebar, _center_window,
)


def show_disclaimer_dialog(app, force_show=False):
    if state.disclaimer_agreed and not force_show:
        return None

    disclaimer_win = tk.Toplevel(app)
    disclaimer_win.title("免責聲明與使用提示")
    disclaimer_win.configure(bg=THEME["bg"])
    _apply_window_icon(disclaimer_win)
    _style_window_titlebar(disclaimer_win, THEME["header_bg"], THEME["text"])

    sw = app.winfo_screenwidth()
    sh = app.winfo_screenheight()
    applied_disc = False
    if state.disc_window_geom:
        m = re.match(r'^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$', state.disc_window_geom.strip())
        if m:
            gw, gh, gx, gy = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
            if 0 <= gx < sw - 80 and 0 <= gy < sh - 80:
                disclaimer_win.geometry(f"{gw}x{gh}+{gx}+{gy}")
                applied_disc = True
    if not applied_disc:
        _center_window(disclaimer_win, 590, 585, parent=app)

    disclaimer_win.resizable(True, True)
    disclaimer_win.minsize(440, 440)
    disclaimer_win.transient(app)

    def on_disclaimer_close():
        state.disc_window_geom = disclaimer_win.geometry()
        app.save_config()
        disclaimer_win.destroy()

    if not state.disclaimer_agreed:
        disclaimer_win.grab_set()

        def on_force_close():
            state.disc_window_geom = disclaimer_win.geometry()
            app.save_config()
            app.destroy()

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

    if not state.disclaimer_agreed:
        def on_agree():
            state.disclaimer_agreed = True
            on_disclaimer_close()

        create_modern_button(btn_frame, "我已同意並開始使用", on_agree, variant="primary", padx=22, pady=8, font=F_BOLD).pack(fill="x")
    else:
        create_modern_button(btn_frame, "關閉視窗", on_disclaimer_close, variant="secondary", padx=22, pady=7).pack(fill="x")

    return disclaimer_win
