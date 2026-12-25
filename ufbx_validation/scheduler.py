from ufbx_validation.driver import Context
from dataclasses import dataclass
import json
import os
import asyncio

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

async def process_case(ctx: Context, case: Case):
    try:
        result = {}

        result_json = json.dumps(result)
        with ctx.transaction() as db:
            db.execute(
                """
                UPDATE source_file
                SET result = ?2
                WHERE path = ?1
                """,
                (case.path, result_json)
            )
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
