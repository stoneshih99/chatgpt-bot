"""Persistent execution stop for the single local workspace."""
import asyncio

from fastapi import HTTPException

from . import workspace as ws


def ensure_open(check):
    if check.stopped:
        raise HTTPException(409, "工作台已全域停止。請先解除停止，再重新確認用量或執行工作。")


def routes(router, path, check, running, lock):
    with ws.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS execution_control (
            id INTEGER PRIMARY KEY CHECK(id=1), stopped INTEGER NOT NULL DEFAULT 0)""")
        db.execute("INSERT OR IGNORE INTO execution_control(id) VALUES(1)")
        check.stopped = bool(db.execute("SELECT stopped FROM execution_control").fetchone()[0])
    changing = asyncio.Lock()

    @router.post("/control/stop")
    async def stop():
        async with changing:
            with ws.connect(path) as db:
                db.execute("UPDATE execution_control SET stopped=1")
                paused = db.execute("UPDATE routines SET enabled=0 WHERE enabled=1").rowcount
                revoked = db.execute("""UPDATE tool_requests SET status='revoked',finished_at=unixepoch(),
                    error='已全域停止，請重新送審。' WHERE status='pending'""").rowcount
            check.stopped = True
            check.enabled = False
            check.disconnect_gemini()
            check.scheduled_grants.clear()
            jobs = list(running.values())
            # Let registered workers enter their cleanup blocks. Each checks the stop
            # before starting a request. Do not release the stop while they unwind.
            if jobs:
                await asyncio.sleep(0)
                for job in jobs:
                    if not job.cancelling() and not job.done():
                        job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
            return {"stopped": True, "paused": paused, "revoked": revoked, "jobs": len(jobs)}

    @router.post("/control/resume")
    async def resume():
        # A pending Gemini connection must observe the stop before a resume.
        if changing.locked() or running or lock.locked():
            raise HTTPException(409, "請等候所有工作停止。")
        with ws.connect(path) as db:
            db.execute("UPDATE execution_control SET stopped=0")
        check.stopped = False
        return {"stopped": False}
