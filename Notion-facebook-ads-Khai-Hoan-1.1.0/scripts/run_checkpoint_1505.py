"""Server-side automated Meta Ads checkpoint evaluator for 15:05 VN."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ads_core.ai_activity_service import record_ai_activity, update_ai_playbook_status
from ads_core.alert_notifier_service import send_telegram_alert
from ads_core.meta_service import MetaClient, MetaConfig

CHECKPOINT_ID = '81717d4407674acc'
OUT_PATH = ROOT / ".web_state" / "logs" / "checkpoint_1505_result.json"


def _load_env(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _msg_cnt(actions: list[dict] | None) -> int:
    for a in actions or []:
        if a.get("action_type") == "onsite_conversion.messaging_conversation_started_7d":
            return int(float(a.get("value") or 0))
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    _load_env(ROOT / ".env")
    cfg = MetaConfig.from_env()
    client = MetaClient(cfg)
    acct = cfg.ad_account_id
    vn_tz = timezone(timedelta(hours=7))
    now_vn = datetime.now(vn_tz)

    # Pull closed PST day (2026-12-27) + 2-day (26-27/12) + current new PST day (2026-12-28)
    ads_27 = client.get(
        f"{acct}/ads",
        fields="id,name,adset_id,effective_status,insights.time_range({'since':'2026-12-27','until':'2026-12-27'}){spend,impressions,clicks,ctr,cpm,actions}",
        filtering=json.dumps([{"field": "effective_status", "operator": "IN", "value": ["ACTIVE"]}]),
        limit=40,
    ).get("data", [])
    ads_2d = client.get(
        f"{acct}/ads",
        fields="id,name,insights.time_range({'since':'2026-12-26','until':'2026-12-27'}){spend,impressions,clicks,ctr,actions}",
        filtering=json.dumps([{"field": "effective_status", "operator": "IN", "value": ["ACTIVE"]}]),
        limit=40,
    ).get("data", [])
    map_2d = {a["id"]: ((a.get("insights") or {}).get("data") or [{}])[0] for a in ads_2d}

    rows = []
    target_row = None
    total_27_spend = 0.0
    total_27_msgs = 0
    for a in ads_27:
        ins27 = ((a.get("insights") or {}).get("data") or [{}])[0]
        ins2d = map_2d.get(a["id"], {})
        sp27 = float(ins27.get("spend") or 0.0)
        ms27 = _msg_cnt(ins27.get("actions"))
        ctr27 = float(ins27.get("ctr") or 0.0)
        sp2d = float(ins2d.get("spend") or 0.0)
        ms2d = _msg_cnt(ins2d.get("actions"))
        total_27_spend += sp27
        total_27_msgs += ms27
        row = {
            "ad_id": a["id"],
            "adset_id": a.get("adset_id") or "",
            "name": a.get("name") or "",
            "spend_pst_27": round(sp27, 2),
            "msgs_pst_27": ms27,
            "ctr_pst_27": round(ctr27, 2),
            "spend_pst_26_27": round(sp2d, 2),
            "msgs_pst_26_27": ms2d,
        }
        rows.append(row)
        if a["id"] == "120252010470980549":
            target_row = row

    if target_row and target_row["msgs_pst_27"] == 0 and (target_row["spend_pst_26_27"] >= 3.5 or target_row["ctr_pst_27"] < 0.8):
        verdict = "RECOMMEND_PAUSE_LAI_MUN"
        verdict_text = (
            f"CẮT/TẠM DỪNG 'Lấy mụn vài hôm lại lên': chốt phiên 27/12 PST tiêu ${target_row['spend_pst_27']:.2f} (0 tin, CTR {target_row['ctr_pst_27']:.2f}%), "
            f"2 ngày 26-27/12 tiêu ${target_row['spend_pst_26_27']:.2f} chỉ {target_row['msgs_pst_26_27']} tin."
        )
    else:
        verdict = "KEEP_RUNNING"
        verdict_text = (
            f"GIỮ CHẠY tiếp: bài mục tiêu chốt phiên 27/12 PST tiêu ${target_row['spend_pst_27']:.2f}, {target_row['msgs_pst_27']} tin (CTR {target_row['ctr_pst_27']:.2f}%)."
            if target_row
            else "Không thấy bài 120252010470980549 đang ACTIVE."
        )

    lines = [
        f"[Khai Hoàn Ads | Checkpoint 15:05 VN ({now_vn.strftime('%d/%m %H:%M')})]",
        f"Chốt cả ngày 27/12 PST: Tổng tiêu ${total_27_spend:.2f} | {total_27_msgs} tin.",
        f"=> Kết luận mục tiêu: {verdict_text}",
    ]
    for r in rows:
        lines.append(f"- {r['name']}: ${r['spend_pst_27']:.2f} | {r['msgs_pst_27']} tin | CTR {r['ctr_pst_27']:.2f}%")
    summary_text = "\n".join(lines)

    result_doc = {
        "ok": True,
        "checked_at": now_vn.isoformat(timespec="seconds"),
        "checkpoint_id": CHECKPOINT_ID,
        "dry_run": args.dry_run,
        "verdict": verdict,
        "verdict_text": verdict_text,
        "total_pst_27_spend": round(total_27_spend, 2),
        "total_pst_27_msgs": total_27_msgs,
        "ads": rows,
        "summary_text": summary_text,
    }

    if not args.dry_run:
        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps(result_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        record_ai_activity(
            "checkpoint_15h_audit",
            actor="Xeon Auto-Checkpoint (15:05 VN)",
            access="read",
            status="WARN" if verdict != "KEEP_RUNNING" else "OK",
            page_id="492651163923601",
            summary=verdict_text,
            metadata=result_doc,
        )
        try:
            update_ai_playbook_status(CHECKPOINT_ID, "DONE", note=verdict_text, updated_by="Xeon Auto-Checkpoint")
        except Exception:
            pass
        send_telegram_alert(summary_text)

    print(json.dumps(result_doc, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
