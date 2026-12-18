"""Small real FIT fixtures for immutable provenance and bounded detail output."""
import struct
import unittest
from unittest.mock import patch

from garmin_cli import fit
from test_fit import synthetic_fit, u8, u16, u32


def application(app: bytes | None = bytes(range(16))):
    return (207, [u8(3, 0)] + ([] if app is None else [(1, 0x0D, app)]))


def description(number=0, **changes):
    fields = {0: u8(0, 0), 1: u8(1, number), 2: u8(2, 0x84),
              3: (3, 0x07, b'Power\x00'), 6: u8(6, 1),
              7: (7, 0x01, b'\x00'), 8: (8, 0x07, b'W\x00')}
    for key, value in changes.items():
        fields[int(key)] = value
    return (206, list(fields.values()))


def record(tick=0, native=None, developer=()):
    fields: list[tuple[int, int, bytes]] = [u32(253, 1000000000 + tick)]
    if native is not None:
        fields.append(u16(7, native))
    return (20, fields, [(number, 0, struct.pack('<H', value))
                         for number, value in developer])


class DetailsBoundsTests(unittest.TestCase):
    def decode(self, messages):
        return fit.decode_activity_fit(synthetic_fit([(18, [])] + messages), 123)['details']

    def assert_rejected(self, messages):
        with self.assertRaisesRegex(ValueError, '^Invalid activity FIT archive$') as error:
            self.decode(messages)
        self.assertTrue(error.exception.__suppress_context__)

    def test_conflicting_application_redeclarations_rejected(self):
        app = bytes(range(16))
        for first, second in ((app, bytes(reversed(range(16)))), (app, None), (None, app)):
            with self.subTest(first=first, second=second):
                self.assert_rejected([application(first), description(),
                                      record(developer=[(0, 200)]), application(second),
                                      description(), record(1, developer=[(0, 300)])])

    def test_conflicting_field_descriptions_rejected(self):
        changes = [(3, (3, 0x07, b'OtherPower\x00')), (6, u8(6, 2)),
                   (7, (7, 0x01, b'\x05')), (8, (8, 0x07, b'Watts\x00')),
                   (2, u8(2, 0x83)), (14, u16(14, 20)), (15, u8(15, 7))]
        for number, field in changes:
            with self.subTest(field=number):
                self.assert_rejected([application(), description(),
                                      record(developer=[(0, 200)]),
                                      description(**{str(number): field}),
                                      record(1, developer=[(0, 300)])])

    def test_identical_repeated_declarations_preserve_values_and_unique_keys(self):
        for app in (bytes(range(16)), None):
            with self.subTest(app=app):
                details = self.decode([application(app), description(),
                                       record(developer=[(0, 200)]), application(app),
                                       description(), record(1, developer=[(0, 300)])])
                descriptors = details['metricDescriptors']
                self.assertEqual(len(descriptors), 2)
                self.assertEqual(len({d['key'] for d in descriptors}), 2)
                self.assertEqual([r['metrics'][1] for r in details['activityDetailMetrics']],
                                 [200, 300])

    def test_record_limit_rejects_incrementally_without_truncating(self):
        from contextlib import contextmanager
        real_reader = fit.fitdecode.FitReader
        visited = []

        @contextmanager
        def tracked_reader(*args, **kwargs):
            with real_reader(*args, **kwargs) as reader:
                def frames():
                    for frame in reader:
                        if isinstance(frame, fit.fitdecode.FitDataMessage):
                            visited.append(frame.name)
                        yield frame
                yield frames()

        with patch.object(fit, 'MAX_DETAIL_RECORDS', 2, create=True):
            self.assertEqual(len(self.decode([record(), record(1)])['activityDetailMetrics']), 2)
            with patch.object(fit.fitdecode, 'FitReader', tracked_reader):
                self.assert_rejected([record(i) for i in range(4)])
        self.assertEqual(visited, ['session', 'record', 'record', 'record'])

    def test_descriptor_limit_counts_timestamp_and_seen_finite_native_power(self):
        with patch.object(fit, 'MAX_DETAIL_DESCRIPTORS', 1, create=True):
            details = self.decode([application(), description(), record(),
                                   record(1, native=0xFFFF),
                                   (20, [u32(253, 1000000002),
                                         (7, 0x88, struct.pack('<f', float('inf')))]),
                                   (20, [u32(253, 1000000003),
                                         (7, 0x84, struct.pack('<2H', 100, 200))])])
            self.assertEqual(len(details['metricDescriptors']), 1)
            self.assert_rejected([record(), record(1, native=0)])
            self.assert_rejected([application(), description(),
                                  record(developer=[(0, 200)])])

    def test_descriptor_limit_includes_native_and_developer_columns(self):
        messages = [application(), description(), description(1),
                    record(native=100, developer=[(0, 200)])]
        with patch.object(fit, 'MAX_DETAIL_DESCRIPTORS', 3, create=True):
            self.assertEqual(len(self.decode(messages)['metricDescriptors']), 3)
            self.assert_rejected(messages + [record(1, developer=[(1, 300)])])

    def test_cell_limit_rejects_new_records_at_fixed_column_count(self):
        with patch.object(fit, 'MAX_DETAIL_CELLS', 4, create=True):
            messages = [record(native=100), record(1)]
            details = self.decode(messages)
            self.assertEqual([r['metrics'] for r in details['activityDetailMetrics']],
                             [[1631065600000, 100], [1631065601000, None]])
            self.assert_rejected(messages + [record(2)])

    def test_late_developer_descriptor_expands_all_earlier_rows_for_cell_limit(self):
        messages = [application(), description(), record(), record(1),
                    record(2, developer=[(0, 200)])]
        # Only four sparse values, but the public dense matrix needs six cells.
        with patch.object(fit, 'MAX_DETAIL_CELLS', 5, create=True):
            self.assert_rejected(messages)
        with patch.object(fit, 'MAX_DETAIL_CELLS', 6, create=True):
            self.assertEqual([r['metrics'] for r in self.decode(messages)['activityDetailMetrics']],
                             [[1631065600000, None], [1631065601000, None],
                              [1631065602000, 200]])

    def test_late_native_power_expands_all_earlier_rows_for_cell_limit(self):
        with patch.object(fit, 'MAX_DETAIL_CELLS', 5, create=True):
            self.assert_rejected([record(), record(1), record(2, native=0)])

    def test_multiple_new_columns_in_one_record_count_toward_cell_limit(self):
        with patch.object(fit, 'MAX_DETAIL_CELLS', 5, create=True):
            self.assert_rejected([application(), description(), description(1), record(),
                                  record(1, developer=[(0, 200), (1, 300)])])


if __name__ == '__main__':
    unittest.main()
