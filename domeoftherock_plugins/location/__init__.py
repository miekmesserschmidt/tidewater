"""Location plugin (design 2). Implemented in M5."""

from domeoftherock.plugin import Command, Context


class LocationPlugin:
    name = "location"

    async def run(self, ctx: Context) -> None:
        async for message in ctx.inbox():
            if isinstance(message, Command):
                message.reply(ok=False, errors=["not implemented yet (M5)"])
