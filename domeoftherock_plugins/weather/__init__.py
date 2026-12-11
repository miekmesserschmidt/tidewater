"""Weather plugin (design 4). Implemented in M8."""


class WeatherPlugin:
    name = "weather"

    async def run(self, ctx) -> None:
        raise NotImplementedError
