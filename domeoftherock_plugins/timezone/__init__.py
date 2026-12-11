"""Timezone plugin (design 3). Implemented in M6."""

from domeoftherock.plugin import Command, Context


class TimezonePlugin:
    name = "timezone"

    async def run(self, ctx: Context) -> None:
        async for message in ctx.inbox():
            if isinstance(message, Command):
                message.reply(ok=False, errors=["not implemented yet (M6)"])
