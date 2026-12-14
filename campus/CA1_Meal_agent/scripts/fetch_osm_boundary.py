"""Download the public OSM campus boundary used by the walk audit and candidate builder.

Run from CA1_Meal_agent: python scripts/fetch_osm_boundary.py
Writes data/raw/osm_jnu.json (git-ignored raw input). Only the public OSM way id is sent.

- boundary: 전남대학교 amenity=university way with full geometry (meal.campus_walk_audit,
  scripts/build_candidates.py).
- roads: walkable ways that share a node with the boundary. Reference only; no code reads it,
  so an Overpass outage leaves it empty instead of failing.

The boundary comes from the main OSM API (way/<id>/full), which is steadier than Overpass.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_osm_walk import ENDPOINTS, fetch  # noqa: E402

OUTPUT = ROOT / "data" / "raw" / "osm_jnu.json"
BOUNDARY_WAY_ID = 105125653  # https://www.openstreetmap.org/way/105125653 (전남대학교)
OSM_API = f"https://api.openstreetmap.org/api/0.6/way/{BOUNDARY_WAY_ID}/full.json"
ROADS_QUERY = f"[out:json][timeout:40];way({BOUNDARY_WAY_ID});node(w);way(bn)[highway];out geom;"
USER_AGENT = "JNU-Fiveguys-CA1/0.1 (public campus boundary)"


def fetch_boundary() -> dict:
    """OSM API의 way+노드 응답을 감사가 읽는 Overpass `out geom` 모양으로 바꾼다."""
    with urlopen(Request(OSM_API, headers={"User-Agent": USER_AGENT}), timeout=55) as response:
        data = json.load(response)
    nodes = {e["id"]: e for e in data["elements"] if e["type"] == "node"}
    way = next(e for e in data["elements"] if e["type"] == "way" and e["id"] == BOUNDARY_WAY_ID)
    if way.get("tags", {}).get("amenity") != "university" or any(n not in nodes for n in way["nodes"]):
        raise SystemExit("OSM 경계가 대학 경계 way의 전체 좌표가 아닙니다. 기존 파일은 유지합니다.")
    geometry = [{"lat": nodes[n]["lat"], "lon": nodes[n]["lon"]} for n in way["nodes"]]
    return {"version": data.get("version"), "generator": data.get("generator"),
            "copyright": data.get("copyright"), "source": OSM_API,
            "elements": [{"type": "way", "id": way["id"], "nodes": way["nodes"],
                          "geometry": geometry, "tags": way.get("tags", {})}]}


def fetch_roads(endpoint: str | None) -> dict:
    failures = []
    for url in ([endpoint] if endpoint else ENDPOINTS):
        try:
            return fetch(url, ROADS_QUERY)
        except (HTTPError, URLError, TimeoutError, ValueError) as error:
            failures.append(f"{url}: {error}")
    print("참고용 인접 보행로는 받지 못해 비워 둡니다: " + "; ".join(failures), file=sys.stderr)
    return {"elements": [], "remark": "Overpass unavailable; reference only"}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", help="Override the public Overpass endpoint")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        data = {"boundary": fetch_boundary()}
    except (HTTPError, URLError, TimeoutError, ValueError) as error:
        raise SystemExit(f"OSM 경계 다운로드 실패. 기존 파일은 유지합니다.\n{error}")
    data["roads"] = fetch_roads(args.endpoint)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(args.output)
    way = data["boundary"]["elements"][0]
    print(f"저장: {args.output} · 경계 way {way['id']} 좌표 {len(way['geometry'])}개 · 인접 보행로 {len(data['roads']['elements'])}개")


if __name__ == "__main__":
    main()
