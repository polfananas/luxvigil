import json
from datetime import datetime, timedelta, timezone

from luxvigil.checks.invites import find_invite_rings
from luxvigil.export import to_dict
from luxvigil.report import build_report, render_text
from luxvigil.schema import Request, load_logs

T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)


def req(account, email, inviter="", cost=0.5, minute=0, prompt=""):
    return Request(
        timestamp=T0 + timedelta(minutes=minute), account_id=account, email=email, api_key_id=f"k_{account}",
        ip="", country="", device_id="", prompt_hash=prompt, input_tokens=10, output_tokens=10,
        cost_usd=cost, inviter=inviter,
    )


def ring(n=6, throwaway=6, inviter="mother"):
    """`n` accounts invited by `inviter`, `throwaway` of them on mailinator, 3 requests each."""
    rows = []
    for k in range(n):
        domain = "mailinator.com" if k < throwaway else "gmail.com"
        rows += [req(f"inv{k}", f"inv{k}@{domain}", inviter, minute=k * 3 + i) for i in range(3)]
    rows += [req(inviter, f"{inviter}@gmail.com", cost=2.0, minute=99)]
    return rows


def test_a_mother_account_and_its_throwaway_invites_are_likely_abuse():
    report = build_report(ring())
    (g,) = report.invites
    assert g.likely and g.inviter == "mother" and len(g.accounts) == 6
    assert report.abuse_cost == 9.0  # 6 accounts x 3 requests x $0.50, all of it
    assert report.review_cost == 2.0  # what the mother spent itself
    assert "mother" in report.review_accounts and "mother" not in report.flagged_accounts
    text = "\n".join(render_text(report))
    assert "1 invite ring, 6 accounts (likely abuse)" in text
    assert "mother invited 6 accounts, all with throwaway emails or bot prompts" in text
    assert "+1 request by mother itself, ~$2.00, worth a look" in text


def test_inviting_lots_of_real_people_is_fine():
    # a teacher with a class: nobody else off, so nothing to see
    assert not build_report(ring(n=20, throwaway=0)).invites


def test_a_few_off_is_worth_a_look():
    report = build_report(ring(n=6, throwaway=2))
    (g,) = report.invites
    assert not g.likely and g.corroborated == 2
    assert report.abuse_cost == 0


def test_too_few_invites_is_not_a_ring():
    assert not find_invite_rings(ring(n=4), suspects={f"inv{k}" for k in range(4)})


def test_logs_without_inviters_dont_mention_it():
    rows = [req(f"u{k}", f"u{k}@gmail.com") for k in range(3)]
    report = build_report(rows)
    assert "invite rings" in report.skipped  # still in --json
    assert "invite" not in "\n".join(render_text(report))


def test_json():
    out = to_dict(build_report(ring()))
    (f,) = [f for f in out["findings"] if f["check"] == "invite_ring"]
    assert f["severity"] == "likely" and f["cost_usd"] == 9.0
    assert f["evidence"]["inviter"] == "mother" and f["evidence"]["inviter_cost_usd"] == 2.0


def test_csv_with_an_invited_by_column(tmp_path):
    path = tmp_path / "logs.csv"
    lines = ["timestamp,account_id,email,input_tokens,output_tokens,cost_usd,invited_by"]
    for k in range(5):
        lines += [f"2026-10-01T00:0{i}:00Z,inv{k},inv{k}@mailinator.com,10,10,0.5,mother" for i in range(3)]
    path.write_text("\n".join(lines) + "\n")
    assert build_report(load_logs(path)).invites


def test_new_api_users_table_brings_the_inviters(tmp_path):
    # New API keeps who invited whom in users.inviter_id
    users = [{"id": 1, "username": "mother", "email": "m@gmail.com", "inviter_id": 0}]
    users += [{"id": 10 + k, "username": f"inv{k}", "email": f"inv{k}@mailinator.com", "inviter_id": 1}
              for k in range(6)]
    (tmp_path / "users.json").write_text(json.dumps({"success": True, "data": {"items": users}}))
    logs = [{"created_at": 1790000000 + 60 * i, "type": 2, "user_id": 10 + k, "username": f"inv{k}",
             "token_id": 100 + k, "quota": 250000, "prompt_tokens": 10, "completion_tokens": 10,
             "model_name": "gpt-4o-mini", "request_id": f"r{k}-{i}"} for k in range(6) for i in range(3)]
    (tmp_path / "logs.json").write_text(json.dumps(logs))
    rows = load_logs(tmp_path / "logs.json", fmt="new-api", users=str(tmp_path / "users.json"))
    assert {r.inviter for r in rows} == {"mother"}
    (g,) = build_report(rows).invites
    assert g.likely and g.cost_usd == 9.0
