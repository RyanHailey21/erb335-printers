"""Lab S1 Pro preflight and diagnostics. No printer motion or calibration writes."""

import hashlib
import io
import json
import math
import re
import time


def _arc(start, end, words, clockwise):
    """Include cardinal extrema of G17 arcs with relative I/J centers."""
    if "R" in words or not ({"I", "J"} & words.keys()):
        raise ValueError("Expected XY arcs with relative I/J")
    cx = start[0] + words.get("I", 0)
    cy = start[1] + words.get("J", 0)
    radius = math.dist(start, (cx, cy))
    if not radius or abs(math.dist(end, (cx, cy)) - radius) > 0.1:
        raise ValueError("Invalid arc radius")
    sign = -1 if clockwise else 1

    def angle(point):
        return sign * math.atan2(point[1] - cy, point[0] - cx)

    origin = angle(start)
    sweep = (angle(end) - origin) % math.tau if start != end else math.tau
    for dx, dy in [(radius, 0), (-radius, 0), (0, radius), (0, -radius)]:
        point = cx + dx, cy + dy
        if (angle(point) - origin) % math.tau <= sweep:
            yield point


def preflight(data, material=None):
    """Inspect PrusaSlicer and Orca/Bambu absolute XYZ, relative E lab files."""
    if not data or b"\0" in data:
        raise ValueError("Expected plain-text G-code")
    header = (data[:65536] + b"\n" + data[-65536:]).decode("utf8", "replace")
    settings = dict(re.findall(r"^; ([\w ]+) = ([^\r\n]+)", header, re.MULTILINE))
    model = re.sub("[^A-Z0-9]", "", settings.get("printer_model", "").upper())
    if (
        model.removeprefix("CREALITY") != "ENDER3S1PRO"
        or float(settings.get("nozzle_diameter", 0)) != 0.4
    ):
        raise ValueError("Expected Ender-3 S1 Pro 0.4 mm slicer metadata")
    kind = settings.get("filament_type")
    if kind not in ("PLA", "PETG") or (material and kind != material):
        raise ValueError(f"Check loaded material against file ({kind})")
    first = float(
        settings.get(
            "first_layer_height", settings.get("initial_layer_print_height", 0)
        )
    )
    if not 0 < first <= 0.4:
        raise ValueError("Check first-layer height")
    if float(settings.get("z_offset", 0)) != 0:
        raise ValueError("Slicer Z offset needs review")
    xy = None
    z = None
    mesh = homed = absolute = relative_e = False
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    travel = lifted = 0.0
    printed = left_first = False
    target = {"bed": 0.0, "tool": 0.0}
    first_heat = None
    word = re.compile(rb"([A-Z])([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
    for n, raw in enumerate(io.BytesIO(data), 1):
        line = raw.partition(b";")[0].strip().upper()
        if not line:
            continue
        cmd = line.split(None, 1)[0]
        if cmd not in (
            b"G0",
            b"G1",
            b"G2",
            b"G3",
            b"G28",
            b"G92",
            b"M420",
            b"M104",
            b"M109",
            b"M140",
            b"M190",
        ):
            if cmd == b"G90":
                absolute, relative_e = True, False
            elif cmd == b"M83":
                relative_e = True
            elif cmd in (
                b"M82",
                b"M206",
                b"M290",
                b"M851",
                b"M500",
                b"M501",
                b"M502",
            ) or (
                cmd not in (b"G4", b"G17", b"G21") and not re.fullmatch(rb"M\d+", cmd)
            ):
                raise ValueError(
                    f"Line {n}: unsupported mode or calibration command {cmd!r}"
                )
            continue
        args = line[len(cmd) :].strip()
        if word.sub(b"", args).strip():
            raise ValueError(f"Line {n}: unsupported parameters")
        pairs = word.findall(args)
        v = {k.decode(): float(val) for k, val in pairs}
        if len(v) != len(pairs) or not all(
            math.isfinite(value) for value in v.values()
        ):
            raise ValueError(f"Line {n}: duplicate or invalid parameters")
        if cmd == b"G28":
            if v or printed:
                raise ValueError(f"Line {n}: expected initial full home")
            homed, mesh, xy, z = True, False, None, None
            continue
        if cmd == b"G92":
            if set(v) != {"E"}:
                raise ValueError(f"Line {n}: unexpected coordinate reset")
            continue
        if cmd == b"M420":
            mesh = homed and v == {"S": 1, "Z": 10}
            if not mesh:
                raise ValueError(f"Line {n}: expected G28 followed by M420 S1 Z10")
            continue
        if cmd.startswith(b"M"):
            key = "tool" if cmd in (b"M104", b"M109") else "bed"
            target[key] = v.get("S", v.get("R", 0.0))
            if not 0 <= target[key] <= {"tool": 300, "bed": 110}[key]:
                raise ValueError(f"Line {n}: check {key} target")
            continue
        if not absolute or not relative_e or not homed:
            raise ValueError(f"Line {n}: expected G28, absolute XYZ and relative E")
        if "Z" in v:
            z = v["Z"]
            if not 0 < z <= 270:
                raise ValueError(f"Line {n}: Z{z} out of range")
        if v.get("E", 0) > 0 and not mesh:
            raise ValueError(
                f"Line {n}: restore mesh with M420 S1 Z10 after G28 before extrusion"
            )
        if not ("X" in v or "Y" in v or cmd in (b"G2", b"G3")):
            continue
        if z is None or (xy is None and not ("X" in v and "Y" in v)):
            raise ValueError(f"Line {n}: unknown position")
        end = (v.get("X", xy[0] if xy else 0), v.get("Y", xy[1] if xy else 0))
        points = [end]
        if cmd in (b"G2", b"G3"):
            if xy is None:
                raise ValueError("Missing arc start")
            points.extend(_arc(xy, end, v, cmd == b"G2"))
        for x, y in points:
            if not (0 <= x <= 220 and 0 <= y <= 220):
                raise ValueError(f"Line {n}: X{x:.3f} Y{y:.3f} outside 220 mm bed")
            for i, a in enumerate((x, y, z)):
                lo[i] = min(lo[i], a)
                hi[i] = max(hi[i], a)
        if v.get("E", 0) > 0:
            if z < first - 0.001:
                raise ValueError(f"Line {n}: extrusion below first layer")
            if abs(z - first) < 0.001 and not printed:
                first_heat = target.copy()
                printed = True
            elif printed and z > first + 0.001:
                left_first = True
        elif xy and not left_first:
            length = math.dist(xy, end)
            if length > 1:
                if z <= first + 0.001:
                    travel += length
                else:
                    lifted += length
        xy = end
    if not printed or not all(first_heat.values()):
        raise ValueError("Missing first layer or heater targets")
    if any(target.values()):
        raise ValueError("Missing heater shutdown")
    duration = re.search(
        r"(?m)^; estimated printing time \(normal mode\) = ([0-9dhms .]+)", header
    )
    grams = re.search(
        r"(?m)^; total filament (?:used|weight) \[g\] [:=] ([0-9.]+)", header
    )
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "estimate": duration[1].strip() if duration else None,
        "filament_g": float(grams[1]) if grams else None,
        "material": kind,
        "first_layer_mm": first,
        "first_targets_c": first_heat,
        "xyz_min": lo,
        "xyz_max": hi,
        "walls": settings.get("perimeters", settings.get("wall_loops")),
        "infill": settings.get("fill_density", settings.get("sparse_infill_density")),
        "low_travel_mm": round(travel, 1),
        "raised_travel_mm": round(lifted, 1),
    }


