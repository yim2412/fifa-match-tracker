"""디스코드 봇(비공개 저장소 mgr-discord-bot)의 승패 규칙 골든을 뽑는다.

봇은 JS 로 models 의 result_of·win_pct 를 옮겨 쓴다. 앱 규칙을 바꾸면 이걸 다시 돌려
봇 저장소 test/golden.json 을 새로 쓰고, 봇 테스트가 같은 숫자를 내는지 본다.

    python tools/bot_golden.py <봇 저장소>/test/golden.json

입력은 익명화된 tests/fixtures 경기 넷과, 그것을 고쳐 만든 몰수·무승부·오류 판이다.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import models  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def _load() -> tuple[str, list[dict]]:
    man = json.loads((FIX / "manifest.json").read_text(encoding="utf-8"))
    return man["ouid"], [json.loads((FIX / f"{m}.json").read_text(encoding="utf-8")) for m in man["match_ids"]]


def _sides(d: dict, ouid: str) -> tuple[dict, dict]:
    me = next(p for p in d["matchInfo"] if p["ouid"] == ouid)
    opp = next(p for p in d["matchInfo"] if p["ouid"] != ouid)
    return me, opp


def _variant(base: dict, ouid: str, mid: str, mine: tuple, theirs: tuple, goals: tuple) -> dict:
    d = copy.deepcopy(base)
    d["matchId"] = mid
    me, opp = _sides(d, ouid)
    (me["matchDetail"]["matchResult"], me["matchDetail"]["matchEndType"]) = mine
    (opp["matchDetail"]["matchResult"], opp["matchDetail"]["matchEndType"]) = theirs
    me["shoot"]["goalTotal"], opp["shoot"]["goalTotal"] = goals
    return d


def build() -> dict:
    ouid, details = _load()
    base = details[0]
    details += [
        _variant(base, ouid, "golden-forfeit", ("오류", 4), ("승", 1), (0, 3)),   # 앱 F1: 내 오류 + 상대 몰수승 = 패
        _variant(base, ouid, "golden-draw", ("무", 0), ("무", 0), (2, 2)),
        _variant(base, ouid, "golden-abort", ("오류", 4), ("오류", 4), (1, 1)),  # 승무패 아님
        _variant(base, ouid, "golden-forfeit-win", ("승", 1), ("패", 2), (3, 0)),
    ]
    per = []
    win = draw = lose = other = gf = ga = 0
    for d in details:
        me, opp = _sides(d, ouid)
        r = models.result_of(me, opp)
        s = models.parse_match(d, ouid)
        per.append({"matchId": d["matchId"], "result": r})
        if r == "승":
            win += 1
        elif r == "무":
            draw += 1
        elif r == "패":
            lose += 1
        else:
            other += 1
        gf += s.my_goals
        ga += s.opp_goals
    return {
        "ouid": ouid,
        "details": details,
        "perMatch": per,
        "summary": {"games": len(details), "win": win, "draw": draw, "lose": lose, "other": other,
                    "goalsFor": gf, "goalsAgainst": ga,
                    "winPct": round(models.win_pct(win, draw, lose, mixed=False), 6)},
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("사용: python tools/bot_golden.py <봇 저장소>/test/golden.json")
        return 2
    out = Path(sys.argv[1])
    out.write_text(json.dumps(build(), ensure_ascii=False, indent=1), encoding="utf-8")
    g = json.loads(out.read_text(encoding="utf-8"))["summary"]
    print(f"[OK] {out} · {g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
