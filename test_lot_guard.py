# -*- coding: utf-8 -*-
"""lot_guard：最低单位禁止写减半；按代码也能拦住已清仓名。"""
from pathlib import Path

from lot_guard import (
    feasible_sell_actions,
    lot_safe_weight_cut,
    validate_recap_lots,
)


def test_star_200_cannot_half():
    acts = feasible_sell_actions("688025.SH", 200)
    assert "全清200股" in acts[0]
    w, action = lot_safe_weight_cut("688025.SH", 200, 0.223, 0.5, "弹性转黄")
    assert abs(w - 0.223) < 1e-9
    assert "不可减半" in action
    assert "减半" not in action.replace("不可减半", "")


def test_cyb_100_cannot_half():
    w, action = lot_safe_weight_cut("301377.SZ", 100, 0.124, 0.5, "弹性转黄")
    assert abs(w - 0.124) < 1e-9
    assert "不可减半" in action


def test_cyb_200_can_cut_to_100():
    w, action = lot_safe_weight_cut("300502.SZ", 200, 0.231, 0.5, "弹性转黄")
    assert abs(w - 0.1155) < 1e-9
    assert "减100股留100股" in action
    assert "减半" not in action


def test_recap_rewrites_star_half_by_code(tmp_path: Path):
    holdings = tmp_path / "h.json"
    holdings.write_text(
        '{"aggressive":{"holdings":[{"ts_code":"688012.SH","name":"中微公司","shares":200}]}}',
        encoding="utf-8",
    )
    md = "| 688025.SH | 杰普特 | YELLOW | 弹性转黄→减半；市场DEFCON1 |"
    out = validate_recap_lots(md, path=holdings)
    assert "弹性转黄→减半" not in out
    assert "不可减半" in out


def test_already_compliant_half_not_rewritten(tmp_path: Path):
    holdings = tmp_path / "h.json"
    holdings.write_text(
        '{"aggressive":{"holdings":[{"ts_code":"688012.SH","name":"中微公司","shares":200}]}}',
        encoding="utf-8",
    )
    md = (
        "- `688012.SH` 中微公司 破则清仓(科创板200股最小单位，不可减半)  "
        "❌[合规修正] 中微公司 持仓200股"
    )
    out = validate_recap_lots(md, path=holdings)
    assert "合规修正" not in out
    assert "不可不可减半" not in out
    assert "不可减半" in out


if __name__ == "__main__":
    import tempfile

    test_star_200_cannot_half()
    test_cyb_100_cannot_half()
    test_cyb_200_can_cut_to_100()
    with tempfile.TemporaryDirectory() as d:
        test_recap_rewrites_star_half_by_code(Path(d))
        test_already_compliant_half_not_rewritten(Path(d))
    print("ok")
