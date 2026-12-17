"""The laptop window (tkinter, part of Python): connect this laptop, the Allow question for
each request, a red bar on top of the screen while someone is in control (with Stop), and
the few settings."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from . import VERSION, system, updater
from .agent import Agent, pair_with_code, pair_with_login

DEFAULT_SERVER = "https://hostlink-ailo.onrender.com"
GREEN, RED, MUTED = "#2e7d32", "#c62828", "#6b7280"


class App:
    def __init__(self, store: system.Store, background: bool = False, updated: bool = False):
        self.store = store
        self.q: queue.Queue = queue.Queue()
        self.root = tk.Tk()
        self.root.title("HOSTLINK for laptop")
        self.root.geometry("440x520")
        self.root.minsize(400, 420)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.agent = Agent(store, lambda kind, **kw: self.q.put((kind, kw)))
        self.status = tk.StringVar(value="Starting…")
        self.request_win: tk.Toplevel | None = None
        self.request_sid: str | None = None
        self.bar: tk.Toplevel | None = None
        self.bar_who = ""
        self._dragged = False
        self._grab = (0, 0, 0, 0)
        self.body = ttk.Frame(self.root, padding=16)
        self.body.pack(fill="both", expand=True)
        self.render()
        self.apply_power()
        self.agent.start()
        self.root.after(100, self.poll)
        self.update_info: dict | None = None
        self.updating = False
        if updater.can_update():
            self.root.after(15_000, self.check_update)  # then every 6 hours
        if updated:
            self.status.set(f"● Updated to v{VERSION}")
        if background:
            self.root.iconify()

    # ---------------------------------------------------------------- screens
    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def render(self):
        self.clear()
        b = self.body
        ttk.Label(b, text="HOSTLINK for laptop", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(b, text=f"v{VERSION} · nobody can see or control this laptop until you press Allow",
                  foreground=MUTED, wraplength=400).pack(anchor="w", pady=(0, 10))
        if not self.store.paired:
            self.render_pair(b)
        else:
            self.render_ready(b)

    def render_pair(self, b):
        ttk.Label(b, text="Connect this laptop", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(b, text="Sign in with your HOSTLINK website account:", foreground=MUTED).pack(anchor="w", pady=(2, 6))
        server = tk.StringVar(value=self.store.get("server") or DEFAULT_SERVER)
        user, pw, name = tk.StringVar(value="admin"), tk.StringVar(), tk.StringVar(value=system.computer_name())
        for label, var, show in (("Website", server, None), ("Username", user, None), ("Password", pw, "•"), ("Name of this laptop", name, None)):
            ttk.Label(b, text=label).pack(anchor="w")
            ttk.Entry(b, textvariable=var, show=show or "").pack(fill="x", pady=(0, 6))
        msg = ttk.Label(b, text="", foreground=RED, wraplength=400)

        def go(fn, *args):
            msg.config(text="Connecting…", foreground=MUTED)

            def work():
                try:
                    res = fn(*args)
                    self.q.put(("paired", res))
                except Exception as e:  # shown to the user in plain words
                    self.q.put(("pair_failed", {"error": str(e) or e.__class__.__name__, "label": msg}))
            threading.Thread(target=work, daemon=True).start()

        ttk.Button(b, text="Connect this laptop", command=lambda: go(pair_with_login, server.get(), user.get(), pw.get(), name.get())).pack(fill="x", ipady=6)
        msg.pack(anchor="w", pady=4)
        ttk.Label(b, text="Or paste a pairing code (from “Add a phone (show QR)”):", foreground=MUTED).pack(anchor="w", pady=(10, 2))
        code = tk.StringVar()
        ttk.Entry(b, textvariable=code).pack(fill="x")
        ttk.Button(b, text="Pair with code", command=lambda: go(pair_with_code, server.get(), code.get(), name.get())).pack(fill="x", pady=4)

    def render_ready(self, b):
        ttk.Label(b, textvariable=self.status, font=("Segoe UI", 11)).pack(anchor="w", pady=(0, 8))
        ttk.Label(b, text="✓ Ready. From your phone: HOSTLINK → Open controller → this laptop.",
                  foreground=GREEN, wraplength=400).pack(anchor="w", pady=(0, 10))
        for key, text in (("stay_awake", "Never sleep (until the battery is empty)"),
                          ("lid_keep_running", "Keep working when the lid is closed"),
                          ("autostart", "Start HOSTLINK when Windows starts")):
            if key != "stay_awake" and not system.WIN:
                continue
            v = tk.BooleanVar(value=bool(self.store.get(key)))
            ttk.Checkbutton(b, text=text, variable=v, command=lambda k=key, v=v: self.set_option(k, v.get())).pack(anchor="w", pady=2)
        trusted = self.store.get("trusted", [])
        if trusted:
            ttk.Label(b, text="Always allowed (no question asked):", foreground=MUTED).pack(anchor="w", pady=(10, 2))
            for who in trusted:
                row = ttk.Frame(b)
                row.pack(fill="x")
                ttk.Label(row, text=who).pack(side="left")
                ttk.Button(row, text="Ask me again", command=lambda w=who: self.untrust(w)).pack(side="right")
        if updater.can_update():
            ttk.Button(b, text="Check for updates", command=lambda: self.check_update(manual=True)).pack(fill="x", pady=(16, 0))
        ttk.Button(b, text="Disconnect this laptop (unpair)", command=self.unpair).pack(fill="x", pady=(8, 0))

    # ---------------------------------------------------------------- options
    def set_option(self, key, value):
        self.store.set(key, value)
        self.apply_power()

    def apply_power(self):
        """Runs on the window's thread, which lives as long as the program (needed on Windows)."""
        system.keep_awake(bool(self.store.get("stay_awake")), display=self.bar is not None)
        if self.store.paired:
            try:
                system.set_autostart(bool(self.store.get("autostart")))
                system.apply_lid_option(self.store)
            except Exception as e:
                self.status.set(f"Setting not applied: {e}")

    def untrust(self, who):
        self.store.set("trusted", [w for w in self.store.get("trusted", []) if w != who])
        self.render()

    def unpair(self):
        if messagebox.askyesno("Unpair?", "This laptop will stop being reachable. Also remove it on the website."):
            self.agent.stop_session()
            self.store.unpair()
            self.render()

    # ---------------------------------------------------------------- updates (like the phone app)
    def check_update(self, manual: bool = False):
        if not manual:
            self.root.after(6 * 3600_000, self.check_update)
        if self.updating:
            return
        threading.Thread(target=lambda: self.q.put(("update", {"info": updater.check(), "manual": manual})), daemon=True).start()

    def on_update(self, info, manual):
        if info is None:
            if manual:
                messagebox.showinfo("HOSTLINK", f"You have the latest version (v{VERSION}).")
            return
        if self.bar is not None:  # never interrupt a session: ask again in 10 minutes
            self.root.after(600_000, self.check_update)
            return
        self.root.deiconify()
        if messagebox.askyesno("Update available", f"HOSTLINK for laptop v{info.get('version')} is ready (you have v{VERSION}).\n\nUpdate now? It restarts by itself."):
            self.updating = True
            self.status.set("Downloading update…")
            import sys
            from pathlib import Path
            exe = Path(sys.executable)
            target = exe.with_name(exe.stem + ".new" + exe.suffix)

            def work():
                try:
                    new = updater.download(info, target, lambda pct: self.q.put(("update_progress", {"pct": pct})))
                    self.q.put(("update_ready", {"path": str(new)}))
                except Exception as e:
                    self.q.put(("update_failed", {"error": str(e)}))
            threading.Thread(target=work, daemon=True).start()

    def on_update_progress(self, pct):
        self.status.set(f"Downloading update… {pct}%" if pct >= 0 else "Downloading update…")

    def on_update_failed(self, error):
        self.updating = False
        self.status.set("Update failed")
        messagebox.showerror("Update failed", f"{error}\n\nHOSTLINK keeps running the current version.")

    def on_update_ready(self, path):
        from pathlib import Path
        try:
            self.agent.shutdown()
            updater.install_and_restart(Path(path))
        except Exception as e:
            self.on_update_failed(f"could not install: {e}")
            return
        self.root.after(800, self.root.destroy)

    # ---------------------------------------------------------------- events from the network thread
    def poll(self):
        try:
            while True:
                kind, kw = self.q.get_nowait()
                getattr(self, f"on_{kind}", lambda **_: None)(**kw)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def on_status(self, text, ok, revoked=False):
        self.status.set(("● " if ok else "○ ") + text)

    def on_paired(self, **res):
        for k, v in res.items():
            self.store.data[k] = v
        self.store.save()
        self.render()
        self.apply_power()

    def on_pair_failed(self, error, label):
        if label.winfo_exists():
            label.config(text=f"Could not connect: {error}", foreground=RED)

    def on_notice(self, text):
        self.status.set("● " + text)

    def on_request(self, session_id, who, timeout):
        """Asks the owner. Big Allow, optional "always allow", Decline. Always on top."""
        self.on_request_closed(self.request_sid)
        self.request_sid = session_id
        w = self.request_win = tk.Toplevel(self.root)
        w.title("HOSTLINK request")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        f = ttk.Frame(w, padding=18)
        f.pack(fill="both")
        ttk.Label(f, text=f"{who} wants to see and control this laptop", font=("Segoe UI", 13, "bold"), wraplength=360).pack(anchor="w")
        ttk.Label(f, text="They will see your screen and can use the mouse and keyboard. You can stop any time with the small red bar (drag it anywhere, or shrink it to a dot with –).",
                  foreground=MUTED, wraplength=360).pack(anchor="w", pady=(4, 10))
        always = tk.BooleanVar(value=False)
        tk.Button(f, text="ALLOW", bg=GREEN, fg="white", font=("Segoe UI", 14, "bold"), relief="flat",
                  command=lambda: self.agent.answer(session_id, True, always.get())).pack(fill="x", ipady=8)
        ttk.Checkbutton(f, text=f"Always allow {who} (don't ask again)", variable=always).pack(anchor="w", pady=6)
        ttk.Button(f, text="Decline", command=lambda: self.agent.answer(session_id, False, False)).pack(fill="x")
        w.protocol("WM_DELETE_WINDOW", lambda: self.agent.answer(session_id, False, False))
        self.root.deiconify()
        w.lift()
        w.focus_force()
        w.bell()

    def on_request_closed(self, session_id):
        if self.request_win is not None and session_id == self.request_sid:
            self.request_win.destroy()
            self.request_win, self.request_sid = None, None

    def on_session(self, who):
        """Small red bar for the whole session: who is in control, Stop, and "–" to shrink it to a
        dot. Drag it anywhere. It is hidden from the picture the controller sees."""
        self.bar_who = who
        self._show_bar(small=bool(self.store.get("bar_small")))
        self.status.set(f"● {who} is connected")
        self.apply_power()  # screen stays on during the session

    def _show_bar(self, small: bool):
        if self.bar is not None:
            self.bar.destroy()
        self.store.set("bar_small", small)
        bar = self.bar = tk.Toplevel(self.root)
        bar.overrideredirect(True)
        bar.attributes("-topmost", True)
        bar.configure(bg=RED)
        if small:
            dot = tk.Label(bar, text="●", bg=RED, fg="white", font=("Segoe UI", 12, "bold"), cursor="hand2")
            dot.pack(padx=7, pady=2)
            grips = [bar, dot]
            # a click (not a drag) opens the bar again; after the drag handler has run
            dot.bind("<ButtonRelease-1>", lambda e: bar.after(1, lambda: (not self._dragged) and self._show_bar(small=False)), add="+")
        else:
            label = tk.Label(bar, text=f"●  {self.bar_who} is controlling", bg=RED, fg="white",
                             font=("Segoe UI", 9, "bold"), cursor="fleur")
            label.pack(side="left", padx=(10, 6), pady=3)
            tk.Button(bar, text="Stop", command=self.agent.stop_session, relief="flat", bg="white", fg=RED,
                      font=("Segoe UI", 8, "bold")).pack(side="right", padx=(2, 5), pady=3)
            tk.Button(bar, text="–", command=lambda: self._show_bar(small=True), relief="flat", bg=RED, fg="white",
                      activebackground=RED, font=("Segoe UI", 9, "bold"), width=2).pack(side="right", pady=3)
            grips = [bar, label]
        for g in grips:  # drag to move
            g.bind("<ButtonPress-1>", self._bar_press, add="+")
            g.bind("<B1-Motion>", self._bar_move, add="+")
            g.bind("<ButtonRelease-1>", self._bar_release, add="+")
        bar.update_idletasks()
        pos = self.store.get("bar_pos")
        if pos:
            x = min(max(0, pos[0]), bar.winfo_screenwidth() - bar.winfo_reqwidth())
            y = min(max(0, pos[1]), bar.winfo_screenheight() - bar.winfo_reqheight())
        else:
            x, y = (bar.winfo_screenwidth() - bar.winfo_reqwidth()) // 2, 0
        bar.geometry(f"+{x}+{y}")
        system.hide_from_capture(bar)

    def _bar_press(self, e):
        self._dragged = False
        self._grab = (e.x_root - self.bar.winfo_x(), e.y_root - self.bar.winfo_y(), e.x_root, e.y_root)

    def _bar_move(self, e):
        gx, gy, sx, sy = self._grab
        if abs(e.x_root - sx) + abs(e.y_root - sy) > 4:
            self._dragged = True
        if self._dragged:
            self.bar.geometry(f"+{e.x_root - gx}+{e.y_root - gy}")

    def _bar_release(self, e):
        if self._dragged and self.bar is not None:
            self.store.set("bar_pos", [self.bar.winfo_x(), self.bar.winfo_y()])

    def on_session_end(self, reason):
        if self.bar is not None:
            self.bar.destroy()
            self.bar = None
        self.status.set(f"● Session ended: {reason}")
        self.apply_power()

    def on_streaming(self, on):
        pass

    def on_close(self):
        """Closing the window keeps HOSTLINK running (minimised); really quitting asks first."""
        if messagebox.askyesno("Keep HOSTLINK running?",
                               "Yes: keep running in the background so you can reach this laptop.\nNo: quit HOSTLINK."):
            self.root.iconify()
        else:
            self.agent.shutdown()
            system.keep_awake(False)
            self.root.after(500, self.root.destroy)

    def run(self):
        self.root.mainloop()
