"""Run tests with an explicit exclusion list when the source package lacks its bundled EXE/DLL files."""
import json
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
# These original tests require original AssetStudioMod, AssetRipper or vgmstream binaries.
MISSING_BINARY_TESTS = {
    'test_scsp_model_export.ModelExportTests.test_hash_mismatch_and_empty_export_fail',
    'test_scsp_model_export.ModelExportTests.test_selected_source_texture_report_and_no_animation',
    'test_v029.Jobs.test_original_native_request_and_report_mocked',
    'test_v041_runtime_and_dialog.RuntimeTests.test_bundled_files_and_resolver',
    'test_v050_motion.MotionTests.test_upstream_actual_python_path',
    'test_v060_audio.AudioTests.test_channel_rejection',
    'test_v060_audio.AudioTests.test_hash_rejection',
    'test_v060_audio.AudioTests.test_no_overwrite',
    'test_v060_audio.AudioTests.test_runtime_preflight',
    'test_v060_audio.AudioTests.test_single_bank',
    'test_v060_audio.AudioTests.test_truncated_pcm',
    'test_v060_audio.AudioTests.test_unreported_wav_rejection',
    'test_v060_audio.AudioTests.test_upstream_all_tracks_and_retention',
    'test_v061_listen.ListenTests.test_cached_corruption',
    'test_v061_listen.ListenTests.test_first_track_only_and_switch_reuse',
    'test_v061_listen.ListenTests.test_invalid_track',
    'test_v062_track.TrackTests.test_awb_track',
    'test_v062_track.TrackTests.test_changed_source_snapshot',
    'test_v062_track.TrackTests.test_corrupt_pcm_rejected',
    'test_v062_track.TrackTests.test_destination_isolation',
    'test_v062_track.TrackTests.test_extra_tracks_rejected',
    'test_v062_track.TrackTests.test_full_bank_unchanged',
    'test_v062_track.TrackTests.test_invalid_index',
    'test_v062_track.TrackTests.test_mismatched_identity',
    'test_v062_track.TrackTests.test_missing_companion',
    'test_v062_track.TrackTests.test_nonfirst_paired_track',
    'test_v062_track.TrackTests.test_repeated_export_isolated',
    'test_v062_track.TrackTests.test_unreported_extra_wav',
}
def flatten(suite):
    for x in suite:
        if isinstance(x, unittest.TestSuite):
            yield from flatten(x)
        else:
            yield x
def main():
    recorded = json.loads((ROOT / "docs" / "BASELINE_SOURCE_MANIFEST.json").read_text(encoding="utf-8"))
    unavailable = [r["path"] for r in recorded["source_files"] if r["type"] == "windows_binary" and not (ROOT/r["path"]).is_file()]
    tests = list(flatten(unittest.defaultTestLoader.discover(str(ROOT / "tests"))))
    actual = {x.id() for x in tests}
    assert MISSING_BINARY_TESTS <= actual, "Original test IDs changed"
    exclude = MISSING_BINARY_TESTS if unavailable else set()
    print("Missing original binary files:", len(unavailable), flush=True)
    print("Explicitly NOT RUN:", len(exclude), flush=True)
    for name in sorted(exclude):
        print("NOT RUN (binary prerequisite):", name, flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(x for x in tests if x.id() not in exclude))
    print("Executed:", result.testsRun, "Not run due to binary prerequisites:", len(exclude), flush=True)
    return 0 if result.wasSuccessful() else 1
if __name__ == "__main__":
    sys.exit(main())
