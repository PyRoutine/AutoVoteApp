import sys
import os
import re
import queue
import threading
import ctypes
import tkinter as tk
from tkinter import ttk

# --- 現代化 UI 設計系統與共用元件 ---
FONT_UI = "Segoe UI"
FONT_MONO = "Consolas"
F_BODY = (FONT_UI, 9)
F_BOLD = (FONT_UI, 9, "bold")
F_TITLE = (FONT_UI, 12, "bold")
F_MONO = (FONT_MONO, 9)

THEME = {
    "bg": "#E6EEF8",
    "header_bg": "#F4F8FE",
    "card_bg": "#FAFDFE",
    "card_border": "#CFE0F4",
    "subtle_bg": "#EEF5FC",
    "tab_track": "#DCE8F6",
    "tab_active_border": "#C7D9EE",
    "tab_hover": "#EAF2FC",
    "input_bg": "#FFFFFF",
    "input_border": "#C7D9EE",
    "input_focus": "#2563EB",
    "text": "#0F172A",
    "text_sec": "#475569",
    "text_muted": "#64748B",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_soft": "#E7F1FF",
    "primary_soft_border": "#BED8FC",
    "success": "#059669",
    "success_hover": "#047857",
    "success_soft": "#E6F9F1",
    "success_border": "#A7F3D0",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "danger_soft": "#FEEFEF",
    "danger_border": "#FECACA",
    "dark": "#1E293B",
    "dark_hover": "#0F172A",
    "secondary_bg": "#F5F9FF",
    "secondary_hover": "#E8F1FC",
    "secondary_border": "#C8D9EE",
    "console_bg": "#FFFFFF",
    "console_header": "#F2F7FD",
    "console_header_border": "#D7E6F7",
    "console_border": "#CFE0F4",
    "console_fg": "#1E293B",
    "zebra": "#F3F8FD",
    "select_bg": "#DBEAFE",
    "select_fg": "#1E3A8A",
}

def _hex_to_colorref(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r

def _style_window_titlebar(win, bg_hex="#F4F8FE", text_hex="#0F172A"):
    try:
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        if not hwnd:
            hwnd = win.winfo_id()
        dwm = ctypes.windll.dwmapi
        c_round = ctypes.c_int(2)  # DWMWCP_ROUND (Windows 11)
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(c_round), ctypes.sizeof(c_round))
        c_bg = ctypes.c_int(_hex_to_colorref(bg_hex))
        c_fg = ctypes.c_int(_hex_to_colorref(text_hex))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(c_bg), ctypes.sizeof(c_bg))
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(c_fg), ctypes.sizeof(c_fg))
    except Exception:
        pass

def _apply_window_icon(win):
    try:
        candidates = []
        meipass = getattr(sys, '_MEIPASS', None)
        if meipass:
            candidates.append(os.path.join(meipass, 'icon.ico'))
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates.append(os.path.join(project_root, 'assets', 'icon.ico'))
        candidates.append(os.path.join(project_root, 'icon.ico'))
        for icon_path in candidates:
            if os.path.exists(icon_path):
                win.iconbitmap(icon_path)
                break
    except Exception:
        pass

def _center_window(win, width, height, parent=None):
    win.update_idletasks()
    sw = win.winfo_screenwidth()
    sh = win.winfo_screenheight()
    w = min(width, int(sw * 0.94))
    h = min(height, int(sh * 0.90))
    if parent is not None:
        try:
            x = parent.winfo_x() + (parent.winfo_width() - w) // 2
            y = parent.winfo_y() + (parent.winfo_height() - h) // 2
        except Exception:
            x = (sw - w) // 2
            y = (sh - h) // 2
    else:
        x = (sw - w) // 2
        y = (sh - h) // 2
    x = max(0, min(x, max(0, sw - w)))
    y = max(0, min(y, max(0, sh - h)))
    win.geometry(f"{w}x{h}+{x}+{y}")

# --- 純 Tkinter 快取反鋸齒圓角引擎 ---
_CORNER_CACHE = {}
_FONT_CACHE = {}

