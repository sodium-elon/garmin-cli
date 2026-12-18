"""Developer record power must remain safe for strict JSON consumers."""
import json
import struct
import unittest

from garmin_cli.fit import decode_activity_fit
from test_fit import synthetic_fit, u8, u16, u32


class FitNonfiniteTests(unittest.TestCase):
    @staticmethod
    def decode(values, *, scale=None, offset=None):
        description = [u8(0, 0), u8(1, 0), u8(2, 0x88),
                       (3, 0x07, b'Power\0'), (8, 0x07, b'Watts\0'), u16(14, 20)]
        if scale is not None:
            description.append(u8(6, scale))
        if offset is not None:
            description.append((7, 0x01, struct.pack('<b', offset)))
        messages = [(18, []),
                    (207, [u8(3, 0), (1, 0x0D, bytes(range(16)))]),
                    (206, description)]
        messages += [(20, [u32(253, 1000000000 + index), u16(7, 200)],
                      [(0, 0, struct.pack('<f', value))])
                     for index, value in enumerate(values)]
        return decode_activity_fit(synthetic_fit(messages), 123)['details']

    def test_nonfinite_developer_power_omits_descriptor_and_preserves_native_record(self):
        for value in (float('inf'), float('-inf'), float('nan')):
            with self.subTest(value=value):
                details = self.decode([value])
                json.dumps(details, allow_nan=False)
                self.assertEqual(details, {
                    'activityId': 123,
                    'metricDescriptors': [
                        {'key': 'directTimestamp', 'metricsIndex': 0, 'unit': {'key': 'ms'}},
                        {'key': 'directPower', 'metricsIndex': 1, 'unit': {'key': 'watt'}},
                    ],
                    'activityDetailMetrics': [{'metrics': [1631065600000, 200]}],
                })

    def test_nonfinite_developer_observations_leave_gaps_when_finite_power_exists(self):
        details = self.decode([float('inf'), 510.0, float('-inf'), float('nan')],
                              scale=2, offset=5)
        json.dumps(details, allow_nan=False)
        self.assertEqual(details['metricDescriptors'][2], {
            'key': 'connectIQDeveloperField-0-0', 'metricsIndex': 2,
            'unit': {'key': 'watt'}, 'developerDataIndex': 0,
            'developerFieldNumber': 0, 'fieldName': 'Power',
            'applicationId': '00010203-0405-0607-0809-0a0b0c0d0e0f',
        })
        self.assertEqual(details['activityDetailMetrics'], [
            {'metrics': [1631065600000, 200, None]},
            {'metrics': [1631065601000, 200, 250.0]},
            {'metrics': [1631065602000, 200, None]},
            {'metrics': [1631065603000, 200, None]},
        ])


if __name__ == '__main__':
    unittest.main()
