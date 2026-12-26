from ufbx_validation.driver import Context
from dataclasses import dataclass
import os
import json
import itertools
import re

@dataclass
class IndexOptions:
    force: bool = False
    reset: bool = False

def index_file_worker(ctx: Context, path: str, stat):
    import ufbx

    ctx.section("load file")
    scene = ufbx.load_file(ctx.path_to_physical(path))

    ctx.section("classify file")
    info = {
        "size": stat.st_size,
        "memory": scene.metadata.result_memory_used,
        "mesh_count": len(scene.meshes),
        "anim_count": len(scene.anim_stacks),
    }
    return info

def to_slug(path: str, n: int):
    base = os.path.splitext(os.path.basename(path))[0]
    base = re.sub(r"([a-z])([A-Z])", r"\1-\2", base)
    base = base.lower()
    base = re.sub(r"[^a-z0-9]+", "-", base)
    base = base.lstrip("-")[:24].rstrip("-") or "file"

    return base if n == 0 else f"{base}-{n}"

async def index_file(ctx: Context, path: str, options: IndexOptions):
    stat = os.stat(ctx.path_to_physical(path))
    if not options.force:
        prev_row = ctx.query(
            """
            SELECT mtime, size
            FROM source_file
            WHERE path = ?1
            """,
            (path,),
        ).fetchone()
        if prev_row == (stat.st_mtime_ns, stat.st_size):
            return

    info = await ctx.spawn_thread(index_file_worker, path, stat)

    info_json = json.dumps(info)
    with ctx.transaction() as db:
        prev_slug = db.execute(
            """
            SELECT slug
            FROM source_file
            WHERE path = ?1
            """,
            (path, )
        ).fetchone()

        slug = None
        if prev_slug:
            slug = prev_slug[0]

        n = 0
        while not slug:
            maybe_slug = to_slug(path, n)

            exists = db.execute(
                """
                SELECT 1
                FROM source_file
                WHERE slug = ?1
                """,
                (maybe_slug, )
            ).fetchone()
            if not exists:
                slug = maybe_slug
                break
            n += 1

        db.execute(
            """
            INSERT INTO source_file (path, slug, mtime, size, info)
            VALUES (?1, ?2, ?3, ?4, ?5)
            ON CONFLICT(path) DO UPDATE SET
                mtime = excluded.mtime,
                size = excluded.size,
                info = excluded.info,
                result = NULL
            """,
            (path, slug, stat.st_mtime_ns, stat.st_size, info_json)
        )

        if prev_slug:
            db.execute("DELETE FROM source_thumbnail WHERE path = ?1", (path,))

@dataclass
class IndexDatasetInfo:
    file_count: int
    error_count: int

async def index_dataset(ctx: Context, name: str, options: IndexOptions) -> IndexDatasetInfo:
    dataset = ctx.driver.datasets[name]
    tasks = []

    for root, dirs, files in os.walk(dataset.root):
        for file in files:
            if not file.lower().endswith(".fbx"):
                continue

            relative = os.path.relpath(os.path.join(root, file), dataset.root).replace("\\", "/")
            if dataset.should_ignore(relative):
                continue

            path = f"{name}:/" + relative
            tasks.append((path, ctx.spawn(index_file, path, options, name=path)))

    error_count = 0
    for path, task in tasks:
        try:
            await task
        except Exception as e:
            error_count += 1
            phys = ctx.path_to_physical(path)
            ctx.log_error(f"Failed to index '{phys}': {e}")
    return IndexDatasetInfo(file_count=len(tasks), error_count=error_count)

async def index_project(ctx: Context, options: IndexOptions) -> dict[str, IndexDatasetInfo]:
    if options.reset:
        with ctx.transaction() as db:
            db.execute("DELETE FROM source_file")

    tasks = {
        name: ctx.spawn(index_dataset, name, options, name=name)
        for name in ctx.driver.datasets
    }
    return {name: await task for name, task in tasks.items()}

