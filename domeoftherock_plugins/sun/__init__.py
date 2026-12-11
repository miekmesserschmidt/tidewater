"""Sun plugin (design 5). Implemented in M7."""

from domeoftherock.plugin import Command, Context


class SunPlugin:
    name = "sun"

    async def run(self, ctx: Context) -> None:
        async for message in ctx.inbox():
            if isinstance(message, Command):
                message.reply(ok=False, errors=["not implemented yet (M7)"])
