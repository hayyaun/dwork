"""Run in an isolated D-Bus session; service must be activated via .service metadata."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys

from dbus_next.aio import MessageBus

BUS = "io.github.hayyaun.dwork.KRunner"
OBJECT = "/runner"
INTERFACE = "org.kde.krunner1"


async def main():
    dwork, receipt = sys.argv[1:]
    path = Path(receipt)
    original = subprocess.check_output([dwork, "list", "--json"])
    bus = await MessageBus().connect()
    try:
        intro = await bus.introspect(BUS, OBJECT)
        obj = bus.get_proxy_object(BUS, OBJECT, intro)
        iface = obj.get_interface(INTERFACE)
        actions = await iface.call_actions()
        assert {row[0] for row in actions} == {"open", "up", "switch", "down"}, actions
        assert await iface.call_match("unrelated") == []
        atlas, beacon = await iface.call_match("dwork")
        assert atlas[1] == "Atlas" and beacon[1] == "Beacon", (atlas, beacon)
        assert "Host only" in atlas[5]["subtext"].value
        assert "0/0 containers" in atlas[5]["subtext"].value
        assert [m[1] for m in await iface.call_match("dwork beacon")] == ["Beacon"]
        # Unrecognized actions and forged/stale IDs cannot launch a terminal.
        await iface.call_run(atlas[0], "switch --yes")
        await iface.call_run("0" * 64, "switch")
        assert not path.exists()
        await iface.call_run(beacon[0], "switch")
        for _ in range(50):
            if path.exists() and path.stat().st_size:
                break
            await asyncio.sleep(0.05)
        args, leaked = json.loads(path.read_text())
        assert "--activate" in args and "switch" in args and args[-1] == beacon[0], args
        assert not leaked
        after = subprocess.check_output([dwork, "list", "--json"])
        assert original == after
    finally:
        bus.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
