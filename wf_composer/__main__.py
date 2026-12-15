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
