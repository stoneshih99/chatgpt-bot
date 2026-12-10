import os
import stat

import pytest

from app import desks, workspace as ws
from app.main import ORIGIN


def post(c, endpoint, **data):
    return c.post("/api/"+endpoint, json=data, headers={"Origin": ORIGIN, "X-CSRF": c.app.state.check.csrf})


def get(c, path, project=""):
    response = c.get("/api/"+path, params={"project":project})
    assert response.is_success, response.text
    return response.json()


def owners(c, project):
    ids = [b["id"] for b in get(c, "bots")["bots"][1:3]]
    for bid in ids:
        assert post(c, "bots/"+bid, project=project).is_success
    return ids


def test_files_follow_owner_and_project_and_copy_only_on_request(web, tmp_path):
    c = web[0]
    first, second = owners(c, "A")
    base = "desks/"+first
    data = {"name":"收件匣.md", "project":"A", "text":"  原始資料\n"}
    fid = post(c, base, **data).json()["id"]
    path, wrong = base+"/"+fid, "desks/"+second+"/"+fid
    desks.initialize(tmp_path/"state.sqlite3")
    files = get(c, base, "A")["files"]
    assert len(files) == 1 and "text" not in files[0]
    assert not get(c, "desks/"+second, "A")["files"]
    assert not get(c, "library", "A")["files"]
    assert not (tmp_path/"workspaces").exists()
    assert c.get("/api/"+wrong, params={"project":"A"}).status_code == 404
    selection = {"project":"A", "version":1}
    assert post(c, wrong, **data, version=1).status_code == 409
    for action in ("/share", "/export", "/delete"):
        assert post(c, wrong+action, **selection).status_code in (404,409)
    assert post(c, "bots/"+first, project="a").is_success
    assert c.get("/api/"+path, params={"project":"A"}).status_code == 409
    assert not get(c, base, "a")["files"]
    assert post(c, path+"/share", **selection).status_code == 409
    assert post(c, base, **(data | {"project":"a"})).is_success
    assert post(c, "bots/"+first, project="A").is_success
    shared = post(c, path+"/share", **selection).json()["id"]
    assert post(c, path+"/share", **selection).status_code == 409
    assert get(c, "library/files/"+shared, "A")["text"] == data["text"]
    assert post(c, path, **(data | {"text":"private edit"}), version=1).json()["version"] == 2
    assert get(c, path, "A")["text"] == "private edit"
    assert get(c, "library/files/"+shared, "A")["text"] == data["text"]
    for action in ("/share", "/export", "/delete"):
        assert post(c, path+action, **selection).status_code == 409
    assert post(c, path+"/delete", project="A", version=2).is_success
    assert not get(c, base, "A")["files"]
    assert get(c, "library/files/"+shared, "A")["text"] == data["text"]


def test_export_is_separate_non_executable_per_bot_project_and_version(web, tmp_path):
    c = web[0]
    first, second = owners(c, "")
    content = "  保留空白\n"
    exports = []
    for bot, project in ((first, ""), (second, ""), (first, "../案例/目錄")):
        assert post(c, "bots/"+bot, project=project).is_success
        base = "desks/"+bot
        fid = post(c, base, project=project, name="文件.txt", text=content).json()["id"]
        key, args = base+"/"+fid, {"project":project, "version":1}
        if not project:
            assert post(c, key+"/share", **args).status_code == 409
        result = post(c, key+"/export", **args)
        assert result.is_success, result.text
        path = tmp_path/result.json()["path"]
        assert path.resolve().is_relative_to((tmp_path/"workspaces").resolve())
        assert path.suffix == ".txt" and path.read_text() == content
        if os.name != "nt":
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
        path.write_text("outside edit")
        assert get(c, key, project)["text"] == content
        newer = tmp_path/post(c, key+"/export", **args).json()["path"]
        assert newer.parent == path.parent and newer != path and newer.read_text() == content
        assert path.read_text() == "outside edit"
        exports.append(path)
    assert len({p.parent for p in exports}) == 3
    assert exports[0].parent.parent == exports[2].parent.parent
    assert post(c, "bots/"+first, status="archived").is_success
    assert post(c, key+"/export", **args).status_code == 409
    name = get(c, "bots/"+first)["bot"]["name"]
    assert post(c, "bots/"+first+"/delete", confirm=name).is_success
    with ws.connect(tmp_path/"state.sqlite3") as db:
        assert not db.execute("SELECT 1 FROM desk_files WHERE bot_id=?", (first,)).fetchone()
    assert all(p.is_file() for p in exports)


def test_bad_input_links_and_restored_names_never_write_outside_workspace(web, tmp_path):
    c = web[0]
    bot, _ = owners(c, "")
    base = "desks/"+bot
    data = {"project":"", "name":"note.txt", "text":"one"}
    for patch in ({"name":"../note.txt"}, {"name":"task.py"}, {"path":"other"}, {"text":"a\0b"}):
        assert post(c, base, **(data | patch)).status_code == 422
    fid = post(c, base, **data).json()["id"]
    key = base+"/"+fid+"/export"
    args = {"project":"", "version":1}
    assert post(c, key, **args, path="another").status_code == 422
    assert c.post("/api/"+key, json=args, headers={"Origin": ORIGIN}).status_code == 403
    out = tmp_path/post(c, key, **args).json()["path"]
    destination = tmp_path/"unrelated"
    destination.mkdir()
    for parent in (out.parent, out.parent.parent, tmp_path/"workspaces"):
        moved = parent.with_name(parent.name+".bak")
        parent.rename(moved)
        try:
            try:
                parent.symlink_to(destination, target_is_directory=True)
            except OSError:
                pytest.skip("Directory symlinks are unavailable on this host")
            assert post(c, key, **args).status_code == 409
            assert not list(destination.iterdir())
        finally:
            if parent.is_symlink():
                parent.unlink()
            moved.rename(parent)
    with ws.connect(tmp_path/"state.sqlite3") as db:
        db.execute("UPDATE desk_files SET name='../bad.txt' WHERE id=?", (fid,))
    assert post(c, key, **args).status_code == 422
    assert [p for p in (tmp_path/"workspaces").rglob("*") if p.is_file()] == [out]
