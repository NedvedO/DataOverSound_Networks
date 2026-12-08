import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import matplotlib
    matplotlib.use("Agg")       # draw off-screen
    HAVE_MPL = True
except ImportError:
    HAVE_MPL = False

import framing  # noqa: E402


@unittest.skipUnless(HAVE_MPL, "matplotlib not installed")
class TestVisualize(unittest.TestCase):
    def test_frame_fields_cover_frame(self):
        import visualize
        fields = visualize.frame_fields(5)
        self.assertEqual(fields[0][1], 0)
        self.assertEqual(fields[-1][2], len(framing.build_frame(b"12345")))

    def test_plots_frame_and_silence(self):
        import matplotlib.pyplot as plt
        import visualize
        for audio in (framing.frame_to_audio(b"plot me"),
                      np.zeros(44100, np.float32)):
            fig = visualize.plot(audio)
            self.assertEqual(len(fig.axes), 3)
            plt.close(fig)


if __name__ == "__main__":
    unittest.main()
