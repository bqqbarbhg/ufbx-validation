import json
import os

from aiohttp import web

from ufbx_validation.driver import Driver, Stage

def serve_http(driver: Driver, port: int):
    web_root = os.path.join(os.path.dirname(__file__), "web")

    async def index(request):
        return web.FileResponse(os.path.join(web_root, "index.html"))

    async def stages(request):
        def stage_json(stage: Stage):
            return {
                "name": stage.name
            }

        return web.json_response([stage_json(s) for s in driver.stages.values()])

    async def source_files(request):
        rows = driver.db.execute("SELECT path, slug, mtime, size, info FROM source_file ORDER BY path")
        return web.json_response([
            dict(path=path, slug=slug, mtime=mtime, size=size, info=json.loads(info))
            for path, slug, mtime, size, info in rows
        ])

    app = web.Application()
    app.router.add_get("/api/stages", stages)
    app.router.add_get("/api/source-files", source_files)
    app.router.add_get("/", index)
    app.router.add_static("/", web_root)
    print(f"Starting server at http://127.0.0.1:{port}/", flush=True)
    web.run_app(app, host="127.0.0.1", port=port, print=None)
