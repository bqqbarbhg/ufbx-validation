import json
import sqlite3
from pathlib import Path

from aiohttp import web

from ufbx_validation.driver import Driver, Stage

def serve_http(driver: Driver, port: int):
    web_root = Path(__file__).parent / "web"
    data_path = Path(driver.data_path)
    db_path = data_path / "ufbx_validation.db"
    db_uri = db_path.as_uri() + "?mode=ro"
    db = sqlite3.connect(db_uri, uri=True, isolation_level=None)
    db.execute("PRAGMA query_only = ON")

    async def index(request):
        return web.FileResponse(web_root / "index.html")

    async def stages(request):
        def stage_json(stage: Stage):
            return {
                "name": stage.name,
                "hidden": stage.config.get("hidden", False),
            }

        return web.json_response([stage_json(s) for s in driver.stages.values()])

    async def source_files(request):
        rows = db.execute("SELECT path, slug, mtime, size, info FROM source_file ORDER BY path")
        snapshots = {}
        for path, stage in db.execute("SELECT path, stage FROM source_thumbnail"):
            snapshots.setdefault(path, []).append(stage)

        return web.json_response([
            dict(path=path, slug=slug, mtime=mtime, size=size, info=json.loads(info),
                snapshots=snapshots.get(path, []))
            for path, slug, mtime, size, info in rows
        ])

    def image_key(request):
        slug = request.match_info["slug"]
        stage_name = request.match_info["stage"]
        if stage_name not in driver.stages:
            raise web.HTTPNotFound()
        return slug, stage_name

    async def snapshot(request):
        slug, stage_name = image_key(request)
        cases = (data_path / "cases").resolve()
        image = (cases / slug / stage_name / "snapshot.png").resolve()
        if not image.is_relative_to(cases) or not image.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(image)

    async def thumbnail(request):
        row = db.execute(
            """
            SELECT thumbnail
            FROM source_thumbnail
            JOIN source_file ON source_file.path = source_thumbnail.path
            WHERE source_file.slug = ?1 AND source_thumbnail.stage = ?2
            """,
            image_key(request),
        ).fetchone()
        if row is None:
            raise web.HTTPNotFound()

        return web.Response(body=row[0], content_type="image/png")

    async def close_database(app):
        db.close()

    app = web.Application()
    app.router.add_get("/api/stages", stages)
    app.router.add_get("/api/source-files", source_files)
    app.router.add_get("/api/snapshot/{slug}/{stage}", snapshot)
    app.router.add_get("/api/thumbnail/{slug}/{stage}", thumbnail)
    app.router.add_get("/", index)
    app.router.add_static("/", web_root)
    app.on_cleanup.append(close_database)
    print(f"Starting server at http://127.0.0.1:{port}/", flush=True)
    web.run_app(app, host="127.0.0.1", port=port, print=None)
