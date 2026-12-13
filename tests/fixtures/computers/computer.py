"""A profile computer for the tests.

    computer.py BEHAVIOUR [IMAGE]

dark, light   print a full profile whose primary color comes from the image bytes
fail          print to stderr and exit 3
hang          sleep for an hour (after writing its pid to $COMPUTER_PID_FILE)
garbage       print something that is not JSON
partial       print a profile without most roles
env           print a profile whose primary color is set only if $TIDEWATER_IMAGE is set

When $COMPUTER_COUNT_FILE is set, every run appends one line to it.
"""

import hashlib
import json
import os
import sys
import time

ROLES = """primary on_primary primary_container on_primary_container secondary on_secondary
secondary_container on_secondary_container tertiary on_tertiary tertiary_container
on_tertiary_container error on_error error_container on_error_container background on_background
surface on_surface surface_variant on_surface_variant surface_dim surface_bright
surface_container_lowest surface_container_low surface_container surface_container_high
surface_container_highest inverse_surface inverse_on_surface inverse_primary outline
outline_variant shadow scrim surface_tint""".split()
PALETTES = ["primary", "secondary", "tertiary", "error", "neutral", "neutral_variant"]
TONES = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 99, 100]


def profile(mode, primary):
    base = "#111111" if mode == "dark" else "#EEEEEE"
    colors = {role: base for role in ROLES}
    colors["primary"] = primary
    colors["source_color"] = primary  # an extra role
    palettes = {f"{p}-{t}": base for p in PALETTES for t in TONES}
    palettes["primary-40"] = primary
    palettes["primary-35"] = primary  # an extra tone
    return {"mode": mode, "colors": colors, "palettes": palettes}


behaviour = sys.argv[1]
image = sys.argv[2] if len(sys.argv) > 2 else None
if count := os.environ.get("COMPUTER_COUNT_FILE"):
    with open(count, "a") as f:
        f.write(f"{behaviour}\n")
print(f"computing {behaviour}", file=sys.stderr)

if behaviour in ("dark", "light"):
    primary = "#" + hashlib.sha256(open(image, "rb").read()).hexdigest()[:6].upper()
    print(json.dumps(profile(behaviour, primary)))
elif behaviour == "fail":
    print("cannot read image\nreally not", file=sys.stderr)
    sys.exit(3)
elif behaviour == "hang":
    if pid_file := os.environ.get("COMPUTER_PID_FILE"):
        with open(pid_file, "w") as f:
            f.write(str(os.getpid()))
    time.sleep(3600)
elif behaviour == "garbage":
    print("<html>not json</html>")
elif behaviour == "partial":
    print(json.dumps({"mode": "dark", "colors": {"primary": "#123456"}}))
elif behaviour == "env":
    print(
        json.dumps(profile("dark", "#00ff00" if os.environ.get("TIDEWATER_IMAGE") else "#ff0000"))
    )
