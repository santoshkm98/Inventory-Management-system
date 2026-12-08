r"""Developer commands. Usage: python tasks.py run | test | lint | seed [--fresh] | sample-mail

Run it with the project's virtual environment: .venv\Scripts\python tasks.py <command>
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent


def run(args: list[str]) -> int:
    """Start the API with auto-reload on http://127.0.0.1:8000 (docs at /docs)."""
    cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--reload",
           "--host", "127.0.0.1", "--port", "8000"]
    return subprocess.call(cmd + args, cwd=BACKEND)


def test(args: list[str]) -> int:
    """Run the tests. Every test uses its own temporary database."""
    return subprocess.call([sys.executable, "-m", "pytest", *args], cwd=BACKEND)


def lint(args: list[str]) -> int:
    """Check the code style and common mistakes with ruff."""
    return subprocess.call([sys.executable, "-m", "ruff", "check", ".", *args], cwd=BACKEND)


def seed(args: list[str]) -> int:
    """Load demo data: an invented catalogue shaped like the client's. Use --fresh to move
    any existing database aside first.

    Use --demo to give every demo user the same known password (for the login page).
    Use --from-excel <folder> to build the parts, vendors, assemblies and forecasts from your
    Excel files (read from the folder, never copied into the project). Stock is invented.
    """
    from app import config, db, importer
    from app import seed as seed_module
    from app.timeutil import now_ist

    folder = None
    if "--from-excel" in args:
        at = args.index("--from-excel")
        if at + 1 >= len(args):
            print("Give the folder with the Excel files: --from-excel <folder>")
            return 1
        folder = args[at + 1]
        if not Path(folder).is_dir():
            print(f"The folder {folder} does not exist.")
            return 1
    path = config.db_path()
    if "--fresh" in args and path.exists():
        backup = path.with_name(f"{path.name}.bak-{now_ist():%Y%m%d%H%M%S}")
        path.rename(backup)
        print(f"Moved the old database to {backup.name}")
    db.reset_engines()
    db.init_db()
    passwords = None
    if "--demo" in args:
        passwords = {email: seed_module.DEMO_PASSWORD for _name, email, _role in
                     seed_module.USER_ROWS}
    with db.new_session() as session:
        try:
            if folder:
                creds = seed_module.seed_from_excel(session, folder, passwords=passwords)
            else:
                creds = seed_module.seed_demo(session, passwords=passwords)
        except seed_module.SeedError as error:
            print(error, "Run: python tasks.py seed --fresh")
            return 1
        except importer.ImportProblem as error:
            print(error)
            return 1
    print(f"Database: {path}\n")
    print(seed_module.format_credentials(creds))
    return 0


def sample_mail(args: list[str]) -> int:
    """Write made-up vendor mail into test-inbox/ for trying the supplier inbox. It is built
    from the open orders and quote requests in your database, with dates from today.
    """
    from app import db
    from app import sample_mail as samples
    from app.timeutil import now_ist

    db.init_db()
    with db.new_session() as session:
        mails = samples.build(session, now_ist())
    folder = BACKEND.parent / "test-inbox"
    for path in samples.write(mails, folder):
        print(path.name)
    print(f"\n{len(mails)} messages written to {folder}")
    missing = [n for n in samples.NAMES if n not in {m.name for m in mails}]
    if missing:
        print(f"Skipped, nothing open to build them from: {', '.join(missing)}")
    return 0


COMMANDS = {"run": run, "test": test, "lint": lint, "seed": seed, "sample-mail": sample_mail}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(__doc__)
        return 2
    return COMMANDS[argv[0]](argv[1:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
