# SPDX-License-Identifier: Apache-2.0
"""Trace the route to one node, and print the signal of each hop.

Run it with ``python trace_route.py Alice``. A trace transmits one packet. The program
ends with the exit status that ``meshterm trace`` gives for the same result.
"""

import asyncio
import sys

from meshterm.api import Error, Session


def label(node: dict) -> str:
    """Return the name of a node, or its hash when it has no name."""
    return node["name"] or node["hash"]


async def main(target: str) -> int:
    """Trace the route to ``target``, print it, and return the exit status."""
    async with Session() as mesh:
        trace = await mesh.run("trace", target=target)
    if trace.nothing_to_report:
        print(f"{target} did not answer")
        return trace.exit_code
    for edge in trace.data["edges"]:
        print(f"{label(edge['from'])} -> {label(edge['to'])}: {edge['snr_db']} dB")
    print(f"{trace.data['hops']} hops in {trace.data['rtt_ms']} ms")
    for note in trace.notes:
        print(note)
    return trace.exit_code


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python trace_route.py NAME")
    try:
        sys.exit(asyncio.run(main(sys.argv[1])))
    except Error as error:
        print(error, file=sys.stderr)
        sys.exit(error.exit_code)
