# Citrine v0.5.0
from src.agents.stagnation import StagnationDetector, _sig


def test_stagnation_sig_generation():
    assert "read_file|" in _sig("read_file", {"path": "a.txt"})
    assert "read_file|" in _sig("read_file", '{"path": "a.txt"}')
    assert "read_file|" in _sig("read_file", "invalid json")
    assert "custom|" in _sig("custom", 123)


def test_stagnation_detector_repetition():
    detector = StagnationDetector(threshold=2, window_size=3)

    # Iteration 1
    detector.record_call("read_file", {"path": "main.py"}, "lines 1-10")
    assert detector.check_iteration() is None

    # Iteration 2 (duplicate)
    detector.record_call("read_file", {"path": "main.py"}, "lines 1-10")
    assert detector.check_iteration() is None

    # Iteration 3 (duplicate reaches threshold 2)
    detector.record_call("read_file", {"path": "main.py"}, "lines 1-10")
    warning = detector.check_iteration()
    assert warning is not None
    assert "STAGNANT LOOP DETECTED" in warning


def test_stagnation_window_eviction():
    detector = StagnationDetector(threshold=2, window_size=2)

    detector.record_call("tool_a", {}, "result_a")
    assert detector.check_iteration() is None

    detector.record_call("tool_b", {}, "result_b")
    assert detector.check_iteration() is None

    detector.record_call("tool_c", {}, "result_c")
    assert detector.check_iteration() is None

    # tool_a should have been evicted from window of size 2
    assert len(detector._recent_sigs) == 2
    signatures = [s[0].split("|")[0] for s in detector._recent_sigs]
    assert signatures == ["tool_b", "tool_c"]
