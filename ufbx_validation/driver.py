import importlib
import sqlite3
import os
import asyncio
from concurrent.futures import ThreadPoolExecutor
import sys
import re
from abc import ABC, abstractmethod
import shlex
from dataclasses import dataclass

def create_tool(name: str, config):
    module = importlib.import_module(f"ufbx_validation.tools.{name}")
    return module.create_tool(config)

class Dataset:
    name: str
    root: str
    ignore_files: set[str]
    ignore_patterns: list[re.Pattern]

    def __init__(self, name: str, config):
        self.name = name
        self.root = config["root"]
        self.ignore_files = set(config.get("ignore_files", []))
        self.ignore_patterns = [re.compile(pattern) for pattern in config.get("ignore_patterns", [])]

    def should_ignore(self, path: str):
        if path in self.ignore_files:
            return True
        if any(p.search(path) for p in self.ignore_patterns):
            return True
        return False

@dataclass
class ToolOptions:
    case_path: str
    stage_path: str

@dataclass
class ToolResult:
    output: str = ""
    exitcode: int | None = None
    success: bool = False
    timed_out: bool = False
    data: object = None

class Tool(ABC):
    semaphore: asyncio.Semaphore

    def __init__(self, config):
        self.semaphore = asyncio.Semaphore(config.get("max_parallel", 128))

    @abstractmethod
    async def run(self, ctx: "Context", stage: "Stage", opts: ToolOptions) -> ToolResult:
        ...

class Stage:
    name: str
    tool: Tool
    config: object
    steps: list

    def __init__(self, name: str, tool: Tool, config):
        self.name = name
        self.tool = tool
        self.config = config
        self.steps = config.get("steps", [])

class Task:
    name: str
    handle: asyncio.Task
    subtasks: list["Task"]

    def __init__(self, name):
        self.handle = None

class Driver:
    verbose: bool
    data_path: str
    datasets: dict[str, Dataset]
    tools: dict[str, Tool]
    stages: dict[str, Stage]
    db: sqlite3.Connection
    thread_pool: ThreadPoolExecutor

    def __init__(self, config_root, config, verbose):
        global_config = config["config"]

        self.verbose = verbose
        self.data_path = os.path.abspath(os.path.join(config_root, global_config["data_path"]))

        os.makedirs(self.data_path, exist_ok=True)
        db_path = os.path.join(self.data_path, "ufbx_validation.db")

        self.datasets = { k: Dataset(k, v) for k, v in config.get("dataset", {}).items() }
        self.tools = { k: create_tool(k, v) for k, v in config.get("tool", {}).items() }
        self.stages = { k: Stage(k, self.tools[v["tool"]], v) for k, v in config.get("stage", {}).items() }
        self.db = sqlite3.connect(db_path, autocommit=True)
        self.thread_pool = ThreadPoolExecutor(thread_name_prefix="ufbx_validation")

        self.db.execute("PRAGMA journal_mode=WAL;")
        self.db.execute("PRAGMA foreign_keys=ON;")
        self.db.autocommit = False

    def spawn(self, func, *args, name=""):
        ctx = Context(self, None, func.__name__, name)
        return run_task(ctx, func, *args)

    def execute(self, func, *args, **kwargs):
        task = self.spawn(func, *args, **kwargs)
        return asyncio.run(task)

class Context:
    driver: Driver
    parent: "Context | None"
    children: list[asyncio.Future]
    func_name: str
    arg_name: str

    def __init__(self, driver: Driver, parent: "Context | None", func_name: str, arg_name: str):
        self.driver = driver
        self.parent = parent
        self.func_name = func_name
        self.arg_name = arg_name
        self.children = []

    def path_to_physical(self, path: str):
        mount, relative = path.split(":/", 1)
        return os.path.join(self.driver.datasets[mount].root, relative).replace("\\", "/")

    def section(self, line: str):
        pass

    def log_global(self, line: str):
        print(line)

    def log_error(self, line: str):
        print(f"{self.full_name}: {line}", file=sys.stderr)

    def spawn(self, func, *args, name=""):
        ctx = Context(self.driver, self, func.__name__, name)
        task = asyncio.create_task(run_task(ctx, func, *args))
        self.children.append(task)
        return task

    def spawn_thread(self, func, *args, name=""):
        loop = asyncio.get_running_loop()
        ctx = Context(self.driver, self, func.__name__, name)
        future = loop.run_in_executor(self.driver.thread_pool, run_thread, ctx, func, *args)
        self.children.append(future)
        return future

    async def spawn_process(self, exe, argv, cwd=None, timeout=None, log_path=None):
        # Throttle these by tool?

        if self.driver.verbose:
            cmdline = shlex.join([exe, *argv])
            print(f"{cwd or ''}$ {cmdline}")

        process = await asyncio.create_subprocess_exec(
            exe, *argv, cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        communication = asyncio.create_task(process.communicate())
        try:
            _, pending = await asyncio.wait([communication], timeout=timeout)
            timed_out = bool(pending)
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            output, _ = await communication

        if log_path is not None:
            with open(log_path, "wb") as log:
                log.write(output)
            output = b""

        return ToolResult(
            exitcode=process.returncode,
            output=output.decode("utf-8", errors="replace"),
            success=not timed_out and process.returncode == 0,
            timed_out=timed_out,
        )

    def query(self, sql: str, params = tuple()) -> sqlite3.Cursor:
        return self.driver.db.execute(sql, params)

    def transaction(self) -> sqlite3.Connection:
        return self.driver.db

    @property
    def debug_name(self):
        if self.arg_name:
            return f"{self.func_name}({self.arg_name})"
        else:
            return self.func_name

    @property
    def full_name(self):
        if self.parent:
            return f"{self.parent.full_name} > {self.debug_name}"
        else:
            return self.debug_name

async def run_task(ctx: Context, func, *args):
    if ctx.driver.verbose:
        print(f"start {ctx.full_name}")

    try:
        result = await func(ctx, *args)
        if ctx.driver.verbose:
            print(f"OK {ctx.full_name}")
        return result
    except asyncio.CancelledError:
        for child in ctx.children:
            child.cancel()
        raise
    finally:
        if ctx.children:
            await asyncio.gather(*ctx.children, return_exceptions=True)

def run_thread(ctx: Context, func, *args):
    if ctx.driver.verbose:
        print(f"start {ctx.full_name}")

    result = func(ctx, *args)
    if ctx.driver.verbose:
        print(f"OK {ctx.full_name}")
    return result

def execute(driver: Driver, func, *args, **kwargs) -> Task:
    pass
