import hashlib
import io
import struct
import sys
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pack_astral_audio as p

class AudioPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wav = (ROOT / "assets/audio/Astral-Celestial-Hum-3.5s.wav").read_bytes()
        cls.pcm = p.read_pcm(cls.wav)
        cls.out = p.pack(b"test-kernel", cls.wav)

    def test_exact_waveform(self):
        self.assertEqual(p.unpack_pcm(self.out[p.AUDIO_OFFSET+64:]), self.pcm)
        self.assertEqual(len(self.pcm), 672000)

    def test_header(self):
        h = p.HEADER.unpack_from(self.out, p.AUDIO_OFFSET)
        self.assertEqual(h[:7], (p.MAGIC,1,0,48000,2,168000,1344000))
        self.assertEqual(h[8], 64)
        self.assertEqual(h[9], hashlib.sha256(self.pcm).digest()[:24])

    def test_packet_parity_preamble_and_channel_status(self):
        data = self.out[p.AUDIO_OFFSET+64:]
        for frame,(l,r) in enumerate(struct.iter_unpack("<II",data)):
            for word in (l,r):
                self.assertEqual((word >> 4).bit_count() % 2,0)
                self.assertEqual(word & 15, 8 if frame % 192 == 0 else 0)
        for f in range(40):
            word = struct.unpack_from("<I",data,f*8)[0]
            self.assertEqual((word>>30)&1,(p.STATUS[f//8]>>(f%8))&1)

    def test_exact_bounds_and_explicit_autoplay(self):
        self.assertLess(p.KERNEL_LOAD+len(self.out), p.ART_ADDRESS)
        self.assertEqual(p.HEADER.unpack_from(p.pack(b"x",self.wav,autoplay=True),p.AUDIO_OFFSET)[2],1)
        with self.assertRaises(ValueError):
            p.pack(b"x"*(p.AUDIO_OFFSET+1),self.wav)

    def test_wrong_wave_rejected(self):
        b=io.BytesIO()
        with wave.open(b,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(44100);w.writeframes(b"\0"*10)
        with self.assertRaises(ValueError): p.pack(b"x",b.getvalue())

if __name__ == "__main__":
    unittest.main()
