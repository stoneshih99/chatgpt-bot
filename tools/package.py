"""Build a source ZIP for a fresh installation, without local state or project notes."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "README.md", "pyproject.toml", "uv.lock", ".gitignore",
    "Install.command", "Install.cmd", "Install.desktop", "tools/install.py", "tools/package.py",
    "tools/gui.py", "tools/gui.qss", "tools/art/brand.svg", "tools/art/local.svg", "tools/art/vm.svg",
    "tests/test_installer_gui.py",
    "deploy/uv.sh", "deploy/vm.sh", "tests/test_install.py",
    "docs/INSTALL_LOCAL.md", "docs/INSTALL_VM.md", "deploy/doremi.service",
    "app/__init__.py", "app/api.py", "app/main.py", "app/subscription.py",
    "app/workspace.py", "app/index.html", "app/workspace.html",
    "app/static/workspace.css", "app/static/workspace.js",
    "tests/conftest.py", "tests/test_check.py", "tests/test_workspace.py",
)


def main():
    target = ROOT / "dist" / "chatgpt-bot.zip"
    target.parent.mkdir(exist_ok=True)
    tmp = target.with_suffix(".tmp")
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            path = ROOT / name
            if path.resolve(strict=True) != path or not path.is_file():
                raise ValueError(f"Expected a regular project file: {name}")
            archive.write(path, f"chatgpt-bot/{name}")
    tmp.replace(target)
    print(target)


if __name__ == "__main__":
    main()