def ensure_idle(client):
    state = client.request("GET", "/api/printer")["state"]
    flags = state["flags"]
    if (
        state.get("text") != "Operational"
        or not flags.get("ready")
        or any(
            flags.get(k)
            for k in (
                "printing",
                "paused",
                "pausing",
                "cancelling",
                "error",
                "closedOrError",
            )
        )
    ):
        raise ValueError("OctoPrint must be idle and ready")


def start_checked(client, path, data):
    """One upload only. The HTTP response alone cannot prove a start."""
    ensure_idle(client)
    try:
        result = client.upload_gcode(path, start_print=True, data=data)
        name = result["files"]["local"]["name"]
        if name != path.name:
            raise ValueError(f"OctoPrint returned a different filename: {name}")
        for delay in (0, 0.5, 1, 2):
            if delay:
                time.sleep(delay)
            job = client.request("GET", "/api/job")
            file = job["job"]["file"]
            if job["state"] == "Printing":
                if (
                    file.get("origin") == "local"
                    and file.get("path") == name
                    and file.get("name") == name
                    and file.get("size") == len(data)
                ):
                    return
                break
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            "Start uncertain. Check the live job. Do not resend."
        ) from exc
    raise RuntimeError("Start unconfirmed. Check the live job. Do not resend.")


