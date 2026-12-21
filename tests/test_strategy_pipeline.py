from __future__ import annotations

import pytest

import strategy_pipeline as pipeline
from cisd_detector import CISDEvent
from crt_context_detector import CRTContext
from model1_detector import Model1Event
from strategy_engine import Candle
from tbs_detector import TBSEvent


def _fixture():
    candles = [
        Candle(0, 100, 101, 99, 100),
        Candle(900, 100, 101, 98, 99),       # bearish Model #1
        Candle(1800, 99, 100, 98, 99),       # displacement placeholder
        Candle(2700, 100, 103, 99, 102),     # closes above Model #1 high
    ]
    context = CRTContext(0, 0, 110, 90, 100, ())
    tbs = TBSEvent("long", 0, 0, 0, 110, 90)
    model1 = Model1Event(
        side="long",
        tbs_index=0,
        model1_index=1,
        displacement_index=2,
        candles_between_tbs_and_model1=0,
        model1_candle=candles[1],
        displacement_time=candles[2].time,
        confirmed_swing_level=100,
    )
    cisd = CISDEvent("long", 1, 2, 3, 2700, 101, 98)
    return candles, context, tbs, model1, cisd


def test_pipeline_wires_confirmed_setup_to_pending_limit(monkeypatch):
    candles, context, tbs, model1, cisd = _fixture()
    monkeypatch.setattr(pipeline, "detect_tbs_events", lambda *_: (tbs,))
    monkeypatch.setattr(pipeline, "detect_model1_for_displacement", lambda *_: model1)
    monkeypatch.setattr(pipeline, "detect_cisd_after_model1", lambda *_: cisd)

    result = pipeline.build_setup_candidates(
        "XRPUSD", context, candles, [pipeline.DisplacementCandidate(2, 100)]
    )

    assert len(result) == 1
    setup = result[0]
    assert setup.tbs_event == tbs
    assert setup.model1_event == model1
    assert setup.cisd_event == cisd
    assert setup.pending_order.side == "long"
    assert setup.pending_order.limit_price == 100
    assert setup.pending_order.created_at == 2700


def test_pipeline_returns_empty_when_no_tbs(monkeypatch):
    candles, context, *_ = _fixture()
    monkeypatch.setattr(pipeline, "detect_tbs_events", lambda *_: ())
    result = pipeline.build_setup_candidates(
        "XRPUSD", context, candles, [pipeline.DisplacementCandidate(2, 100)]
    )
    assert result == ()


def test_pipeline_rejects_duplicate_displacement_indices():
    candles, context, *_ = _fixture()
    with pytest.raises(ValueError, match="unique"):
        pipeline.build_setup_candidates(
            "XRPUSD", context, candles,
            [pipeline.DisplacementCandidate(2, 100),
             pipeline.DisplacementCandidate(2, 101)],
        )


def test_pipeline_uses_first_valid_displacement_in_time_order(monkeypatch):
    candles, context, tbs, model1, cisd = _fixture()
    seen = []

    def model1_detector(_candles, _tbs, index, swing):
        seen.append(index)
        return model1 if index == 2 else None

    monkeypatch.setattr(pipeline, "detect_tbs_events", lambda *_: (tbs,))
    monkeypatch.setattr(pipeline, "detect_model1_for_displacement", model1_detector)
    monkeypatch.setattr(pipeline, "detect_cisd_after_model1", lambda *_: cisd)

    result = pipeline.build_setup_candidates(
        "XRPUSD", context, candles,
        [pipeline.DisplacementCandidate(3, 101),
         pipeline.DisplacementCandidate(2, 100)],
    )
    assert len(result) == 1
    assert seen == [2]
