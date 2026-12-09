"""System folder chooser for the local Composer server."""
import json
import subprocess
import sys


def choose_folder():
    # Tk owns the main thread in this short-lived process, independently of HTTP workers.
    result = subprocess.run(
        [sys.executable, __file__], capture_output=True, encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise ValueError("Не удалось открыть системный диалог. Введите путь к папке вручную.")
    return json.loads(result.stdout)


if __name__ == "__main__":
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askdirectory(parent=root, title="Выберите папку проекта", mustexist=True)
        print(json.dumps(path or None))
    finally:
        root.destroy()
