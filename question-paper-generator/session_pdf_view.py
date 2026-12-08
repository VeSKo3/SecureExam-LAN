"""Continuous PDF preview for the Earlier Sessions tab."""
from bisect import bisect_right
import tkinter as tk
from tkinter import ttk

import pymupdf
from PIL import Image, ImageTk


class SessionPdfView(ttk.Frame):
    GAP = 18

    def __init__(self, parent, background):
        super().__init__(parent)
        self.document = None
        self.images = {}
        self.starts = []
        self.page_sizes = []
        self.zoom = 1.0
        self.mode = "width"
        self.page = 0
        self.draw_job = None
        self.resize_job = None

        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, pady=(0, 5))
        ttk.Button(toolbar, text="Previous", command=lambda: self.go_to(self.page - 1)).pack(side=tk.LEFT)
        self.page_label = ttk.Label(toolbar, text="— / —", width=10, anchor=tk.CENTER)
        self.page_label.pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Next", command=lambda: self.go_to(self.page + 1)).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Button(toolbar, text="−", width=3, command=lambda: self.zoom_by(0.8)).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="+", width=3, command=lambda: self.zoom_by(1.25)).pack(side=tk.LEFT)
        self.zoom_label = ttk.Label(toolbar, width=6, anchor=tk.CENTER)
        self.zoom_label.pack(side=tk.LEFT)
        for mode, label in (("page", "Fit Page"), ("width", "Fit Width")):
            ttk.Button(toolbar, text=label, command=lambda value=mode: self.fit(value)).pack(side=tk.LEFT, padx=(2, 0))

        area = ttk.Frame(self)
        area.pack(fill=tk.BOTH, expand=True)
        area.rowconfigure(0, weight=1)
        area.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(area, background=background, highlightthickness=0, yscrollincrement=24)
        self.vbar = ttk.Scrollbar(area, orient=tk.VERTICAL, command=self.canvas.yview)
        self.hbar = ttk.Scrollbar(area, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self._on_scroll, xscrollcommand=self.hbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        self.message = ttk.Label(area, anchor=tk.CENTER, justify=tk.CENTER, wraplength=420)
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Control-MouseWheel>", self._zoom_wheel)
        self.canvas.bind("<Button-1>", lambda _event: self.canvas.focus_set())
        self.canvas.bind("<Prior>", lambda _event: self.go_to(self.page - 1))
        self.canvas.bind("<Next>", lambda _event: self.go_to(self.page + 1))
        self.clear("Select a paper or submission to preview.")

    def open_pdf(self, path):
        self.clear("")
        try:
            self.document = pymupdf.open(path)
            if self.document.needs_pass or not self.document.page_count:
                raise ValueError("The PDF is password protected or has no pages.")
            self.page_sizes = [(rect.width, rect.height)
                               for rect in (page.rect for page in self.document)]
            if any(width <= 0 or height <= 0 for width, height in self.page_sizes):
                raise ValueError("This PDF has invalid page sizes.")
        except (OSError, RuntimeError, ValueError) as exc:
            self.clear(f"Could not preview this PDF.\n{exc}")
            return
        self.mode = "width"
        self.message.grid_remove()
        self.canvas.grid()
        self.vbar.grid()
        self.hbar.grid()
        self.update_idletasks()
        self._layout(0)

    def clear(self, message):
        if self.document is not None:
            self.document.close()
        self.document = None
        for name in ("draw_job", "resize_job"):
            job = getattr(self, name)
            if job is not None:
                self.after_cancel(job)
                setattr(self, name, None)
        self.starts.clear()
        self.page_sizes.clear()
        self.canvas.delete("all")
        self.images.clear()
        self.canvas.grid_remove()
        self.vbar.grid_remove()
        self.hbar.grid_remove()
        self.page_label.configure(text="— / —")
        self.zoom_label.configure(text="")
        self.message.configure(text=message)
        self.message.grid(row=0, column=0, sticky="nsew")

    def _layout(self, page, offset=0):
        if self.resize_job is not None:
            self.after_cancel(self.resize_job)
        self.resize_job = None
        if self.document is None:
            return
        width = max(1, self.canvas.winfo_width() - 2 * self.GAP)
        height = max(1, self.canvas.winfo_height() - 2 * self.GAP)
        if self.mode == "width":
            self.zoom = min(4.0, width / max(size[0] for size in self.page_sizes))
        elif self.mode == "page":
            page_width, page_height = self.page_sizes[page]
            self.zoom = min(4.0, width / page_width, height / page_height)
        self.canvas.delete("all")
        self.images.clear()
        self.starts = []
        y = self.GAP
        self.center = max(width, max(size[0] for size in self.page_sizes) * self.zoom) / 2 + self.GAP
        for w, h in self.page_sizes:
            self.starts.append(y)
            x = self.center - w * self.zoom / 2
            self.canvas.create_rectangle(x, y, x + w * self.zoom, y + h * self.zoom, fill="white", outline="")
            y += h * self.zoom + self.GAP
        y = max(y, self.starts[-1] - self.GAP + self.canvas.winfo_height())
        self.scroll_height = y
        self.canvas.configure(scrollregion=(0, 0, self.center * 2, y))
        self.canvas.yview_moveto((self.starts[page] + offset * self.page_sizes[page][1] * self.zoom - self.GAP) / y)
        self.zoom_label.configure(text=f"{self.zoom:.0%}")
        self._schedule_draw()

    def _on_scroll(self, first, last):
        self.vbar.set(first, last)
        self._schedule_draw()

    def _schedule_draw(self):
        if self.document is not None and self.starts and self.draw_job is None:
            self.draw_job = self.after_idle(self._draw_visible_pages)

    def _draw_visible_pages(self):
        self.draw_job = None
        if self.document is None or not self.starts:
            return
        top = self.canvas.canvasy(0)
        bottom = top + self.canvas.winfo_height()
        self.page = max(0, bisect_right(self.starts, top + self.GAP + 12) - 1)
        self.page_label.configure(text=f"{self.page + 1} / {len(self.starts)}")
        visible = range(max(0, bisect_right(self.starts, top) - 1), bisect_right(self.starts, bottom))
        for index in self.images.keys() - set(visible):
            item, _ = self.images.pop(index)
            self.canvas.delete(item)
        for index in visible:
            if index in self.images:
                continue
            width, height = self.page_sizes[index]
            x, y = self.center - width * self.zoom / 2, self.starts[index]
            try:
                if max(width, height) * self.zoom > 4096:
                    self.images[index] = (self.canvas.create_text(self.center, y + 32, text="Page too large at this zoom. Zoom out to preview."), None)
                    continue
                pixmap = self.document[index].get_pixmap(matrix=pymupdf.Matrix(self.zoom, self.zoom), alpha=False)
                bitmap = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                photo = ImageTk.PhotoImage(bitmap, master=self.canvas)
                self.images[index] = (self.canvas.create_image(x, y, image=photo, anchor=tk.NW), photo)
            except (RuntimeError, ValueError) as exc:
                self.images[index] = (self.canvas.create_text(self.center, y + 32, text=f"Cannot render page {index + 1}: {exc}"), None)

    def _on_resize(self, _event):
        if self.document is not None and self.starts:
            if self.resize_job is not None:
                self.after_cancel(self.resize_job)
            page, offset = self._position()
            self.resize_job = self.after(100, self._layout, page, offset)

    def _position(self):
        top = self.canvas.canvasy(0) + self.GAP
        page = max(0, bisect_right(self.starts, top) - 1)
        offset = (top - self.starts[page]) / (self.page_sizes[page][1] * self.zoom)
        return page, max(0, min(1, offset))

    def go_to(self, page):
        if self.starts:
            page = max(0, min(page, len(self.starts) - 1))
            if self.mode == "page":
                self._layout(page)
            else:
                self.canvas.yview_moveto((self.starts[page] - self.GAP) / self.scroll_height)
        return "break"

    def fit(self, mode):
        if self.starts:
            self.mode = mode
            self._layout(self.page)

    def zoom_by(self, factor):
        if self.starts:
            page, offset = self._position()
            self.mode = "manual"
            self.zoom = max(0.1, min(4.0, self.zoom * factor))
            self._layout(page, offset)

    def _wheel(self, event):
        self.canvas.yview_scroll(-3 if event.delta > 0 else 3, "units")
        return "break"

    def _zoom_wheel(self, event):
        self.zoom_by(1.25 if event.delta > 0 else 0.8)
        return "break"