def _get_font_obj(font_tuple):
    obj = _FONT_CACHE.get(font_tuple)
    if obj is None:
        from tkinter import font as tkfont
        obj = tkfont.Font(font=font_tuple)
        _FONT_CACHE[font_tuple] = obj
    return obj

def _hex_to_rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

def _blend_rgb(c1, c2, t):
    return (
        int(c1[0] + (c2[0] - c1[0]) * t + 0.5),
        int(c1[1] + (c2[1] - c1[1]) * t + 0.5),
        int(c1[2] + (c2[2] - c1[2]) * t + 0.5),
    )

def _get_rounded_corners(radius, outer_bg, fill, border=None):
    key = (radius, outer_bg, fill, border)
    cached = _CORNER_CACHE.get(key)
    if cached is not None:
        return cached

    bg_rgb = _hex_to_rgb(outer_bg)
    fill_rgb = _hex_to_rgb(fill)
    brd_rgb = _hex_to_rgb(border) if border else fill_rgb

    r = max(2, int(radius))
    r2 = r * r
    r_in2 = (r - 1.0) * (r - 1.0) if border else r2
    grid = []
    for y in range(r):
        row = []
        for x in range(r):
            in_out = 0
            in_in = 0
            for sy in range(4):
                dy = (y + (sy + 0.5) * 0.25) - r
                dy2 = dy * dy
                for sx in range(4):
                    dx = (x + (sx + 0.5) * 0.25) - r
                    d2 = dx * dx + dy2
                    if d2 <= r2:
                        in_out += 1
                        if d2 <= r_in2:
                            in_in += 1
            if border:
                c = _blend_rgb(bg_rgb, brd_rgb, in_out * 0.0625)
                c = _blend_rgb(c, fill_rgb, in_in * 0.0625)
            else:
                c = _blend_rgb(bg_rgb, fill_rgb, in_out * 0.0625)
            row.append(f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}")
        grid.append(row)

    def _to_img(mat):
        im = tk.PhotoImage(width=r, height=r)
        im.put(" ".join("{" + " ".join(rw) + "}" for rw in mat))
        return im

    tl = _to_img(grid)
    tr = _to_img([list(reversed(rw)) for rw in grid])
    bl = _to_img(list(reversed(grid)))
    br = _to_img([list(reversed(rw)) for rw in reversed(grid)])
    _CORNER_CACHE[key] = (tl, tr, bl, br)
    return tl, tr, bl, br

