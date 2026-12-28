"""Build a source ZIP for a fresh installation, without local state or project notes."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "README.md", "pyproject.toml", "uv.lock", ".gitignore",
    "Install.command", "Install.cmd", "Install.desktop", "tools/install.py", "tools/package.py",
    "tools/gui.py", "tools/gui.qss", "tools/art/brand.svg", "tools/art/local.svg", "tools/art/vm.svg", "tools/art/connect.svg",
    "tests/test_installer_gui.py",
    "deploy/uv.sh", "deploy/vm.sh", "tests/test_install.py",
    "docs/INSTALL_LOCAL.md", "docs/INSTALL_VM.md", "deploy/doremi.service",
    "docs/BOT_MODELS.md", "docs/ARCHITECTURE.md", "docs/USER_GUIDE.md",
    "docs/guide/github-sync.png", "docs/guide/github-conflict.png",
    "docs/guide/sync.png", "docs/guide/sync-connect.png",
    "docs/guide/agent-skills.png", "docs/guide/agent-skills-confirm.png",
    "docs/AGENT_TASKS.md", "docs/guide/agent-create.png", "docs/guide/agent-confirm.png", "docs/guide/agent-result.png",
    "docs/guide/gemini.png", "docs/guide/gemini-model.png",
    "docs/guide/approval.png", "docs/guide/archive.png", "docs/guide/billing.png",
    "docs/guide/blocked.png", "docs/guide/board.png", "docs/guide/bot-create.png",
    "docs/guide/chat-model.png", "docs/guide/connect.png", "docs/guide/grok-entry.png",
    "docs/guide/grok-preview.png", "docs/guide/handoff.png", "docs/guide/install-local.png",
    "docs/guide/install-vm.png", "docs/guide/limits.png", "docs/guide/maintenance.png",
    "docs/guide/memory.png", "docs/guide/notifications.png", "docs/guide/project.png",
    "docs/guide/discussion-mention.png", "docs/guide/discussion-result.png",
    "docs/guide/report.png", "docs/guide/room-result.png", "docs/guide/room-send.png",
    "docs/guide/routine-time.png", "docs/guide/routine.png", "docs/guide/stop.png",
    "docs/guide/task-confirm.png", "docs/guide/task-create.png", "docs/guide/task-queued.png",
    "docs/guide/task-running.png", "docs/guide/workbench.png",
    "app/__init__.py", "app/api.py", "app/main.py", "app/subscription.py",
    "app/drive.py", "app/sync.py", "app/snapshots.py", "tests/test_sync.py",
    "app/github.py", "app/gitdata.py", "app/gitsync.py", "app/static/github.js", "tests/test_github.py",
    "app/static/sync.css", "app/static/sync.js", "docs/SYNC.md",
    "app/profiles.py", "tests/test_profiles.py",
    "app/agent.py", "app/static/agent.js", "tests/test_agent.py",
    "app/gemini.py", "tests/test_gemini.py",
    "app/limits.py", "app/usage_store.py", "tests/test_limits.py", "tests/test_drafts.py",
    "app/control.py", "tests/test_control.py", "app/desks.py", "tests/test_desks.py",
    "app/notifications.py", "app/static/notifications.js", "app/static/notifications.css",
    "tests/test_notifications.py", "docs/NOTIFICATIONS.md",
    "app/codex_review.py", "tests/test_codex_review.py", "docs/CODEX_REVIEW.md",
    "app/discussion.py", "tests/test_discussion.py",
    "app/operations.py", "app/static/operations.js", "app/static/operations.css", "tests/test_operations.py",
    "app/grok.py", "app/static/grok.js", "app/static/grok-roster.txt", "app/static/grok-agent.txt",
    "tests/test_grok.py",
    "app/library.py", "app/static/library.js", "app/static/library.css", "tests/test_library.py",
    "app/actions.py", "app/static/actions.js", "app/static/actions.css", "tests/test_actions.py",
    "tools/maintenance.py", "tests/test_maintenance.py",
    "docs/MAINTENANCE.md", "docs/LIBRARY.md", "docs/TOOLS.md", "docs/COLLABORATION.md",
    "app/tasks.py", "app/static/tasks.js", "app/static/tasks.css", "tests/test_tasks.py", "tests/test_bot_models.py",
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
    print("SHA-256", sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
