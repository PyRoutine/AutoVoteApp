import tkinter as tk
from tkinter import ttk
from modules import state
from modules.ui_widgets import (
    F_BODY, F_BOLD, F_MONO, F_TITLE, THEME,
    RoundedBox, RoundedPill, ScrollableFrame,
    create_bordered_text, create_card, create_modern_button,
)


def build_main_widgets(
    app,
    current_version,
    config_dir,
    abs_shot_path,
    last_selected_site,
    on_check_updates,
    edition=state.EDITION_FULL,
):
    """建構主視窗頁首、左側分頁與右側即時日誌面板（支援完整版與精簡版）"""
    is_lite = (edition == state.EDITION_LITE)
    edition_cfg = state.get_edition_config(edition)
    # ==========================================
    # 🌟 頂部 Header Bar
    # ==========================================
    header = tk.Frame(app, bg=THEME["header_bg"], padx=16, pady=10)
    header.pack(fill="x")
    tk.Frame(app, bg=THEME["card_border"], height=1).pack(fill="x")

    header_left = tk.Frame(header, bg=THEME["header_bg"])
    header_left.pack(side="left", fill="y")

    brand_badge = RoundedPill(
        header_left,
        text="e",
        radius=10,
        outer_bg=THEME["header_bg"],
        fill=THEME["primary"],
        fg="#FFFFFF",
        font=F_TITLE,
        padx=10,
        pady=3,
    )
    brand_badge.pack(side="left", padx=(0, 10))

    title_stack = tk.Frame(header_left, bg=THEME["header_bg"])
    title_stack.pack(side="left")

    title_row = tk.Frame(title_stack, bg=THEME["header_bg"])
    title_row.pack(anchor="w")

    tk.Label(
        title_row,
        text=edition_cfg["title"],
        font=F_TITLE,
        bg=THEME["header_bg"],
        fg=THEME["text"],
    ).pack(side="left")

    RoundedPill(
        title_row,
        text=f"v{current_version}",
        radius=8,
        outer_bg=THEME["header_bg"],
        fill=THEME["primary_soft"],
        border=THEME["primary_soft_border"],
        fg=THEME["primary"],
        font=F_BOLD,
        padx=8,
        pady=1,
    ).pack(side="left", padx=(8, 0))

    app.beta_badge_pill = RoundedPill(
        title_row,
        text="開發版",
        radius=8,
        outer_bg=THEME["header_bg"],
        fill="#FEF3C7",
        border="#F59E0B",
        fg="#B45309",
        font=F_BOLD,
        padx=8,
        pady=1,
    )
    if state.is_beta_mode(current_version):
        app.beta_badge_pill.pack(side="left", padx=(6, 0))

    tk.Label(
        title_stack,
        text=edition_cfg["subtitle"],
        font=F_BODY,
        bg=THEME["header_bg"],
        fg=THEME["text_muted"],
    ).pack(anchor="w")

    header_right = tk.Frame(header, bg=THEME["header_bg"])
    header_right.pack(side="right", fill="y")

    app.status_badge_box = RoundedBox(
        header_right,
        radius=9,
        outer_bg=THEME["header_bg"],
        fill=THEME["success_soft"],
        border=THEME["success_border"],
        pad_x=10,
        pad_y=4,
    )
    app.status_badge_box.pack(side="left", padx=(0, 8))
    app.status_badge_dot = tk.Frame(app.status_badge_box.inner, bg=THEME["success"], width=8, height=8)
    app.status_badge_dot.pack(side="left", padx=(0, 6))
    app.status_badge_lbl = tk.Label(
        app.status_badge_box.inner,
        text="待機就緒",
        font=F_BOLD,
        bg=THEME["success_soft"],
        fg=THEME["success"],
    )
    app.status_badge_lbl.pack(side="left")

    create_modern_button(
        header_right,
        "截圖資料夾",
        app.open_screenshots_folder,
        variant="secondary",
        padx=11,
        pady=5,
        font=F_BODY,
        radius=8,
        outer_bg=THEME["header_bg"],
    ).pack(side="left", padx=(0, 6))

    create_modern_button(
        header_right,
        "檢查更新",
        on_check_updates,
        variant="secondary",
        padx=11,
        pady=5,
        font=F_BODY,
        radius=8,
        outer_bg=THEME["header_bg"],
    ).pack(side="left")

    # ==========================================
    # 🌟 主容器 & 左右分隔面板
    # ==========================================
    main_container = tk.Frame(app, bg=THEME["bg"], padx=12, pady=10)
    main_container.pack(fill="both", expand=True)

    app.pane = ttk.PanedWindow(main_container, orient=tk.HORIZONTAL)
    app.pane.pack(fill="both", expand=True)

    left_frame = tk.Frame(app.pane, bg=THEME["bg"])
    right_frame = tk.Frame(app.pane, bg=THEME["bg"])

    app.pane.add(left_frame, weight=51)
    app.pane.add(right_frame, weight=49)

    # ==========================================
    # 🌟 左側：懸浮圓角膠囊分頁列 + 可捲動圓角卡片頁
    # ==========================================
    tab_track = RoundedBox(
        left_frame,
        radius=12,
        outer_bg=THEME["bg"],
        fill=THEME["tab_track"],
        border="#CCDDF2",
        pad_x=6,
        pad_y=5,
    )
    tab_track.pack(fill="x", pady=(0, 6))
    tab_bar = tab_track.inner

    tab_content_host = tk.Frame(left_frame, bg=THEME["bg"])
    tab_content_host.pack(fill="both", expand=True)

    if is_lite:
        tab_specs = [
            ("lite_main", "補圖與 E-Gift"),
            ("settings", "設定"),
            ("info", "系統資訊"),
            ("sites", "網址管理"),
        ]
    else:
        tab_specs = [
            ("auto", "自動任務"),
            ("revoke", "撤銷與 E-Gift"),
            ("settings", "設定"),
            ("info", "系統資訊"),
            ("sites", "網址管理"),
        ]
    app._tab_pages = {}
    app._tab_pills = {}
    app._tab_labels = {}
    app._active_tab_key = None

    def select_tab(target_key):
        if app._active_tab_key == target_key:
            return
        for key, page in app._tab_pages.items():
            pill = app._tab_pills[key]
            lbl = app._tab_labels[key]
            if key == target_key:
                page.pack(fill="both", expand=True)
                pill.set_colors(fill="#FFFFFF", border=THEME["tab_active_border"])
                lbl.configure(fg=THEME["primary"], font=F_BOLD, bg="#FFFFFF")
                page.after(10, page._sync_scroll)
            else:
                page.pack_forget()
                pill.set_colors(fill=THEME["tab_track"], border=None)
                lbl.configure(fg=THEME["text_sec"], font=F_BODY, bg=THEME["tab_track"])
        app._active_tab_key = target_key
    app._select_tab = select_tab

    for key, label in tab_specs:
        pill = RoundedBox(
            tab_bar,
            radius=9,
            outer_bg=THEME["tab_track"],
            fill=THEME["tab_track"],
            border=None,
            pad_x=11,
            pad_y=5,
        )
        pill.pack(side="left", padx=(0, 4))

        lbl = tk.Label(
            pill.inner,
            text=label,
            font=F_BODY,
            bg=THEME["tab_track"],
            fg=THEME["text_sec"],
            cursor="hand2",
        )
        lbl.pack()

        def _bind_tab_events(widget, k=key, p=pill, lb=lbl):
            widget.bind("<Button-1>", lambda e: select_tab(k))
            widget.bind("<Enter>", lambda e: (p.set_colors(fill=THEME["tab_hover"]), lb.configure(bg=THEME["tab_hover"])) if app._active_tab_key != k else None)
            widget.bind("<Leave>", lambda e: (p.set_colors(fill=THEME["tab_track"]), lb.configure(bg=THEME["tab_track"])) if app._active_tab_key != k else None)

        for w in (pill, pill.inner, lbl):
            w.configure(cursor="hand2")
            _bind_tab_events(w)

        page = ScrollableFrame(tab_content_host, bg=THEME["bg"], padx=2, pady=3)
        app._tab_pages[key] = page
        app._tab_pills[key] = pill
        app._tab_labels[key] = lbl

    tab1 = app._tab_pages["lite_main"].inner if is_lite else app._tab_pages["auto"].inner
    tab2 = None if is_lite else app._tab_pages["revoke"].inner
    tab3 = app._tab_pages["settings"].inner
    tab4 = app._tab_pages["info"].inner
    tab5 = app._tab_pages["sites"].inner

    # ==========================================
    # 🌟 右側：圓角純白日誌面板
    # ==========================================
    right_content = tk.Frame(right_frame, bg=THEME["bg"], padx=6)
    right_content.pack(fill="both", expand=True)

    app.frame_log = RoundedBox(
        right_content,
        radius=14,
        outer_bg=THEME["bg"],
        fill=THEME["console_bg"],
        border=THEME["console_border"],
        pad_x=9,
        pad_y=9,
    )
    app.frame_log.pack(fill="both", expand=True)
    console_card = app.frame_log.inner

    console_head_box = RoundedBox(
        console_card,
        radius=10,
        outer_bg=THEME["console_bg"],
        fill=THEME["console_header"],
        border=THEME["console_header_border"],
        pad_x=10,
        pad_y=5,
    )
    console_head_box.pack(fill="x", pady=(0, 6))
    console_head = console_head_box.inner

    tk.Frame(console_head, bg=THEME["primary"], width=8, height=8).pack(side="left", padx=(0, 8))
    tk.Label(console_head, text="執行狀態與即時日誌", font=F_BOLD, bg=THEME["console_header"], fg=THEME["text"]).pack(side="left")

    console_btns = tk.Frame(console_head, bg=THEME["console_header"])
    console_btns.pack(side="right")
    create_modern_button(console_btns, "複製", app._copy_log_console, variant="ghost_light", padx=9, pady=2, font=F_BODY, radius=7, outer_bg=THEME["console_header"]).pack(side="left", padx=(0, 5))
    create_modern_button(console_btns, "清空", app._clear_log_console, variant="ghost_light", padx=9, pady=2, font=F_BODY, radius=7, outer_bg=THEME["console_header"]).pack(side="left")

    console_body = tk.Frame(console_card, bg=THEME["console_bg"], padx=2, pady=2)
    console_body.pack(fill="both", expand=True)

    log_scroll = ttk.Scrollbar(console_body, orient="vertical", style="Console.Vertical.TScrollbar")
    app.log_text = tk.Text(
        console_body,
        width=53,
        state='disabled',
        font=F_MONO,
        bg=THEME["console_bg"],
        fg=THEME["console_fg"],
        insertbackground=THEME["console_fg"],
        selectbackground=THEME["select_bg"],
        selectforeground=THEME["select_fg"],
        relief="flat",
        bd=0,
        padx=6,
        pady=4,
        wrap="char",
        yscrollcommand=log_scroll.set,
    )
    log_scroll.config(command=app.log_text.yview)
    log_scroll.pack(side="right", fill="y")
    app.log_text.pack(side="left", fill="both", expand=True)

    app.log_text.tag_configure("time", foreground="#64748B")
    app.log_text.tag_configure("info", foreground="#1E293B")
    app.log_text.tag_configure("section", foreground="#1D4ED8")
    app.log_text.tag_configure("success", foreground="#047857")
    app.log_text.tag_configure("warn", foreground="#B45309")
    app.log_text.tag_configure("error", foreground="#DC2626")
    app.log_text.tag_configure("stdout", foreground="#1E293B")
    app.log_text.tag_configure("stderr", foreground="#DC2626")

    # ==========================================
    # === Tab 1: 自動任務（完整版） / 補圖與 E-Gift（精簡版） ===
    # ==========================================
    app.check_vars_auto = {}
    app.check_vars_single = {}
    app.check_vars_revoke = {}
    app.auto_scroll_frame = None
    app.single_scroll_frame = None
    app.revoke_scroll_frame = None

    if not is_lite:
        card_auto, auto_badge = create_card(
            tab1,
            "自動化小幫手",
            subtitle="勾選要處理的帳號，程式會自動完成投票與截圖存檔。",
            accent=THEME["primary"],
            right_text="已選 0 / 0 位",
            pady=(0, 7),
            pad_y_inner=8,
        )
        list_container1 = tk.Frame(card_auto, bg=THEME["card_bg"])
        list_container1.pack(fill="x", pady=(0, 8))
        app.auto_scroll_frame = app.build_user_checklist(list_container1, app.check_vars_auto, count_label=auto_badge)

        create_modern_button(
            card_auto,
            "啟動自動投票與截圖",
            app.start_mode_1,
            variant="primary",
            pady=6,
            font=F_BOLD,
        ).pack(fill="x")

    single_subtitle = (
        "勾選補圖帳號並輸入股票代號（支援直接貼上 Excel 欄位或逗號區隔；下方 E-Gift 掃描亦共用此帳號勾選）。"
        if is_lite
        else "勾選補圖帳號並輸入股票代號（支援直接貼上 Excel 欄位或逗號區隔）。"
    )
    card_single, single_badge = create_card(
        tab1,
        "單筆補圖工具",
        subtitle=single_subtitle,
        accent=THEME["primary"] if is_lite else THEME["dark"],
        right_text="已選 0 / 0 位",
        pady=(0, 7),
        pad_y_inner=8,
    )
    list_container2 = tk.Frame(card_single, bg=THEME["card_bg"])
    list_container2.pack(fill="x", pady=(0, 6))
    app.single_scroll_frame = app.build_user_checklist(list_container2, app.check_vars_single, count_label=single_badge)

    grid_frame = tk.Frame(card_single, bg=THEME["card_bg"])
    grid_frame.pack(fill="x", pady=(0, 8))

    tk.Label(
        grid_frame,
        text="股票代號清單",
        font=F_BOLD,
        bg=THEME["card_bg"],
        fg=THEME["text_sec"],
        anchor="w",
    ).pack(fill="x", pady=(0, 3))

    border1, text_inner1, app.stock_list_entry = create_bordered_text(grid_frame, height=2, width=20)
    border1.pack(fill="x")
    scrollbar1 = ttk.Scrollbar(text_inner1, orient="vertical", command=app.stock_list_entry.yview, style="Modern.Vertical.TScrollbar")
    app.stock_list_entry.configure(yscrollcommand=scrollbar1.set)

    def auto_hide_scrollbar1(event=None):
        if float(app.stock_list_entry.index('end-1c').split('.')[0]) > 2:
            scrollbar1.pack(side="right", fill="y")
        else:
            scrollbar1.pack_forget()
    app.stock_list_entry.bind('<KeyRelease>', auto_hide_scrollbar1)

    create_modern_button(
        card_single,
        "執行單筆補圖",
        app.start_mode_2,
        variant="primary" if is_lite else "dark",
        pady=6,
        font=F_BOLD,
    ).pack(fill="x")

    if is_lite:
        card_egift_lite, _ = create_card(
            tab1,
            "E-Gift 全面掃描工具",
            subtitle="掃描上方勾選帳號的 E-Gift 資格清單，並合併產出 E-Gift領取清單.txt。",
            accent=THEME["success"],
            pady=(0, 7),
            pad_y_inner=8,
        )
        create_modern_button(
            card_egift_lite,
            "執行 E-Gift 掃描",
            app.start_egift_scan,
            variant="success",
            pady=6,
            font=F_BOLD,
        ).pack(fill="x")

    card_post, _ = create_card(
        tab1,
        "任務完成後動作",
        accent="#0284C7",
        pady=(0, 2),
        pad_y_inner=8,
    )
    browser_row = tk.Frame(card_post, bg=THEME["card_bg"])
    browser_row.pack(fill="x", pady=(0, 6))
    tk.Label(browser_row, text="使用瀏覽器：", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(side="left", padx=(0, 10))
    ttk.Radiobutton(browser_row, text="Edge", variable=app.browser_choice_var, value="Edge", style="Modern.TRadiobutton").pack(side="left", padx=(0, 16))
    ttk.Radiobutton(browser_row, text="Chrome", variable=app.browser_choice_var, value="Chrome", style="Modern.TRadiobutton").pack(side="left")

    site_box = RoundedBox(
        card_post,
        radius=10,
        outer_bg=THEME["card_bg"],
        fill=THEME["primary_soft"],
        border=THEME["primary_soft_border"],
        pad_x=10,
        pad_y=6,
    )
    site_box.pack(fill="x")
    combo_row_frame = site_box.inner

    tk.Label(
        combo_row_frame,
        text="任務完畢後開啟",
        bg=THEME["primary_soft"],
        font=F_BOLD,
        fg=THEME["primary"],
    ).pack(side="left", padx=(0, 10))

    app.selected_site = tk.StringVar(value=last_selected_site)
    app.site_combo = ttk.Combobox(combo_row_frame, textvariable=app.selected_site, state="readonly", width=18, style="Modern.TCombobox")
    app.site_combo.pack(side="left", fill="x", expand=True)

    # ==========================================
    # === Tab 2: 撤銷與 E-Gift（僅完整版） ===
    # ==========================================
    if not is_lite:
        card_revoke, revoke_badge = create_card(
            tab2,
            "撤銷投票小幫手",
            subtitle="勾選要撤銷的帳號（下方 E-Gift 掃描亦共用此帳號勾選）。",
            accent=THEME["danger"],
            right_text="已選 0 / 0 位",
        )
        list_container3 = tk.Frame(card_revoke, bg=THEME["card_bg"])
        list_container3.pack(fill="x", pady=(0, 8))
        app.revoke_scroll_frame = app.build_user_checklist(list_container3, app.check_vars_revoke, count_label=revoke_badge)

        mode_row = tk.Frame(card_revoke, bg=THEME["card_bg"])
        mode_row.pack(fill="x", pady=(0, 8))
        tk.Label(mode_row, text="撤銷模式：", font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(mode_row, text="指定代號", variable=app.revoke_mode_var, value="specific", style="Modern.TRadiobutton").pack(side="left", padx=(0, 16))
        ttk.Radiobutton(mode_row, text="全部撤銷", variable=app.revoke_mode_var, value="all", style="Modern.TRadiobutton").pack(side="left")

        tk.Label(card_revoke, text="指定股票代號（全部撤銷免填）", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"], anchor="w").pack(fill="x", pady=(0, 4))
        border_r, r_text_inner, app.revoke_stock_list = create_bordered_text(card_revoke, height=4, width=20)
        border_r.pack(fill="x", pady=(0, 10))
        r_scroll = ttk.Scrollbar(r_text_inner, orient="vertical", command=app.revoke_stock_list.yview, style="Modern.Vertical.TScrollbar")
        app.revoke_stock_list.configure(yscrollcommand=r_scroll.set)

        def auto_hide_scrollbar_r(event=None):
            if float(app.revoke_stock_list.index('end-1c').split('.')[0]) > 4:
                r_scroll.pack(side="right", fill="y")
            else:
                r_scroll.pack_forget()
        app.revoke_stock_list.bind('<KeyRelease>', auto_hide_scrollbar_r)

        create_modern_button(
            card_revoke,
            "執行撤銷投票",
            app.start_mode_3,
            variant="danger",
            pady=7,
            font=F_BOLD,
        ).pack(fill="x")

        card_egift, _ = create_card(
            tab2,
            "E-Gift 全面掃描工具",
            subtitle="掃描上方勾選帳號的 E-Gift 資格清單，並合併產出 E-Gift領取清單.txt。",
            accent=THEME["success"],
            pady=(0, 4),
        )
        create_modern_button(
            card_egift,
            "執行 E-Gift 掃描",
            app.start_egift_scan,
            variant="success",
            pady=7,
            font=F_BOLD,
        ).pack(fill="x")

    # ==========================================
    # === Tab 3: 設定 ===
    # ==========================================
    card_acc, _ = create_card(
        tab3,
        "帳號明細管理",
        subtitle="新增、修改或透過 Excel 批次匯入股東帳號（資料經本機硬體金鑰加密）。",
        accent=THEME["primary"],
    )

    add_frame = tk.Frame(card_acc, bg=THEME["card_bg"])
    add_frame.pack(fill="x", pady=(0, 8))

    tk.Label(add_frame, text="姓名", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"]).grid(row=0, column=0, padx=(0, 6), pady=4, sticky="e")
    app.entry_uname = ttk.Entry(add_frame, width=12, style="Modern.TEntry")
    app.entry_uname.grid(row=0, column=1, padx=(0, 10), pady=4, sticky="we")

    tk.Label(add_frame, text="身分證", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"]).grid(row=0, column=2, padx=(0, 6), pady=4, sticky="e")
    app.entry_uid = ttk.Entry(add_frame, width=15, style="Modern.TEntry")
    app.entry_uid.grid(row=0, column=3, pady=4, sticky="we")

    tk.Label(add_frame, text="憑證", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"]).grid(row=1, column=0, padx=(0, 6), pady=4, sticky="e")
    login_types = ["券商網路下單憑證", "自然人憑證", "行動自然人憑證"]
    app.combo_ulogin = ttk.Combobox(add_frame, values=login_types, state="readonly", width=18, style="Modern.TCombobox")
    app.combo_ulogin.set("券商網路下單憑證")
    app.combo_ulogin.grid(row=1, column=1, columnspan=2, padx=(0, 10), pady=4, sticky="we")

    create_modern_button(add_frame, "儲存帳號", app.add_or_update_user, variant="primary", padx=12, pady=5, radius=8).grid(row=1, column=3, pady=4, sticky="we")

    add_frame.columnconfigure(1, weight=1)
    add_frame.columnconfigure(3, weight=1)

    tree_border = tk.Frame(card_acc, bg=THEME["card_border"], padx=1, pady=1)
    tree_border.pack(fill="x", pady=(2, 6))
    tree_frame = tk.Frame(tree_border, bg=THEME["card_bg"])
    tree_frame.pack(fill="both", expand=True)

    cols = ("name", "id", "login")
    app.user_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=4, style="Modern.Treeview")
    app.user_tree.heading("name", text="姓名", anchor="w")
    app.user_tree.heading("id", text="身分證", anchor="w")
    app.user_tree.heading("login", text="登入方式", anchor="w")
    app.user_tree.column("name", width=75, minwidth=60)
    app.user_tree.column("id", width=110, minwidth=90)
    app.user_tree.column("login", width=135, minwidth=110)
    app.user_tree.tag_configure("even", background=THEME["card_bg"])
    app.user_tree.tag_configure("odd", background=THEME["zebra"])

    def _on_tree_double_click(event):
        sel = app.user_tree.selection()
        if not sel:
            return
        vals = app.user_tree.item(sel[0]).get("values", [])
        if len(vals) >= 3:
            app.entry_uname.delete(0, tk.END)
            app.entry_uname.insert(0, str(vals[0]))
            app.entry_uid.delete(0, tk.END)
            app.entry_uid.insert(0, str(vals[1]))
            app.combo_ulogin.set(str(vals[2]))

    app.user_tree.bind("<Double-1>", _on_tree_double_click)

    tree_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=app.user_tree.yview, style="Modern.Vertical.TScrollbar")
    app.user_tree.configure(yscrollcommand=tree_scroll.set)
    app.user_tree.pack(side="left", fill="x", expand=True)

    original_refresh = app.refresh_user_lists
    def wrapped_refresh():
        original_refresh()
        if len(app.user_tree.get_children()) > 4:
            tree_scroll.pack(side="right", fill="y")
        else:
            tree_scroll.pack_forget()
    app.refresh_user_lists = wrapped_refresh

    acc_footer = tk.Frame(card_acc, bg=THEME["card_bg"])
    acc_footer.pack(fill="x", pady=(2, 0))
    tk.Label(acc_footer, text="雙擊列表列可帶入上方修改", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_muted"]).pack(side="left")

    btn_action_frame = tk.Frame(acc_footer, bg=THEME["card_bg"])
    btn_action_frame.pack(side="right")
    create_modern_button(btn_action_frame, "產生匯入範本", app.generate_excel_template, variant="secondary", padx=9, pady=4, font=F_BODY, radius=8).pack(side="left", padx=(0, 5))
    create_modern_button(btn_action_frame, "從 EXCEL 匯入", app.import_from_excel, variant="primary_soft", padx=9, pady=4, font=F_BOLD, radius=8).pack(side="left", padx=(0, 5))
    create_modern_button(btn_action_frame, "刪除選取帳號", app.delete_selected_user, variant="danger_soft", padx=9, pady=4, font=F_BOLD, radius=8).pack(side="left")

    card_pref, _ = create_card(
        tab3,
        "速率與偏好設定",
        accent=THEME["dark"],
    )

    spd_row = tk.Frame(card_pref, bg=THEME["card_bg"])
    spd_row.pack(fill="x", pady=(0, 8))

    def _build_stepper(parent, label_text, var):
        box = tk.Frame(parent, bg=THEME["card_bg"])
        box.pack(side="left", padx=(0, 18))
        tk.Label(box, text=label_text, font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(side="left", padx=(0, 6))
        create_modern_button(box, "-", lambda v=var: app._adj_val(v, -0.1), variant="secondary", padx=8, pady=2, font=F_BOLD, radius=7).pack(side="left")
        ttk.Entry(box, textvariable=var, width=5, justify="center", style="Modern.TEntry").pack(side="left", padx=3)
        create_modern_button(box, "+", lambda v=var: app._adj_val(v, 0.1), variant="secondary", padx=7, pady=2, font=F_BOLD, radius=7).pack(side="left")

    if not is_lite:
        _build_stepper(spd_row, "投票速度", app.vote_speed_var)
    _build_stepper(spd_row, "截圖速度", app.shot_speed_var)
    tk.Label(spd_row, text="(越小越快)", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_muted"]).pack(side="left")

    worker_frame = tk.Frame(card_pref, bg=THEME["card_bg"])
    worker_frame.pack(fill="x", pady=(2, 6))
    tk.Label(worker_frame, text="多帳號並行數：", font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(anchor="w", pady=(0, 2))
    rw_wrap = tk.Frame(worker_frame, bg=THEME["card_bg"])
    rw_wrap.pack(fill="x")
    ttk.Radiobutton(rw_wrap, text="1 (序列穩定)", variable=app.parallel_workers_var, value=1, style="Modern.TRadiobutton").pack(side="left", padx=(4, 12))
    ttk.Radiobutton(rw_wrap, text="2 (建議並行)", variable=app.parallel_workers_var, value=2, style="Modern.TRadiobutton").pack(side="left", padx=(0, 12))
    ttk.Radiobutton(rw_wrap, text="3 (高速)", variable=app.parallel_workers_var, value=3, style="Modern.TRadiobutton").pack(side="left")
    tk.Label(
        worker_frame,
        text="※ 建議設 2 以降低網站限流風險；登入與憑證簽章自動排隊，撤銷模式固定單執行緒。",
        font=F_BODY,
        bg=THEME["card_bg"],
        fg=THEME["text_muted"],
        anchor="w",
        justify="left",
        wraplength=420,
    ).pack(fill="x", pady=(2, 0))

    file_frame = tk.Frame(card_pref, bg=THEME["card_bg"])
    file_frame.pack(fill="x", pady=(2, 6))
    tk.Label(file_frame, text="截圖存檔方式：", font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(anchor="w", pady=(0, 2))
    r1_wrap = tk.Frame(file_frame, bg=THEME["card_bg"])
    r1_wrap.pack(fill="x")
    ttk.Radiobutton(r1_wrap, text="各帳號獨立資料夾", variable=app.screenshot_mode_var, value=1, style="Modern.TRadiobutton").pack(side="left", padx=(4, 14))
    ttk.Radiobutton(r1_wrap, text="放一起(檔名含使用者名稱)", variable=app.screenshot_mode_var, value=2, style="Modern.TRadiobutton").pack(side="left")

    name_frame = tk.Frame(card_pref, bg=THEME["card_bg"])
    name_frame.pack(fill="x", pady=(2, 6))
    tk.Label(name_frame, text="使用者名稱來源：", font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(anchor="w", pady=(0, 2))
    r2_wrap = tk.Frame(name_frame, bg=THEME["card_bg"])
    r2_wrap.pack(fill="x")
    ttk.Radiobutton(r2_wrap, text="程式自訂名稱", variable=app.name_source_mode_var, value=1, style="Modern.TRadiobutton").pack(side="left", padx=(4, 14))
    ttk.Radiobutton(r2_wrap, text="網頁實際戶名", variable=app.name_source_mode_var, value=2, style="Modern.TRadiobutton").pack(side="left")

    if not is_lite:
        draw_box = RoundedBox(
            card_pref,
            radius=10,
            outer_bg=THEME["card_bg"],
            fill=THEME["subtle_bg"],
            border=THEME["card_border"],
            pad_x=9,
            pad_y=5,
        )
        draw_box.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            draw_box.inner,
            text="遇到抽獎頁面時，暫停 5 分鐘讓我手動參加抽獎",
            variable=app.join_draw_var,
            bg=THEME["subtle_bg"],
            activebackground=THEME["subtle_bg"],
            fg=THEME["text"],
            selectcolor=THEME["card_bg"],
            font=F_BODY,
            relief="flat",
            bd=0,
            highlightthickness=0,
            wraplength=420,
            cursor="hand2",
        ).pack(anchor="w")

    setting_actions = tk.Frame(tab3, bg=THEME["bg"])
    setting_actions.pack(fill="x", pady=(0, 4))
    create_modern_button(
        setting_actions,
        "儲存全部設定 (含加密)",
        app.save_config,
        variant="primary",
        pady=7,
        font=F_BOLD,
        outer_bg=THEME["bg"],
    ).pack(side="left", fill="x", expand=True, padx=(0, 8))
    create_modern_button(
        setting_actions,
        "檢查程式更新",
        on_check_updates,
        variant="secondary",
        padx=14,
        pady=7,
        outer_bg=THEME["bg"],
    ).pack(side="left")

    # ==========================================
    # === Tab 4: 系統資訊 ===
    # ==========================================
    card_paths, _ = create_card(
        tab4,
        "資料夾路徑",
        subtitle="可點擊右側按鈕一鍵複製路徑或直接開啟檔案總管。",
        accent=THEME["primary"],
    )

    tk.Label(card_paths, text="設定檔記憶位置", font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(anchor="w", pady=(0, 3))
    conf_row = tk.Frame(card_paths, bg=THEME["card_bg"])
    conf_row.pack(fill="x", pady=(0, 10))
    path_entry_conf = ttk.Entry(conf_row, style="Modern.TEntry")
    path_entry_conf.insert(0, config_dir)
    path_entry_conf.configure(state="readonly")
    path_entry_conf.pack(side="left", fill="x", expand=True, padx=(0, 6))
    create_modern_button(conf_row, "複製", lambda: app._copy_to_clipboard(config_dir, "已複製設定檔路徑"), variant="secondary", padx=10, pady=4, font=F_BODY, radius=8).pack(side="left", padx=(0, 4))
    create_modern_button(conf_row, "開啟", lambda: app._open_path_in_explorer(config_dir), variant="primary_soft", padx=10, pady=4, font=F_BOLD, radius=8).pack(side="left")

    tk.Label(card_paths, text="截圖存檔位置", font=F_BOLD, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(anchor="w", pady=(0, 3))
    shot_row = tk.Frame(card_paths, bg=THEME["card_bg"])
    shot_row.pack(fill="x")
    path_entry_shot = ttk.Entry(shot_row, style="Modern.TEntry")
    path_entry_shot.insert(0, abs_shot_path)
    path_entry_shot.configure(state="readonly")
    path_entry_shot.pack(side="left", fill="x", expand=True, padx=(0, 6))
    create_modern_button(shot_row, "複製", lambda: app._copy_to_clipboard(abs_shot_path, "已複製截圖存檔路徑"), variant="secondary", padx=10, pady=4, font=F_BODY, radius=8).pack(side="left", padx=(0, 4))
    create_modern_button(shot_row, "開啟", lambda: app._open_path_in_explorer(abs_shot_path), variant="primary_soft", padx=10, pady=4, font=F_BOLD, radius=8).pack(side="left")

    card_channel, _ = create_card(
        tab4,
        "更新頻道與開發版模式",
        subtitle="預設使用穩定正式版；若要搶先測試新功能或驗證效能優化，可切換至開發版頻道。",
        accent="#D97706",
        right_text="開發版" if state.is_beta_mode(current_version) else "正式版",
    )
    beta_box = RoundedBox(
        card_channel,
        radius=10,
        outer_bg=THEME["card_bg"],
        fill=THEME["subtle_bg"],
        border=THEME["card_border"],
        pad_x=10,
        pad_y=7,
    )
    beta_box.pack(fill="x", pady=(0, 8))
    tk.Checkbutton(
        beta_box.inner,
        text="啟用開發版模式（接收 Beta 測試版更新，待正式版發布後自動無縫升級）",
        variable=app.beta_channel_var,
        command=app.on_toggle_beta_channel,
        bg=THEME["subtle_bg"],
        activebackground=THEME["subtle_bg"],
        fg=THEME["text"],
        selectcolor=THEME["card_bg"],
        font=F_BOLD,
        relief="flat",
        bd=0,
        highlightthickness=0,
        wraplength=420,
        justify="left",
        cursor="hand2",
    ).pack(anchor="w")

    ch_note = (
        f"目前執行版本：v{current_version}"
        + ("（開發測試版）" if state.is_beta_version(current_version) else "（正式版）")
        + "。一般使用者建議維持關閉，僅在測試階段開啟。"
    )
    tk.Label(
        card_channel,
        text=ch_note,
        font=F_BODY,
        bg=THEME["card_bg"],
        fg=THEME["text_sec"],
        justify="left",
        anchor="w",
        wraplength=440,
    ).pack(fill="x", pady=(0, 8))
    create_modern_button(
        card_channel,
        "依目前頻道檢查更新",
        on_check_updates,
        variant="secondary",
        pady=6,
    ).pack(fill="x")

    card_disc, _ = create_card(
        tab4,
        "授權與安全聲明",
        accent=THEME["success"],
        right_text=f"v{current_version}",
        pady=(0, 4),
    )
    tk.Label(
        card_disc,
        text="本程式僅供個人輔助使用，所有自動化操作與憑證驗證皆在本地端執行，無任何個資或帳密上傳行為。\n第一次啟動時已確認授權，您可隨時點擊下方按鈕重新閱讀完整聲明。",
        font=F_BODY,
        bg=THEME["card_bg"],
        fg=THEME["text_sec"],
        justify="left",
        anchor="w",
        wraplength=440,
    ).pack(fill="x", pady=(0, 10))
    create_modern_button(
        card_disc,
        "重新閱讀免責聲明",
        lambda: app.show_disclaimer(force_show=True),
        variant="secondary",
        pady=7,
    ).pack(fill="x")

    # ==========================================
    # === Tab 5: 網址管理 (含隱藏版 5205 功能) ===
    # ==========================================
    main_tab_name = "補圖與 E-Gift" if is_lite else "自動任務"
    card_add_site, _ = create_card(
        tab5,
        "新增完成後開啟的網站 (EX：零股寶)",
        subtitle=f"設定好網址後，可在「{main_tab_name}」頁面的「任務完成後動作」選取開啟。",
        accent=THEME["primary"],
    )

    grid_url = tk.Frame(card_add_site, bg=THEME["card_bg"])
    grid_url.pack(fill="x", pady=(0, 10))

    tk.Label(grid_url, text="自訂名稱：", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"]).grid(row=0, column=0, padx=(0, 8), pady=5, sticky="w")
    app.name_var = tk.StringVar()
    app.name_var.trace_add("write", app.on_manage_name_change)
    app.entry_name = ttk.Entry(grid_url, textvariable=app.name_var, style="Modern.TEntry")
    app.entry_name.grid(row=0, column=1, pady=5, sticky="ew")

    app.label_url = tk.Label(grid_url, text="網址 (URL)：", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"])
    app.label_url.grid(row=1, column=0, padx=(0, 8), pady=5, sticky="w")
    app.entry_url = ttk.Entry(grid_url, style="Modern.TEntry")
    app.entry_url.grid(row=1, column=1, pady=5, sticky="ew")

    # 5205 隱藏帳號密碼框 (預設隱藏)
    app.label_5205_email = tk.Label(grid_url, text="5205 登入帳號：", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"])
    app.entry_5205_email = ttk.Entry(grid_url, style="Modern.TEntry")
    app.label_5205_pass = tk.Label(grid_url, text="5205 登入密碼：", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"])
    app.entry_5205_pass = ttk.Entry(grid_url, show="*", style="Modern.TEntry")

    grid_url.columnconfigure(1, weight=1)

    create_modern_button(card_add_site, "儲存 / 新增網站", app.add_site, variant="primary", pady=7, font=F_BOLD).pack(fill="x")

    card_del_site, _ = create_card(
        tab5,
        "刪除已儲存的網站",
        accent=THEME["danger"],
    )
    del_inner = tk.Frame(card_del_site, bg=THEME["card_bg"])
    del_inner.pack(fill="x")
    tk.Label(del_inner, text="選擇要刪除：", font=F_BODY, bg=THEME["card_bg"], fg=THEME["text_sec"]).pack(side="left", padx=(0, 8))
    app.manage_selected_site = tk.StringVar()
    app.manage_site_combo = ttk.Combobox(del_inner, textvariable=app.manage_selected_site, state="readonly", width=18, style="Modern.TCombobox")
    app.manage_site_combo.pack(side="left", fill="x", expand=True, padx=(0, 8))
    create_modern_button(del_inner, "刪除", app.delete_site, variant="danger", padx=14, pady=5, radius=8).pack(side="left")

    tip_box = RoundedBox(
        tab5,
        radius=12,
        outer_bg=THEME["bg"],
        fill=THEME["primary_soft"],
        border=THEME["primary_soft_border"],
        pad_x=12,
        pad_y=9,
    )
    tip_box.pack(fill="x")
    tk.Label(
        tip_box.inner,
        text=f"提示：設定好的網址可以在「{main_tab_name}」分頁底下的「任務完成後動作」區塊中挑選開啟。",
        font=F_BODY,
        bg=THEME["primary_soft"],
        fg=THEME["primary"],
        justify="left",
        anchor="w",
        wraplength=420,
    ).pack(fill="x")

    # === 初始化排版 ===
    select_tab("lite_main" if is_lite else "auto")
    app.update_site_list()
    app.refresh_user_lists()
    app.after(20, app._restore_sash_pos)