def mesh_report(text):
    """Parse a complete M503 response, without retaining other terminal output."""
    text = text.rsplit("Send: M503", 1)[-1]
    cells = re.findall(r"\bG29 W I(\d+) J(\d+) Z([-0-9.]+)", text)
    grid = {(int(x), int(y)): float(z) for x, y, z in cells}
    enabled = re.search(r"\bM420 S([01]) Z([0-9.]+)", text)
    offset = re.search(r"\bM851 .*?Z([-0-9.]+)", text)
    if (
        len(cells) != 16
        or set(grid) != {(i, j) for i in range(4) for j in range(4)}
        or not enabled
        or not offset
    ):
        raise ValueError("Incomplete 4x4 M503 report")
    return {
        "enabled": enabled[1] == "1",
        "fade_mm": float(enabled[2]),
        "probe_offset_mm": float(offset[1]),
        "mesh_mm": [[grid[i, j] for i in range(4)] for j in range(4)],
        "span_mm": round(max(grid.values()) - min(grid.values()), 5),
    }


def read_mesh(client):
    try:
        from websocket import WebSocketTimeoutException, create_connection
    except ImportError as exc:
        raise ValueError(
            "Live mesh reads require websocket-client. See SKILL.md for uv usage."
        ) from exc
    auth = client.login()
    ws = create_connection(
        client.base_url.replace("http://", "ws://") + "/sockjs/websocket",
        timeout=6,
        cookie="; ".join(c.name + "=" + c.value for c in client.cj),
    )
    try:
        if "connected" not in json.loads(ws.recv()):
            raise ValueError("Expected OctoPrint socket")
        ws.send(json.dumps({"auth": client.user + ":" + auth["session"]}))
        ws.settimeout(1)
        end = time.monotonic() + 18
        rows = []
        requested = False
        while time.monotonic() < end:
            try:
                msg = json.loads(ws.recv())
            except WebSocketTimeoutException:
                continue
            if "history" in msg and not requested:
                ensure_idle(client)
                client.request("POST", "/api/printer/command", {"command": "M503"})
                requested = True
                continue
            if not requested:
                continue
            for line in msg.get("current", {}).get("logs", []):
                if line.startswith("Send: M503"):
                    rows = [line]
                elif rows and line.startswith("Send:"):
                    rows = []
                elif rows and line.startswith("Recv: ok"):
                    return mesh_report("\n".join(rows))
                elif rows:
                    rows.append(line)
        raise ValueError("No complete fresh M503 response")
    finally:
        ws.close()


def compare(report, previous):
    if previous["printer"] != report["printer"]:
        raise ValueError("Cannot compare different printers")
    a, b = report["mesh_mm"], previous["mesh_mm"]
    if len(b) != 4 or any(len(row) != 4 for row in b):
        raise ValueError("Expected previous 4x4 mesh")
    delta = [a[j][i] - b[j][i] for j in range(4) for i in range(4)]
    return {
        "min_mm": round(min(delta), 5),
        "max_mm": round(max(delta), 5),
        "mean_mm": round(sum(delta) / len(delta), 5),
    }
