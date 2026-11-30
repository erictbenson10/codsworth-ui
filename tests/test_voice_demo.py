import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import capture_voice_demo as demo


class VoiceDemoTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((ROOT / "media/voice-demo.json").read_text())
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.media = Path(self.temporary.name)
        # Unit tests remain offline and do not need model samples or Git LFS.
        for index, clip in enumerate(self.manifest["clips"]):
            path = self.media / clip["file"]
            path.parent.mkdir(exist_ok=True)
            pcm = bytes([index + 1, 16, 0, 240]) * 2400
            with wave.open(str(path), "wb") as output:
                output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                output.writeframes(pcm)
            clip["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            clip["duration_seconds"] = 0.1
        self.clips = demo.load_clips(self.manifest, self.media)

    def test_audio_and_visual_speech_share_exact_boundaries(self):
        for clip in self.clips:
            before = demo.scene_at(self.clips, clip["start"] - 0.001)
            self.assertNotIn(("Codsworth", clip["text"]), before[0])
            self.assertIsNone(before[2])
            during = demo.scene_at(self.clips, clip["start"])
            self.assertEqual(during[0][-1], ("Codsworth", clip["text"]))
            self.assertEqual(during[2]["file"], clip["file"])
            self.assertIsNone(demo.scene_at(self.clips, clip["end"])[2])

    def test_soundtrack_preserves_source_pcm_and_silent_gaps(self):
        track = demo.soundtrack(self.clips, self.manifest["seconds"])
        self.assertEqual(len(track), self.manifest["seconds"] * 96000)
        cursor = 0
        for clip in self.clips:
            start = round(clip["start"] * 48000) * 2
            self.assertEqual(track[cursor:start], bytes(start - cursor))
            cursor = start + len(clip["pcm"])
            self.assertEqual(track[start:cursor], clip["pcm"])
        self.assertEqual(track[cursor:], bytes(len(track) - cursor))

    def test_lfs_pointer_is_rejected_before_encoding(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            clip = self.manifest["clips"][0]
            path = root / clip["file"]
            path.parent.mkdir()
            path.write_text("version https://git-lfs.github.com/spec/v1\n")
            with self.assertRaisesRegex(ValueError, "fetch Git LFS"):
                demo.load_clips(self.manifest, root)

    def test_truncated_speech_is_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["seconds"] = self.clips[0]["end"] - 0.5
        with self.assertRaisesRegex(ValueError, "truncate speech"):
            demo.load_clips(manifest, self.media)

    def test_scene_does_not_display_unsent_prompt_or_future_reply(self):
        first = self.clips[0]
        self.assertEqual(demo.scene_at(self.clips, 0), ([], "", None))
        transcript, draft, speaking = demo.scene_at(self.clips, first["prompt_at"] + 0.3)
        self.assertEqual(transcript, [])
        self.assertTrue(first["prompt"].startswith(draft))
        self.assertGreater(len(draft), 0)
        self.assertLess(len(draft), len(first["prompt"]))
        self.assertIsNone(speaking)


if __name__ == "__main__":
    unittest.main()
