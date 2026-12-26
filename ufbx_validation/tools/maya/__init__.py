from ufbx_validation.driver import Tool, Context, Stage

class Maya(Tool):
    async def run(self, ctx: Context, stage: Stage):
        raise NotImplementedError

def create_tool(config):
    return Maya(config)
