#!/usr/bin/env python3
"""Development seed sanity gate: never treat unsigned source metadata as offers."""
import json,re
from pathlib import Path
root = Path(__file__).resolve().parents[1]
seed = json.loads((root / "marketplace/catalog-seed.json").read_text())
assert seed["schema"] == "flow-marketplace-seed/1"
assert not seed["signed_catalog"] and not seed["download_enabled"]
assert seed["distribution_scope"].startswith("owner-only")
categories = seed["categories"]
assert [c["id"] for c in categories] == ["built-in","projects","pending-ports"]
assert [len(c["entries"]) for c in categories] == [10,7,2]
all_entries = [e for c in categories for e in c["entries"]]
assert len({e["id"] for e in all_entries}) == len(all_entries)
assert all(e["package"] is None for e in all_entries)
assert all("download_url" not in e for e in all_entries)
assert [e["app_view"] for e in categories[0]["entries"]] == list(range(1,9))+[11,10]
assert all(e["app_view"] is None for e in categories[1]["entries"] + categories[2]["entries"])
sources = {e["source"]["repository"]:e["source"] for e in categories[1]["entries"]}
expected = {"Flow","FlowDev","FlowOS","FlowOS-Pi","FlowServer","FlowCar","FlowEngine"}
assert set(sources) == {"zoeschlucas-design/"+n for n in expected}
for name,s in sources.items():
    if name.endswith("/FlowEngine"):
        assert s["readme_blob_sha"] is None
    else:
        assert re.fullmatch("[0-9a-f]{40}",s["readme_blob_sha"])
assert {n.split("/")[-1] for n,s in sources.items() if s["visibility"] == "public"} == {"Flow","FlowDev"}
assert {n.split("/")[-1] for n,s in sources.items() if s["visibility"] == "private"} == expected-{"Flow","FlowDev"}
assert "empty" in sources["zoeschlucas-design/FlowEngine"]["classification"]
ui = (root / "kernel/ui_marketplace_pi4.flow").read_text()
for e in all_entries:
    assert f'Return "{e["name"]}"' in ui, e["name"]
    assert f'Return "{e["detail"]}"' in ui, e["detail"]
assert "zoeschlucas-design/" not in ui
assert "https://" not in ui
assert "External downloads unavailable" in ui
assert '92, 30, "Open", 1' in ui
template = json.loads((root / "marketplace/manifest.example.json").read_text())
assert template["format"] == "flowos-app/1"
assert template["publisher_key_id"] is None
assert template["files"][0]["sha256"] is None
assert template["files"][0]["size"] is None
assert "NOT INSTALLABLE" in template["name"]
print("PASS: unsigned owner-preview catalog; 7 real repositories, 10 built-in views, 2 pending ports; no external offers or trusted template")
