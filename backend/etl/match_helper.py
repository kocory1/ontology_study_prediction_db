"""Event → region_code 매칭 헬퍼. Task 3과 4에서 공유."""
from __future__ import annotations

import pandas as pd


def _s(v) -> str:
    if v is None:
        return ""
    s = str(v)
    if s in ("nan", "None"):
        return ""
    return s.strip()


def make_sigungu_lookup(rm: pd.DataFrame) -> dict[tuple[str, str], str]:
    lookup: dict[tuple[str, str], str] = {}
    for _, r in rm[["sido_name", "sigungu_name", "sigungu_code"]].drop_duplicates().iterrows():
        sido_short = "광주" if r["sido_name"] == "광주광역시" else "전남"
        full = r["sigungu_name"]
        lookup[(sido_short, full)] = r["sigungu_code"]
        if full.endswith(("시", "군", "구")):
            lookup[(sido_short, full[:-1])] = r["sigungu_code"]
    return lookup


def match_events(events: pd.DataFrame, rm: pd.DataFrame) -> tuple[list[str], list[str]]:
    """Return (region_codes, match_levels) per event row."""
    sigungu_lookup = make_sigungu_lookup(rm)
    region_by_sigungu: dict[str, list[dict]] = {}
    for _, r in rm.iterrows():
        region_by_sigungu.setdefault(r["sigungu_code"], []).append({
            "region_code": r["region_code"], "region_name": r["region_name"],
        })

    region_codes: list[str] = []
    levels: list[str] = []
    for _, ev in events.iterrows():
        sido = _s(ev.get("sido"))
        sigungu = _s(ev.get("sigungu"))
        eupmyeon = _s(ev.get("eupmyeon"))
        sigungu_code = sigungu_lookup.get((sido, sigungu))
        if sigungu_code is None:
            region_codes.append("")
            levels.append("")
            continue
        cands = region_by_sigungu.get(sigungu_code, [])
        rc, lvl = "", ""
        if eupmyeon:
            for cand in cands:
                if cand["region_name"] == eupmyeon:
                    rc, lvl = cand["region_code"], "emd"
                    break
            if not rc:
                for suf in ("면", "읍"):
                    target = eupmyeon + suf
                    for cand in cands:
                        if cand["region_name"] == target:
                            rc, lvl = cand["region_code"], "emd"
                            break
                    if rc:
                        break
            if not rc:
                for cand in cands:
                    if cand["region_name"].startswith(eupmyeon):
                        rc, lvl = cand["region_code"], "emd"
                        break
        if not rc and cands:
            rc, lvl = cands[0]["region_code"], "sigungu_only"
        region_codes.append(rc)
        levels.append(lvl)
    return region_codes, levels
