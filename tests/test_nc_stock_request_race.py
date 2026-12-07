from pathlib import Path


def test_nc_stock_calculation_discards_stale_async_results():
    js = Path("web/app.js").read_text(encoding="utf-8")
    assert "stockRequestToken: 0, stockRequests: 0" in js
    assert "function invalidateStockCalculation()" in js
    assert "state.stockRequestToken++" in js
    assert "const isLatest=()=>requestId===state.stockRequestToken" in js
    assert js.count("if(!isLatest())return;") >= 4
    assert "state.stockRequests=Math.max(0,state.stockRequests-1)" in js
    assert "invalidateStockCalculation();" in js
