"""Test-only 'laptop app': a big text box in the middle of the virtual screen. Writes what is
typed into it (and clicks) to a file so the desktop e2e test can check real input arrived."""
import sys
import tkinter as tk

out = sys.argv[1]
root = tk.Tk()
root.title("Target app")
root.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")
root.configure(bg="#203040")
clicks = []
entry = tk.Entry(root, font=("Helvetica", 28))
entry.place(relx=0.25, rely=0.45, relwidth=0.5, relheight=0.1)
# no window manager on the test screen: take keyboard focus on click, as Windows would
root.bind_all("<Button-1>", lambda e: (clicks.append("L"), e.widget.focus_force()))
root.bind_all("<Button-3>", lambda e: clicks.append("R"))
root.bind_all("<Control-Button-1>", lambda e: clicks.append("C"))  # ctrl + click (pick several tabs)
root.bind_all("<Control-a>", lambda e: clicks.append("A"))  # records that Ctrl+A arrived as a combination


def dump():
    with open(out, "w") as f:
        f.write(f"{entry.get()}\n{''.join(clicks)}\n")
    root.after(200, dump)


dump()
root.mainloop()
