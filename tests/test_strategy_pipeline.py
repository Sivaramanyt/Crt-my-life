from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import strategy_pipeline as pipeline
from strategy_engine import Candle


def _fixture():
    candles = [
        Candle(0, 100, 101, 99, 100),
        Candle(900, 100, 101, 98, 99),
        Candle(1800, 99, 100, 98, 99),
        Candle(2700, 100, 103, 99, 102),
    ]
    context = SimpleNamespace(is_qualified=True)
    tbs = SimpleNamespace(side="long", candle_index=0, candle_time=0)
    model1 = SimpleNamespace(
        side="long", tbs_index=0, model1_index=1, displacement_index=2,
        model1_candle=candles[1],
    )
    cisd = SimpleNamespace(cisd_index=3)
    return candles, context, tbs, model1, cisd


class StrategyPipelineTests(unittest.TestCase):
    def test_pipeline_wires_confirmed_setup_to_pending_limit(self):
        candles, context, tbs, model1, cisd = _fixture()
        with (
            patch.object(pipeline, "detect_tbs_events", return_value=(tbs,)),
            patch.object(pipeline, "detect_model1_for_displacement", return_value=model1),
            patch.object(pipeline, "detect_cisd_after_model1", return_value=cisd),
        ):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles,
                [pipeline.DisplacementCandidate(2, 100)],
            )

        self.assertEqual(len(result), 1)
        setup = result[0]
        self.assertIs(setup.tbs_event, tbs)
        self.assertIs(setup.model1_event, model1)
        self.assertIs(setup.cisd_event, cisd)
        self.assertEqual(setup.pending_order.side, "long")
        self.assertEqual(setup.pending_order.limit_price, 100)
        self.assertEqual(setup.pending_order.created_at, 2700)

    def test_pipeline_returns_empty_when_no_tbs(self):
        candles, context, *_ = _fixture()
        with patch.object(pipeline, "detect_tbs_events", return_value=()):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles,
                [pipeline.DisplacementCandidate(2, 100)],
            )
        self.assertEqual(result, ())

    def test_pipeline_rejects_duplicate_displacement_indices(self):
        candles, context, *_ = _fixture()
        with self.assertRaisesRegex(ValueError, "unique"):
            pipeline.build_setup_candidates(
                "XRPUSD", context, candles,
                [pipeline.DisplacementCandidate(2, 100),
                 pipeline.DisplacementCandidate(2, 101)],
            )

    def test_pipeline_uses_first_valid_displacement_in_time_order(self):
        candles, context, tbs, model1, cisd = _fixture()
        seen = []

        def model1_detector(_candles, _tbs, index, swing):
            seen.append(index)
            return model1 if index == 2 else None

        with (
            patch.object(pipeline, "detect_tbs_events", return_value=(tbs,)),
            patch.object(pipeline, "detect_model1_for_displacement", side_effect=model1_detector),
            patch.object(pipeline, "detect_cisd_after_model1", return_value=cisd),
        ):
            result = pipeline.build_setup_candidates(
                "XRPUSD", context, candles,
                [pipeline.DisplacementCandidate(3, 101),
                 pipeline.DisplacementCandidate(2, 100)],
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(seen, [2])


if __name__ == "__main__":
    unittest.main()

# Tests intentionally use unittest to match the repository CI runner.
