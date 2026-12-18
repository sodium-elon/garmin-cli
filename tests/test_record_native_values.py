"""Malformed native record power cannot corrupt strict JSON details."""
import json
import struct
import unittest

from garmin_cli.fit import decode_activity_fit
from test_fit import synthetic_fit, u32


class NativeRecordValuesTests(unittest.TestCase):
    def test_invalid_native_power_is_missing_not_nonfinite_or_array_telemetry(self):
        for value in (float('inf'), float('-inf'), float('nan'), (100, 200)):
            with self.subTest(value=value):
                field = ((7, 0x84, struct.pack('<2H', *value)) if isinstance(value, tuple)
                         else (7, 0x88, struct.pack('<f', value)))
                payload = synthetic_fit([(18, []), (20, [u32(253, 1000000000), field])])
                details = decode_activity_fit(payload, 123)['details']
                json.dumps(details, allow_nan=False)
                self.assertEqual(details['metricDescriptors'], [
                    {'key': 'directTimestamp', 'metricsIndex': 0, 'unit': {'key': 'ms'}},
                ])
                self.assertEqual(details['activityDetailMetrics'], [
                    {'metrics': [1631065600000]},
                ])
