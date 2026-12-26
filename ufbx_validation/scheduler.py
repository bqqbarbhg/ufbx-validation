from ufbx_validation.driver import Context, ToolOptions, ToolResult
from dataclasses import asdict, dataclass
from io import BytesIO
import json
import os
import asyncio
import shutil
import traceback

from PIL import Image

processing = set()
max_parallel = os.process_cpu_count() or 1

@dataclass
class ProcessOptions:
    force: bool = False

@dataclass
class Case:
    path: str
    slug: str
    info: object

def get_cases(ctx: Context, options: ProcessOptions):
    if options.force:
        cursor = ctx.query(
            """
            SELECT path, slug, info
            FROM source_file
            ORDER BY slug
            """
        )
    else:
        cursor = ctx.query(
            """
            SELECT path, slug, info
            FROM source_file
            WHERE result IS NULL
            ORDER BY slug
            """
        )

    return [Case(path, slug, json.loads(info)) for path, slug, info in cursor]

def soft_copy(src, dst):
    if os.path.exists(dst):
        a = os.stat(src)
        b = os.stat(dst)
        if a.st_size == b.st_size and a.st_mtime_ns == b.st_mtime_ns:
            return

    shutil.copy2(src, dst)

def prepare_case(ctx: Context, case: Case):
    case_path = os.path.join(ctx.driver.data_path, "cases", case.slug)
    os.makedirs(case_path, exist_ok=True)

    with os.scandir(case_path) as entries:
        for entry in entries:
            if entry.name == "source.fbx":
                continue

            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.remove(entry.path)

    case_source = os.path.join(case_path, "source.fbx")
    src_phys = ctx.path_to_physical(case.path)
    soft_copy(src_phys, case_source)
    return case_path

def make_thumbnail(ctx: Context, path):
    with Image.open(path) as image:
        image.thumbnail((128, 128), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

async def process_case(ctx: Context, case: Case):
    driver = ctx.driver

    try:
        result = {}
        thumbnails = []
        case_path = await ctx.spawn_thread(prepare_case, case)

        # TODO: Parallel stage execution if it ever becomes relevant
        for stage in driver.stages.values():
            stage_path = os.path.join(case_path, stage.name)
            os.makedirs(stage_path)
            try:
                tool_opts = ToolOptions(case_path=case_path, stage_path=stage_path)
                async with stage.tool.semaphore:
                    stage_result = await stage.tool.run(ctx, stage, tool_opts)
            except Exception:
                stage_result = ToolResult(data={"error": traceback.format_exc()})

            snapshot_path = os.path.join(stage_path, "snapshot.png")
            if os.path.isfile(snapshot_path):
                thumbnail = await ctx.spawn_thread(make_thumbnail, snapshot_path)
                thumbnails.append((case.path, stage.name, thumbnail))

            result[stage.name] = asdict(stage_result)
            if not stage_result.success:
                print(f"FAIL: {case.slug}/{stage.name}")

        result_json = json.dumps(result)
        with ctx.transaction() as db:
            db.execute("DELETE FROM source_thumbnail WHERE path = ?1", (case.path,))
            db.executemany(
                "INSERT INTO source_thumbnail (path, stage, thumbnail) VALUES (?1, ?2, ?3)",
                thumbnails,
            )
            db.execute(
                """
                UPDATE source_file
                SET result = ?2
                WHERE path = ?1
                """,
                (case.path, result_json)
            )
        ctx.log_global(case.slug)
    finally:
        processing.remove(case.path)

def try_submit_case(ctx: Context, case: Case) -> bool:
    if case.path in processing:
        return False
    if len(processing) >= max_parallel:
        return False

    processing.add(case.path)
    ctx.spawn(process_case, case, name=case.slug)
    return True

async def process_project(ctx: Context, options: ProcessOptions):
    for case in get_cases(ctx, options):
        while not try_submit_case(ctx, case):
            await asyncio.sleep(0.1)
