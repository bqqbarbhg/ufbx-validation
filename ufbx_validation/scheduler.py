from ufbx_validation.driver import Context
from dataclasses import dataclass
import json
import os
import asyncio

processing = set()

@dataclass
class Case:
    path: str
    slug: str
    info: object

def get_next_case(ctx: Context):
    cursor = ctx.query(
        """
        SELECT path, slug, info
        FROM source_file
        WHERE result IS NULL
        ORDER BY slug
        """
    )

    for path, slug, info in cursor:
        if path in processing:
            continue
        return Case(path, slug, json.loads(info))
    return None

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

async def process_project(ctx: Context):
    max_parallel = os.process_cpu_count() or 1

    while True:
        while len(processing) >= max_parallel:
            await asyncio.sleep(0.1)

        case = get_next_case(ctx)
        if not case:
            break

        processing.add(case.path)
        ctx.spawn(process_case, case, name=case.slug)
