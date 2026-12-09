"""The watcher, driven tick by tick with a made-up clock: settling into an
automatic checkpoint, the mass-deletion alarm (once), a vanished folder,
and the thread starting and stopping."""

import shutil

from tests.helpers import Base, write


class WatcherTest(Base):
    settings = {"settle_seconds": "10", "alarm_files": "3", "auto_prune": "false"}

    def setUp(self):
        super().setUp()
        self.w = self.app.watcher
        self.rw.watch(self.proj, True)

    def test_first_tick_takes_a_baseline(self):
        got = self.w.tick(1000)
        self.assertTrue(got[0]["first"])
        self.assertEqual(self.rw.catalog.count(), 1)
        self.assertEqual(self.w.tick(1001), [])

    def test_checkpoint_after_changes_settle(self):
        self.w.tick(1000)
        write(self.proj / "src" / "util.py", "X = 2\nY = 2\n", mtime_shift=2)
        first = self.w.tick(1005)
        self.assertTrue(first[0]["settling"])
        self.assertEqual(first[0]["changed"], 1)
        self.assertTrue(self.w.tick(1010)[0]["settling"])
        write(self.proj / "notes.txt", "more\n")
        self.assertTrue(self.w.tick(1012)[0]["settling"])
        self.assertTrue(self.w.tick(1020)[0]["settling"])
        done = self.w.tick(1023)
        self.assertIn("checkpoint", done[0])
        cp = self.rw.checkpoint(done[0]["checkpoint"])
        self.assertEqual((cp.kind, cp.added, cp.changed), ("auto", 1, 1))
        self.assertEqual(self.w.tick(1030), [])
        self.assertNotIn("big_change", self.agi.types())

    def test_mass_deletion_raises_the_alarm_once(self):
        self.w.tick(1000)
        base = self.rw.catalog.latest(1)
        shutil.rmtree(self.proj / "src")
        (self.proj / "docs" / "guide.txt").unlink()
        got = self.w.tick(1001)
        self.assertTrue(got[0]["alarm"])
        self.assertEqual(got[0]["deleted"], 3)
        alarms = [e for e in self.agi.events if e["type"] == "big_change"]
        self.assertEqual(len(alarms), 1)
        self.assertTrue(alarms[0]["notify"])
        self.assertIn(f"#{base.id}", alarms[0]["text"])
        self.assertIn("restore_checkpoint", alarms[0]["text"])
        self.w.tick(1002)
        self.w.tick(1020)
        self.assertEqual(len([e for e in self.agi.events if e["type"] == "big_change"]), 1)
        out = self.rw.restore(base, dry_run=False)
        self.assertEqual(out.plan.count("recreate"), 3)
        self.assertTrue((self.proj / "src" / "app.py").exists())
        self.assertEqual(self.w.tick(1030), [])

    def test_half_a_small_folder_deleted_alarms(self):
        small = self.root / "small"
        for i in range(4):
            write(small / f"f{i}.txt", str(i))
        self.rw.watch(small, True)
        self.w.tick(1000)
        (small / "f0.txt").unlink()
        (small / "f1.txt").unlink()
        got = [g for g in self.w.tick(1001) if g["folder"] == str(small)]
        self.assertTrue(got[0].get("alarm"))

    def test_vanished_folder_alarms(self):
        self.w.tick(1000)
        shutil.rmtree(self.proj)
        got = self.w.tick(1001)
        self.assertTrue(got[0]["gone"])
        self.assertEqual(self.agi.types().count("big_change"), 1)
        self.assertEqual(self.w.tick(1002), [])

    def test_unwatched_folders_are_left_alone(self):
        self.rw.watch(self.proj, False)
        self.assertEqual(self.w.tick(1000), [])
        self.assertEqual(self.rw.catalog.count(), 0)

    def test_thread_starts_and_stops(self):
        self.w.start()
        self.assertTrue(self.w._thread.is_alive())
        self.w.stop()
        self.w._thread.join(1.0)
        self.assertFalse(self.w._thread.is_alive())
