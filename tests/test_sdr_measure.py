"""Pure-logic tests for the SDR measurement, ppm calibration and tuning fixes in ops_agent.sdr.

No dongle and no PyQt: the shared channel-power measurement, the ppm maths, the vectorised
de-emphasis and the channelised fine-tune step all run on synthetic data or plain values."""
import unittest

try:
    import numpy as np
except ImportError:
    np = None

from ops_agent import sdr as sdrmod

if np is not None:
    sdrmod.np = np

RATE = 2_400_000


@unittest.skipIf(np is None, "numpy not installed")
class SharedMeasurementTests(unittest.TestCase):
    def _noise_power(self, n=512, seed=0):
        rng = np.random.default_rng(seed)
        return rng.exponential(1.0, n)      # ~ |FFT of white noise| ** 2

    def test_noise_alone_reads_near_zero(self):
        power = self._noise_power()
        db = sdrmod.channel_above_noise_db(np, power, len(power) // 2, 2)
        self.assertLess(abs(db), 6.0)

    def test_in_channel_signal_reads_high(self):
        power = self._noise_power()
        c = len(power) // 2
        power[c - 1:c + 2] += 1000.0        # a strong carrier right in the channel
        db = sdrmod.channel_above_noise_db(np, power, c, 2)
        self.assertGreater(db, 20.0)

    def test_neighbour_signal_does_not_count(self):
        """A strong signal well outside the channel must not lift the channel reading."""
        power = self._noise_power()
        c = len(power) // 2
        power[c + 40:c + 44] += 1000.0      # strong, but 40 bins away
        db = sdrmod.channel_above_noise_db(np, power, c, 2)
        self.assertLess(db, 6.0)

    def test_channel_snr_db_delegates_consistently(self):
        """channel_snr_db on a clean tone block reads high; on noise reads near zero."""
        n = 4096
        noise = (np.random.default_rng(1).standard_normal(n)
                 + 1j * np.random.default_rng(2).standard_normal(n))
        self.assertLess(sdrmod.channel_snr_db(noise, RATE, 10_000.0), 8.0)
        tone = np.exp(1j * 2 * np.pi * 0.0 * np.arange(n)) * 5.0 + 0.01 * noise
        self.assertGreater(sdrmod.channel_snr_db(tone, RATE, 10_000.0), 20.0)


@unittest.skipIf(np is None, "numpy not installed")
class PpmTests(unittest.TestCase):
    def test_offset_measurement_sign(self):
        power = np.full(1024, 1.0)
        c = 512
        bin_hz = RATE / 1024
        power[c + 10] = 500.0               # carrier 10 bins above centre
        offset, snr = sdrmod.measure_carrier_offset_hz(np, power, RATE)
        self.assertAlmostEqual(offset, 10 * bin_hz, delta=bin_hz)
        self.assertGreater(snr, 20.0)

    def test_propose_ppm_increases_for_high_carrier(self):
        """A carrier above centre (tuner running low) must raise the correction."""
        hw = 100e6
        self.assertGreater(sdrmod.propose_ppm(2000.0, hw, 0), 0)
        self.assertLess(sdrmod.propose_ppm(-2000.0, hw, 0), 0)

    def test_propose_ppm_perturbation_converges(self):
        """A known offset at a known frequency yields a correction; re-applying the implied shift
        brings the residual to ~0, confirming the sign convention."""
        hw = 100e6
        offset = 2500.0                     # Hz observed too high
        new = sdrmod.propose_ppm(offset, hw, 0)
        self.assertAlmostEqual(new, round(offset / hw * 1e6), delta=1)
        # applying new ppm shifts the LO up by new/1e6 * hw Hz; residual offset should shrink
        residual = offset - (new / 1e6) * hw
        self.assertLess(abs(residual), abs(offset))

    def test_load_ppm_clamps(self):
        import os
        os.environ["RTLSDR_PPM"] = "99999"
        try:
            self.assertEqual(sdrmod.load_ppm(), sdrmod.MAX_PPM)
        finally:
            del os.environ["RTLSDR_PPM"]


@unittest.skipIf(np is None, "numpy not installed")
class DeemphTests(unittest.TestCase):
    def test_alpha_slower_for_larger_tau(self):
        a50 = sdrmod.deemph_alpha(50e-6, 48_000)
        a75 = sdrmod.deemph_alpha(75e-6, 48_000)
        self.assertLess(a50, a75)           # 75 us is a slower filter -> alpha closer to 1
        self.assertTrue(0.0 < a50 < 1.0)

    def test_vectorised_matches_scalar_reference(self):
        alpha = sdrmod.deemph_alpha(50e-6, 48_000)
        x = np.random.default_rng(3).standard_normal(1000).astype(np.float32)
        y, _ = sdrmod.deemph_filter(np, x, alpha)
        # scalar one-pole reference
        ref = np.empty_like(x, dtype=np.float64)
        prev = 0.0
        for i in range(len(x)):
            prev = alpha * prev + (1 - alpha) * x[i]
            ref[i] = prev
        self.assertLess(float(np.max(np.abs(y - ref))), 1e-6)

    def test_state_carries_across_blocks(self):
        alpha = sdrmod.deemph_alpha(50e-6, 48_000)
        x = np.random.default_rng(4).standard_normal(300).astype(np.float64)
        whole, _ = sdrmod.deemph_filter(np, x, alpha)
        a, st = sdrmod.deemph_filter(np, x[:120], alpha)
        b, _ = sdrmod.deemph_filter(np, x[120:], alpha, st)
        joined = np.concatenate([a, b])
        self.assertLess(float(np.max(np.abs(joined - whole))), 1e-9)


class TuningFixTests(unittest.TestCase):
    def test_uk_cb_channels_rounded(self):
        for ch in sdrmod.SDR.UK_CB_CHANNELS:
            self.assertEqual(ch["freq_mhz"], round(ch["freq_mhz"], 5))
        self.assertEqual(sdrmod.SDR.UK_CB_CHANNELS[18]["freq_mhz"], 27.78125)   # UK19

    def test_parse_cb_entry_explicit_plans(self):
        self.assertEqual(sdrmod.parse_cb_entry("uk19"), ("UK CB FM", 19))
        self.assertEqual(sdrmod.parse_cb_entry("cept19"), ("CEPT CB", 19))
        self.assertEqual(sdrmod.parse_cb_entry("ch19"), ("", 19))
        self.assertEqual(sdrmod.parse_cb_entry("cb 9"), ("", 9))
        self.assertEqual(sdrmod.parse_cb_entry("uk41"), (None, None))
        self.assertEqual(sdrmod.parse_cb_entry("98.5"), (None, None))


@unittest.skipIf(np is None, "numpy not installed")
class EngineFineTuneTests(unittest.TestCase):
    def _sdr(self):
        try:
            from .sdr_helpers import make_sdr
        except ImportError:
            from sdr_helpers import make_sdr
        return make_sdr()

    def test_fine_tune_step_honours_pmr_spacing(self):
        e = self._sdr()
        e.apply_band_profile(e._cb_profile("PMR446"))
        self.assertAlmostEqual(e.fine_tune_step_mhz(), 0.0125)

    def test_fine_tune_step_plain_nfm(self):
        e = self._sdr()
        e.band_profile_name = None
        e.set_modulation("NFM")
        self.assertAlmostEqual(e.fine_tune_step_mhz(), 0.01)

    def test_tune_cb_plan_forces_plan(self):
        e = self._sdr()
        picked = e.tune_cb_plan("UK CB FM", 19)
        self.assertIsNotNone(picked)
        self.assertAlmostEqual(picked["freq_mhz"], 27.78125)
        self.assertEqual(e.band_profile_name, "UK CB FM")


if __name__ == "__main__":
    unittest.main()
