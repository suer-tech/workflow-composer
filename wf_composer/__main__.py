"""Запуск локального HTTP-интерфейса."""

import argparse
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Локальный Workflow Composer")
    parser.add_argument("--install-pi", action="store_true", help="установить зависимости Pi SDK")
    parser.add_argument("--port", type=int, default=8765, help="порт HTTP (0 — свободный порт)")
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get(
        "LOCALAPPDATA", Path.home() / ".local" / "share")) / "WorkflowComposer",
        help="каталог SQLite и данных приложения")
    parser.add_argument("--bind-ocr", nargs=2, metavar=("PROJECT", "HELPER"),
                        help="привязать локальный SSH-адаптер к проекту по пути")
    parser.add_argument("--notify-ocr", metavar="PROJECT",
                        help="принять текст уведомления OCR из stdin для локального проекта")
    args = parser.parse_args()
    if args.install_pi:
        import shutil
        import subprocess
        from .pi_runner import SDK
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            parser.error("Установите Node.js 22.19+ с npm.")
        raise SystemExit(subprocess.call([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=SDK))
    if not 0 <= args.port <= 65535:
        parser.error("--port должен быть от 0 до 65535")
    if args.bind_ocr or args.notify_ocr:
        from . import projects, ocr_source
        from .store import Store
        path = Path(args.bind_ocr[0] if args.bind_ocr else args.notify_ocr).expanduser().resolve()
        db = args.data_dir.expanduser() / "composer.sqlite3"
        if not db.is_file():
            parser.error("Проверьте --data-dir и сначала откройте проект в Composer.")
        store = Store(db)
        pid = next((p["id"] for p in projects.list_projects(store) if Path(p["path"]).resolve()==path), None)
        if not pid:
            parser.error("Проект не зарегистрирован в выбранном каталоге Composer")
        try:
            if args.bind_ocr:
                ocr_source.bind(store, pid, Path(args.bind_ocr[1]).expanduser())
                print("Адаптер OCR привязан. Соединение с сервером не выполнялось.")
            else:
                import sys
                text = sys.stdin.buffer.read(64001).decode("utf-8-sig")
                receipt=ocr_source.forward(args.port,pid,text,receipt=True)
                print("Уведомление принято",receipt["id"],receipt["status"])
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        return
    from .server import create_server
    try:
        server = create_server(data_dir=args.data_dir.expanduser(), port=args.port)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Не удалось запустить Workflow Composer: {exc}\n")
    with server:
        print(f"Workflow Composer: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
