"""
Touchstone file loader.

Wraps scikit-rf Network to provide simple interpolated S-parameter
lookups at arbitrary frequencies.
"""

import numpy as np
import skrf


class Touchstone:
    """
    Load a Touchstone file (.s1p, .s2p, etc.) and query S-parameters
    at arbitrary frequencies by linear interpolation.

    Parameters
    ----------
    path : str
        Path to the Touchstone file.

    Examples
    --------
    >>> att = Touchstone("calfiles/nrp_attenuator.s2p")
    >>> loss_db = att.s21_db(5e9)          # S21 in dB at 5 GHz
    >>> correction_db = -att.s21_db(freq)  # add back the attenuator loss
    """

    def __init__(self, path: str):
        self._net = skrf.Network(path)
        self._freq_hz = self._net.f
        self._s = self._net.s   # shape: (freq, nports, nports), complex
        self._flat_s21_db: float | None = None

    @classmethod
    def flat(cls, s21_db: float) -> "Touchstone":
        """Return a Touchstone-compatible object with a constant S21 value.

        Parameters
        ----------
        s21_db : float
            S21 insertion loss in dB (e.g. -30.0 for a 30 dB attenuator).
        """
        obj = object.__new__(cls)
        obj._net = None
        obj._freq_hz = None
        obj._s = None
        obj._flat_s21_db = s21_db
        return obj

    def s21_db(self, freq_hz: float) -> float:
        """Return S21 magnitude in dB at freq_hz (interpolated, or flat value)."""
        if self._flat_s21_db is not None:
            return self._flat_s21_db
        return self.s_db(2, 1, freq_hz)

    def s11_db(self, freq_hz: float) -> float:
        """Return S11 magnitude in dB at freq_hz (interpolated)."""
        return self.s_db(1, 1, freq_hz)

    def s_db(self, port_out: int, port_in: int, freq_hz: float) -> float:
        """
        Return the magnitude of S[port_out, port_in] in dB at freq_hz,
        interpolated from the file data.  Port indices are 1-based.

        Parameters
        ----------
        port_out : int
            Output port (1-based).
        port_in : int
            Input port (1-based).
        freq_hz : float
            Frequency in Hz.
        """
        i, j = port_out - 1, port_in - 1
        s_mag_db = 20 * np.log10(np.maximum(np.abs(self._s[:, i, j]), 1e-30))
        return float(np.interp(freq_hz, self._freq_hz, s_mag_db))


