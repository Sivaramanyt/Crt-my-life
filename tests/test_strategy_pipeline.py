from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import strategy_pipeline as pipeline
from strategy_engine import Candle


def _fixture(side="long"):
    model1_candle = (
        Candle(900, 99, 101, 98, 100)
        if side == "short"
        else Candle(900, 100, 101, 98, 99)
    )
    candles = [
        Candle(0, 100, 101, 99, 100),
        model1_candle,
        Candle(1800, 99, 100, 98, 99),
        Candle(2700, 100, 103, 99, 102),
    ]
    context = SimpleNamespace(is_qualified=True)
    tbs = SimpleNamespace(side=side, candle_index=0, candle_time=0)
    model1 = SimpleNamespace(
        side=side, tbs_index=0, model1_index=1, displacement_index=2,
        model1_candle=candles[1],
    )
    cisd = SimpleNamespace(cisd_index=3)
    return candles, context, tbs, model1, cisd


class StrategyPipelineTests(unittest.TestCase):
    def test_pipeline_automatically_uses_confirmed_swing_for_long_setup(self):
        candles, context, tbs, model1, cisd = _fixture("long")
        pivot = SimpleNamespace(price=100.5, kind="high", confirmed_at_index=1)
        with (
            patch.object(pipeline, "detect_tbs_events", return_value=(tbs,)),
            patch.object(pipeline, "select_confirmed_swing", return_value=pivot) as swing,
            patch.object(pipeline, "detect_model1_for_displacement", return_value=model1) as detector,
            patch.object(pipeline, "detect_cisd_after_model1", return_value=cisd),
        ):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles, [pipeline.DisplacementCandidate(2)]
            )

        self.assertEqual(swing.call_args.args, (candles, 2, "long"))
        self.assertIn("confirmed_swings", swing.call_args.kwargs)
        detector.assert_called_once_with(candles, tbs, 2, 100.5, segment_validated=True)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].pending_order.side, "long")
        self.assertEqual(result[0].pending_order.limit_price, 100)
        self.assertEqual(result[0].pending_order.created_at, 2700)

    def test_short_setup_automatically_selects_swing_low(self):
        candles = [
            Candle(0, 100, 101, 99, 100),
            Candle(900, 99, 101, 98, 100),
            Candle(1800, 98, 100, 97, 99),
            Candle(2700, 99, 100, 98, 99),
            Candle(3600, 99, 100, 97, 97.5),
        ]
        context = SimpleNamespace(is_qualified=True)
        tbs = SimpleNamespace(side="short", candle_index=0, candle_time=0)
        model1 = SimpleNamespace(
            side="short", tbs_index=0, model1_index=1, displacement_index=4,
            model1_candle=candles[1],
        )
        cisd = SimpleNamespace(cisd_index=4)
        pivot = SimpleNamespace(price=97, kind="low", confirmed_at_index=3)
        with (
            patch.object(pipeline, "detect_tbs_events", return_value=(tbs,)),
            patch.object(pipeline, "select_confirmed_swing", return_value=pivot) as swing,
            patch.object(pipeline, "detect_model1_for_displacement", return_value=model1) as detector,
            patch.object(pipeline, "detect_cisd_after_model1", return_value=cisd),
        ):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles, [pipeline.DisplacementCandidate(4)]
            )

        self.assertEqual(swing.call_args.args, (candles, 4, "short"))
        self.assertIn("confirmed_swings", swing.call_args.kwargs)
        detector.assert_called_once_with(candles, tbs, 4, 97, segment_validated=True)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].pending_order.side, "short")
        self.assertEqual(result[0].pending_order.created_at, 3600)

    def test_candidate_without_previously_confirmed_swing_is_skipped(self):
        candles, context, tbs, *_ = _fixture()
        with (
            patch.object(pipeline, "detect_tbs_events", return_value=(tbs,)),
            patch.object(pipeline, "select_confirmed_swing", return_value=None),
            patch.object(pipeline, "detect_model1_for_displacement") as detector,
        ):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles, [pipeline.DisplacementCandidate(2)]
            )

        self.assertEqual(result, ())
        detector.assert_not_called()

    def test_pipeline_returns_empty_when_no_tbs(self):
        candles, context, *_ = _fixture()
        with patch.object(pipeline, "detect_tbs_events", return_value=()):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles, [pipeline.DisplacementCandidate(2)]
            )
        self.assertEqual(result, ())

    def test_pipeline_rejects_duplicate_displacement_indices(self):
        candles, context, *_ = _fixture()
        with self.assertRaisesRegex(ValueError, "unique"):
            pipeline.build_setup_candidates(
                "XRPUSD", context, candles,
                [pipeline.DisplacementCandidate(2), pipeline.DisplacementCandidate(2)],
            )

    def test_pipeline_uses_first_valid_displacement_in_time_order(self):
        candles, context, tbs, model1, cisd = _fixture()
        seen = []

        def model1_detector(_candles, _tbs, index, swing, **kwargs):
            seen.append(index)
            return model1 if index == 2 else None

        with (
            patch.object(pipeline, "detect_tbs_events", return_value=(tbs,)),
            patch.object(pipeline, "select_confirmed_swing", return_value=SimpleNamespace(price=100)),
            patch.object(pipeline, "detect_model1_for_displacement", side_effect=model1_detector),
            patch.object(pipeline, "detect_cisd_after_model1", return_value=cisd),
        ):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles,
                [pipeline.DisplacementCandidate(3), pipeline.DisplacementCandidate(2)],
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(seen, [2])


if __name__ == "__main__":
    unittest.main()