def _draw_rounded_rect_on_canvas(canvas, w, h, radius, outer_bg, fill, border=None, top_highlight=None, tag="rbox"):
    canvas.delete(tag)
    if w < 4 or h < 4:
        return
    r = max(2, min(int(radius), w // 2, h // 2))
    tl, tr, bl, br = _get_rounded_corners(r, outer_bg, fill, border)
    canvas._rbox_imgs = (tl, tr, bl, br)

    canvas.create_rectangle(r, 0, w - r, h, fill=fill, outline="", tags=tag)
    canvas.create_rectangle(0, r, r, h - r, fill=fill, outline="", tags=tag)
    canvas.create_rectangle(w - r, r, w, h - r, fill=fill, outline="", tags=tag)
    if top_highlight and w > 2 * r + 2 and h > 4:
        canvas.create_line(r, 1, w - r, 1, fill=top_highlight, tags=tag)
    if border:
        canvas.create_line(r, 0, w - r, 0, fill=border, tags=tag)
        canvas.create_line(r, h - 1, w - r, h - 1, fill=border, tags=tag)
        canvas.create_line(0, r, 0, h - r, fill=border, tags=tag)
        canvas.create_line(w - 1, r, w - 1, h - r, fill=border, tags=tag)

    canvas.create_image(0, 0, image=tl, anchor="nw", tags=tag)
    canvas.create_image(w - r, 0, image=tr, anchor="nw", tags=tag)
    canvas.create_image(0, h - r, image=bl, anchor="nw", tags=tag)
    canvas.create_image(w - r, h - r, image=br, anchor="nw", tags=tag)

_UNSET = object()

class RoundedBox(tk.Canvas):
    """帶反鋸齒圓角與可選玻璃高光邊框的容器"""
    def __init__(self, parent, radius=12, outer_bg=None, fill=THEME["card_bg"], border=THEME["card_border"], pad_x=None, pad_y=None, top_highlight=None):
        if outer_bg is None:
            try:
                outer_bg = parent.cget("bg")
            except Exception:
                outer_bg = THEME["bg"]
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0)
        self._radius = radius
        self._outer_bg = outer_bg
        self._fill = fill
        self._border = border
        self._top_highlight = top_highlight
        self._last_size = (0, 0)

        min_pad_x = max(6, int(radius * 0.45) + 2)
        min_pad_y = max(5, int(radius * 0.45) + 2)
        px = min_pad_x if pad_x is None else max(min_pad_x, pad_x)
        py = min_pad_y if pad_y is None else max(min_pad_y, pad_y)

        self.inner = tk.Frame(self, bg=fill)
        self.inner.pack(fill="both", expand=True, padx=px, pady=py)
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        w, h = event.width, event.height
        if (w, h) != self._last_size:
            self._last_size = (w, h)
            self._redraw(w, h)

    def _redraw(self, w=None, h=None):
        if w is None:
            w = self.winfo_width()
        if h is None:
            h = self.winfo_height()
        _draw_rounded_rect_on_canvas(self, w, h, self._radius, self._outer_bg, self._fill, self._border, self._top_highlight, tag="rbox")

    def set_colors(self, fill=_UNSET, border=_UNSET, outer_bg=_UNSET):
        if fill is not _UNSET:
            self._fill = fill
            self.inner.configure(bg=fill)
        if border is not _UNSET:
            self._border = border
        if outer_bg is not _UNSET:
            self._outer_bg = outer_bg
            super().configure(bg=outer_bg)
        self._redraw()

class RoundedPill(tk.Canvas):
    """圓角膠囊文字標籤 (支援動態更換文字與顏色)"""
    def __init__(self, parent, text="", radius=8, outer_bg=None, fill=THEME["primary_soft"], border=None, fg=THEME["primary"], font=None, padx=8, pady=2):
        if outer_bg is None:
            try:
                outer_bg = parent.cget("bg")
            except Exception:
                outer_bg = THEME["card_bg"]
        self._text = text
        self._radius = radius
        self._outer_bg = outer_bg
        self._fill = fill
        self._border = border
        self._fg = fg
        self._font = font or F_BOLD
        self._padx = padx
        self._pady = pady

        fobj = _get_font_obj(self._font)
        req_w = fobj.measure(self._text) + 2 * self._padx
        req_h = fobj.metrics("linespace") + 2 * self._pady
        super().__init__(parent, width=req_w, height=req_h, bg=outer_bg, highlightthickness=0, bd=0)
        self._text_id = self.create_text(req_w // 2, req_h // 2, text=self._text, fill=self._fg, font=self._font, anchor="center", tags="rtext")
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        self._redraw(event.width, event.height)

    def _redraw(self, w=None, h=None):
        if w is None:
            w = self.winfo_width()
        if h is None:
            h = self.winfo_height()
        _draw_rounded_rect_on_canvas(self, w, h, self._radius, self._outer_bg, self._fill, self._border, tag="rbox")
        self.coords(self._text_id, w // 2, h // 2)
        self.tag_raise(self._text_id)

    def set_text(self, text):
        self._text = text
        fobj = _get_font_obj(self._font)
        req_w = fobj.measure(text) + 2 * self._padx
        req_h = fobj.metrics("linespace") + 2 * self._pady
        super().configure(width=req_w, height=req_h)
        self.itemconfigure(self._text_id, text=text)
        self._redraw(req_w, req_h)

    def configure(self, cnf=None, **kw):
        if cnf and isinstance(cnf, dict):
            kw = {**cnf, **kw}
        if "text" in kw:
            self.set_text(kw.pop("text"))
        if kw:
            super().configure(**kw)
    config = configure

class RoundedButton(tk.Canvas):
    """圓角磨砂風格按鈕，支援懸停與點擊回饋"""
    def __init__(self, parent, text, command, bg, hover_bg, fg, border=None, font=None, radius=10, padx=14, pady=6, width=None, outer_bg=None):
        if outer_bg is None:
            try:
                outer_bg = parent.cget("bg")
            except Exception:
                outer_bg = THEME["card_bg"]
        self._text = text
        self._command = command
        self._bg = bg
        self._hover_bg = hover_bg
        self._cur_bg = bg
        self._fg = fg
        self._border = border
        self._font = font or F_BOLD
        self._radius = radius
        self._padx = padx
        self._pady = pady

        fobj = _get_font_obj(self._font)
        tw = fobj.measure(text)
        th = fobj.metrics("linespace")
        req_w = tw + 2 * padx
        if width is not None:
            req_w = max(req_w, fobj.measure("0") * width + 2 * padx)
        req_h = th + 2 * pady

        super().__init__(parent, width=req_w, height=req_h, bg=outer_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._outer_bg = outer_bg
        self._pressed = False
        self._text_id = self.create_text(req_w // 2, req_h // 2, text=self._text, fill=self._fg, font=self._font, anchor="center", tags="rtext")

        self.bind("<Configure>", lambda e: self._redraw(e.width, e.height))
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _redraw(self, w=None, h=None):
        if w is None:
            w = self.winfo_width()
        if h is None:
            h = self.winfo_height()
        _draw_rounded_rect_on_canvas(self, w, h, self._radius, self._outer_bg, self._cur_bg, self._border, tag="rbox")
        self.coords(self._text_id, w // 2, h // 2)
        self.tag_raise(self._text_id)

    def _on_enter(self, event=None):
        self._cur_bg = self._hover_bg
        self._redraw()

    def _on_leave(self, event=None):
        self._pressed = False
        self._cur_bg = self._bg
        self._redraw()

    def _on_press(self, event=None):
        self._pressed = True

    def _on_release(self, event):
        was_pressed = self._pressed
        self._pressed = False
        if was_pressed and 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            if self._command:
                self._command()

def create_modern_button(parent, text, command, variant="primary", padx=14, pady=6, font=None, width=None, radius=None, outer_bg=None):
    variants = {
        "primary": (THEME["primary"], THEME["primary_hover"], "#FFFFFF", None),
        "dark": (THEME["dark"], THEME["dark_hover"], "#FFFFFF", None),
        "success": (THEME["success"], THEME["success_hover"], "#FFFFFF", None),
        "danger": (THEME["danger"], THEME["danger_hover"], "#FFFFFF", None),
        "danger_soft": (THEME["danger_soft"], "#FEE2E2", THEME["danger"], THEME["danger_border"]),
        "primary_soft": (THEME["primary_soft"], "#DBEAFE", THEME["primary"], THEME["primary_soft_border"]),
        "secondary": (THEME["secondary_bg"], THEME["secondary_hover"], THEME["text"], THEME["secondary_border"]),
        "ghost_dark": ("#243550", "#33486B", "#E2E8F0", "#354C6E"),
        "ghost_light": ("#FFFFFF", "#E7F1FF", THEME["text"], "#C8D9EE"),
    }
    bg, hover_bg, fg, border_color = variants.get(variant, variants["primary"])
    btn_font = font or (F_BOLD if variant in ("primary", "dark", "success", "danger", "primary_soft", "danger_soft") else F_BODY)
    r = radius if radius is not None else (9 if pady >= 5 else 7)
    return RoundedButton(
        parent,
        text=text,
        command=command,
        bg=bg,
        hover_bg=hover_bg,
        fg=fg,
        border=border_color,
        font=btn_font,
        radius=r,
        padx=padx,
        pady=pady,
        width=width,
        outer_bg=outer_bg,
    )

def create_bordered_text(parent, height=3, width=20, font=None, outer_bg=None):
    box = RoundedBox(
        parent,
        radius=10,
        outer_bg=outer_bg or THEME["card_bg"],
        fill=THEME["input_bg"],
        border=THEME["input_border"],
        pad_x=7,
        pad_y=5,
    )
    inner = box.inner

    txt = tk.Text(
        inner,
        width=width,
        height=height,
        font=font or F_BODY,
        bg=THEME["input_bg"],
        fg=THEME["text"],
        insertbackground=THEME["text"],
        selectbackground=THEME["select_bg"],
        selectforeground=THEME["select_fg"],
        relief="flat",
        bd=0,
        padx=4,
        pady=2,
        wrap="word",
    )
    txt.pack(side="left", fill="both", expand=True)
    txt.bind("<FocusIn>", lambda e: box.set_colors(border=THEME["input_focus"]))
    txt.bind("<FocusOut>", lambda e: box.set_colors(border=THEME["input_border"]))
    return box, inner, txt

def create_card(parent, title, subtitle=None, accent=None, right_text=None, pady=(0, 8), pad_y_inner=9, outer_bg=None):
    card_box = RoundedBox(
        parent,
        radius=14,
        outer_bg=outer_bg or THEME["bg"],
        fill=THEME["card_bg"],
        border=THEME["card_border"],
        pad_x=13,
        pad_y=pad_y_inner,
        top_highlight="#FFFFFF",
    )
    card_box.pack(fill="x", pady=pady)
    body = card_box.inner

    header = tk.Frame(body, bg=THEME["card_bg"])
    header.pack(fill="x", pady=(0, 3 if subtitle else 6))

    if accent:
        tk.Frame(header, bg=accent, width=4, height=15).pack(side="left", padx=(0, 8), pady=1)

    title_lbl = tk.Label(
        header,
        text=title,
        font=F_BOLD,
        bg=THEME["card_bg"],
        fg=THEME["text"],
        anchor="w",
    )
    title_lbl.pack(side="left")

    badge_lbl = None
    if right_text is not None:
        badge_lbl = RoundedPill(
            header,
            text=right_text,
            radius=8,
            outer_bg=THEME["card_bg"],
            fill=THEME["primary_soft"],
            border=THEME["primary_soft_border"],
            fg=THEME["primary"],
            font=F_BOLD,
            padx=8,
            pady=2,
        )
        badge_lbl.pack(side="right")

    if subtitle:
        sub_lbl = tk.Label(
            body,
            text=subtitle,
            font=F_BODY,
            bg=THEME["card_bg"],
            fg=THEME["text_muted"],
            anchor="w",
            justify="left",
            wraplength=460,
        )
        sub_lbl.pack(fill="x", pady=(0, 6))
        body.bind("<Configure>", lambda e, lbl=sub_lbl: lbl.configure(wraplength=max(240, e.width - 28)))

    return body, badge_lbl

class ScrollableFrame(tk.Frame):
    """支援自適應寬度與智慧捲軸隱藏的可捲動容器"""
    def __init__(self, parent, bg=THEME["bg"], padx=10, pady=10):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, style="Modern.Vertical.TScrollbar")
        self.inner = tk.Frame(self.canvas, bg=bg, padx=padx, pady=pady)
        self._window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self._sb_visible = False

        self.inner.bind("<Configure>", self._sync_scroll)
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self.inner.bind("<Enter>", self._bind_wheel)
        self.inner.bind("<Leave>", self._unbind_wheel)

    def _on_canvas_resize(self, event):
        self.canvas.itemconfigure(self._window_id, width=event.width)
        self._sync_scroll()

    def _sync_scroll(self, event=None):
        bbox = self.canvas.bbox("all")
        if bbox:
            self.canvas.configure(scrollregion=bbox)
        req_h = self.inner.winfo_reqheight()
        vis_h = self.canvas.winfo_height()
        if vis_h > 1 and req_h > vis_h + 2:
            if not self._sb_visible:
                self.scrollbar.pack(side="right", fill="y")
                self._sb_visible = True
        else:
            if self._sb_visible:
                self.scrollbar.pack_forget()
                self._sb_visible = False
                self.canvas.yview_moveto(0)

    def _on_mousewheel(self, event):
        if self._sb_visible:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _bind_wheel(self, event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_wheel(self, event=None):
        self.canvas.unbind_all("<MouseWheel>")


class TextRedirector(object):
    """執行緒安全的日誌輸出重新導向器，支援語法著色標籤"""
    encoding = "utf-8"
    errors = "replace"
    closed = False

    def __init__(self, widget, tag="stdout"):
        self.widget = widget
        self.tag = tag
        self._queue = queue.Queue()
        self._buf = ""
        self._ts_re = re.compile(r'^(\[\d{2}:\d{2}:\d{2}\.\d{3}\]\s*)(.*)$')
        self._polling = False

    def start_polling(self):
        if not self._polling:
            self._polling = True
            self._poll()

    def _poll(self):
        self.drain()
        try:
            if self.widget.winfo_exists():
                self.widget.after(40, self._poll)
        except Exception:
            pass

    def clear_queue(self):
        self._buf = ""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def write(self, text):
        if not text:
            return 0
        self._queue.put(text)
        if threading.current_thread() is threading.main_thread():
            self.drain()
        return len(text)

    def _classify_line(self, body):
        if self.tag == "stderr":
            return "error"
        if any(k in body for k in ("❌", "失敗", "錯誤", "異常", "!!!")):
            return "error"
        if any(k in body for k in ("⚠️", "⚠", "逾時", "超時", "未完成", "暫停", "無法", "略過")):
            return "warn"
        if any(k in body for k in ("✅", "🎊", "🎉", "成功", "完成", "已產生", "已儲存", "已更新", "已新增", "已刪除", "搞定", "歡迎使用")):
            return "success"
        if body.startswith("===") or body.startswith("---"):
            return "section"
        return "info"

    def _insert_line(self, line):
        m = self._ts_re.match(line)
        if m:
            ts, body = m.group(1), m.group(2)
            self.widget.insert("end", ts, ("time",))
            self.widget.insert("end", body + "\n", (self._classify_line(body),))
        else:
            self.widget.insert("end", line + "\n", (self._classify_line(line),))

    def drain(self):
        chunks = []
        while not self._queue.empty():
            try:
                chunks.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if not chunks:
            return
        combined = self._buf + "".join(chunks)
        lines = combined.split("\n")
        self._buf = lines[-1]
        complete_lines = lines[:-1]
        if not complete_lines:
            return
        try:
            self.widget.configure(state="normal")
            for ln in complete_lines:
                self._insert_line(ln)
            self.widget.see("end")
            self.widget.configure(state="disabled")
        except Exception:
            pass

    def flush(self):
        pass

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def isatty(self):
        return False

    def writable(self):
        return True

    def readable(self):
        return False

    def seekable(self):
        return False

    def reconfigure(self, **kwargs):
        pass


def configure_ttk_styles(app):
    """設定應用程式共用的 ttk 樣式主題"""
    app.style = ttk.Style(app)
    try:
        app.style.theme_use('clam')
    except Exception:
        pass

    main_font = F_BODY
    bold_font = F_BOLD

    app.style.configure('.', font=main_font, background=THEME["bg"], foreground=THEME["text"])
    app.style.configure('TFrame', background=THEME["bg"])
    app.style.configure('Card.TFrame', background=THEME["card_bg"])
    app.style.configure('TLabel', background=THEME["card_bg"], font=main_font, foreground=THEME["text"])

    app.style.configure('TPanedwindow', background=THEME["bg"])
    app.style.configure('Sash', sashthickness=7, gripcount=0, sashrelief='flat', background=THEME["bg"])

    app.style.configure(
        'Modern.TEntry',
        fieldbackground=THEME["input_bg"],
        foreground=THEME["text"],
        bordercolor=THEME["input_border"],
        lightcolor=THEME["input_border"],
        darkcolor=THEME["input_border"],
        padding=(7, 5),
    )
    app.style.map(
        'Modern.TEntry',
        bordercolor=[('focus', THEME["primary"]), ('readonly', THEME["card_border"])],
        lightcolor=[('focus', THEME["primary"])],
        fieldbackground=[('readonly', THEME["subtle_bg"])],
    )

    app.style.configure(
        'Modern.TCombobox',
        fieldbackground=THEME["input_bg"],
        background=THEME["subtle_bg"],
        foreground=THEME["text"],
        bordercolor=THEME["input_border"],
        lightcolor=THEME["input_border"],
        darkcolor=THEME["input_border"],
        arrowcolor=THEME["text_sec"],
        padding=(7, 5),
    )
    app.style.map(
        'Modern.TCombobox',
        fieldbackground=[('readonly', THEME["input_bg"])],
        selectbackground=[('readonly', THEME["input_bg"])],
        selectforeground=[('readonly', THEME["text"])],
        bordercolor=[('focus', THEME["primary"])],
    )
    app.option_add('*TCombobox*Listbox.font', F_BODY)
    app.option_add('*TCombobox*Listbox.background', THEME["card_bg"])
    app.option_add('*TCombobox*Listbox.foreground', THEME["text"])
    app.option_add('*TCombobox*Listbox.selectBackground', THEME["primary"])
    app.option_add('*TCombobox*Listbox.selectForeground', '#FFFFFF')

    app.style.configure(
        'Modern.TRadiobutton',
        background=THEME["card_bg"],
        foreground=THEME["text"],
        font=main_font,
        indicatorcolor=THEME["input_bg"],
        indicatordiameter=14,
        padding=(2, 2),
    )
    app.style.map(
        'Modern.TRadiobutton',
        background=[('active', THEME["card_bg"])],
        indicatorcolor=[('selected', THEME["primary"]), ('active', THEME["primary_soft"])],
    )

    app.style.configure(
        'Modern.TCheckbutton',
        background=THEME["card_bg"],
        foreground=THEME["text"],
        font=main_font,
        indicatorcolor=THEME["input_bg"],
        padding=(2, 2),
    )
    app.style.map(
        'Modern.TCheckbutton',
        background=[('active', THEME["card_bg"])],
        indicatorcolor=[('selected', THEME["primary"])],
    )

    app.style.configure(
        'Modern.Treeview',
        background=THEME["card_bg"],
        fieldbackground=THEME["card_bg"],
        foreground=THEME["text"],
        bordercolor=THEME["card_border"],
        rowheight=28,
        font=main_font,
    )
    app.style.map(
        'Modern.Treeview',
        background=[('selected', THEME["select_bg"])],
        foreground=[('selected', THEME["select_fg"])],
    )
    app.style.configure(
        'Modern.Treeview.Heading',
        background=THEME["subtle_bg"],
        foreground=THEME["text_sec"],
        bordercolor=THEME["card_border"],
        relief='flat',
        font=bold_font,
        padding=(8, 6),
    )
    app.style.map('Modern.Treeview.Heading', background=[('active', THEME["secondary_hover"])])

    app.style.configure(
        'Modern.Vertical.TScrollbar',
        background='#C1D3E8',
        troughcolor=THEME["bg"],
        bordercolor=THEME["bg"],
        lightcolor='#C1D3E8',
        darkcolor='#C1D3E8',
        arrowcolor='#64748B',
        gripcount=0,
        width=9,
        relief='flat',
    )
    app.style.map('Modern.Vertical.TScrollbar', background=[('active', '#94B0D0')])

    app.style.configure(
        'Console.Vertical.TScrollbar',
        background='#CBD8E8',
        troughcolor=THEME["console_bg"],
        bordercolor=THEME["console_bg"],
        lightcolor='#CBD8E8',
        darkcolor='#CBD8E8',
        arrowcolor='#64748B',
        gripcount=0,
        width=9,
        relief='flat',
    )
    app.style.map('Console.Vertical.TScrollbar', background=[('active', '#94B0D0')])

    app.style.configure(
        'Modern.Horizontal.TProgressbar',
        troughcolor=THEME["card_border"],
        background=THEME["primary"],
        bordercolor=THEME["card_border"],
        lightcolor=THEME["primary"],
        darkcolor=THEME["primary"],
        thickness=10,
    )
