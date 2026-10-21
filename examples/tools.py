"""
Tool calling as a plain harness loop: the response carries the model's tool
calls, this script runs them, and the results go back attached to the history.
Client never executes a tool itself, so which tools exist, which need the
user's approval and when to stop all stay in the caller's hands.
"""

from typing import Annotated

from pydantic import Field

from llm7shi import Client
from llm7shi.utils import parse_model_args

MAX_ROUNDS = 5


def get_weather(city: Annotated[str, Field(description="City name in English")]) -> dict:
    """Get the current weather for a city."""
    # distinct temperatures, so "which is warmest" needs the results rather than a guess
    temps = {"tokyo": 18, "paris": 14, "cairo": 31}
    return {"city": city, "condition": "sunny", "temp_c": temps.get(city.lower(), 20)}


args = parse_model_args(__doc__)

handlers = {"get_weather": get_weather}
client = Client(model=args.model, tools=[get_weather])
resp = client("Which is warmest right now: Tokyo, Paris or Cairo?")
for _ in range(MAX_ROUNDS):
    if not resp.tool_calls:
        break
    for call in resp.tool_calls:
        handler = handlers.get(call.name)
        try:
            output = handler(**call.arguments) if handler else ValueError(f"unknown tool: {call.name}")
        except Exception as e:  # a failing call is just a result the model can act on
            output = e
        client.add_tool_result(call, output)
    print()
    resp = client()  # no prompt: sends the history with the results

print("\n--- XML History Log ---")
print(client.to_xml().rstrip())
