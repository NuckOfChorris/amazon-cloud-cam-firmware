"""Change one stored value of the Cloud Cam entry of the TEST Home Assistant
while it is stopped, to see how the integration copes at the next start
(a wrong address must be put right by discovery, a wrong password must end
in the "log in again" dialog).

    docker run --rm -v <config>:/config -v <this file>:/edit_entry.py \
        --entrypoint python3 <image> /edit_entry.py <key> <value>

Prints nothing of what was stored before.
"""
import json
import sys

PATH = "/config/.storage/core.config_entries"
key, value = sys.argv[1], sys.argv[2]
store = json.load(open(PATH))
done = 0
for entry in store["data"]["entries"]:
    if entry["domain"] == "cloud_cam":
        entry["data"][key] = int(value) if value.isdigit() else value
        done += 1
json.dump(store, open(PATH, "w"), indent=2)
print(f"{key} changed in {done} entr{'y' if done == 1 else 'ies'}")
