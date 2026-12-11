"""Weather plugin (design 4). Implemented in M8."""

from domeoftherock.plugin import Command, Context


class WeatherPlugin:
    name = "weather"

    async def run(self, ctx: Context) -> None:
        async for message in ctx.inbox():
            if isinstance(message, Command):
                message.reply(ok=False, errors=["not implemented yet (M8)"])
