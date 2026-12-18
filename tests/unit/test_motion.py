"""Motion for 3DS games: the IMU read from IIO sysfs, mapped to Azahar's frame and served as a local DSU (otherhook) UDP server.
Run: python3 -m unittest discover tests/unit"""
import os
import socket
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
import motion as M  # noqa: E402

G = 9.80665
ID = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
RG_DS = ((-1, 0, 0), (0, 1, 0), (0, 0, -1))   # the RG DS device tree's mount-matrix for the ICM-42607-P


def near(t, want, tol=1e-6):
    return all(abs(a - b) <= tol for a, b in zip(t, want))


class Orientation(unittest.TestCase):
    """rotate(v, deg): the picture is shown rotated `deg` clockwise from the device's natural frame (x right, y up the top edge, z out of the screen)."""

    def test_each_orientation_maps_x_and_y(self):
        for deg, want in ((0, (1, 2, 3)), (90, (-2, 1, 3)), (180, (-1, -2, 3)), (270, (2, -1, 3))):
            self.assertEqual(M.rotate((1, 2, 3), deg), want, deg)

    def test_z_is_never_touched_and_a_full_turn_is_identity(self):
        v = (0.3, -0.7, 0.9)
        self.assertEqual(M.rotate(M.rotate(M.rotate(M.rotate(v, 90), 90), 90), 90), v)
        for deg in (0, 90, 180, 270):
            self.assertEqual(M.rotate(v, deg)[2], 0.9)

    def test_bad_angle_means_natural(self):
        self.assertEqual(M.rotate((1, 2, 3), 45), (1, 2, 3))
        self.assertEqual(M.rotate((1, 2, 3), None), (1, 2, 3))

    def test_screen_transform_to_degrees(self):
        self.assertEqual([M.rotation_for_transform(t) for t in ("normal", "90", "180", "270", "flipped", None)], [0, 90, 180, 270, 0, 0])


class MountMatrix(unittest.TestCase):
    def test_parse_sysfs_text(self):
        self.assertEqual(M.parse_mount_matrix("-1, 0, 0; 0, 1, 0; 0, 0, -1\n"), RG_DS)
        self.assertEqual(M.parse_mount_matrix("1.0,0,0;0,1,0;0,0,1"), ID)

    def test_junk_is_identity(self):
        for t in ("", "x", "1,2,3", "1,0,0;0,1,0", None, "a,b,c;d,e,f;g,h,i"):
            self.assertEqual(M.parse_mount_matrix(t), ID, t)

    def test_apply(self):
        self.assertEqual(M.apply_matrix(RG_DS, (1, 2, 3)), (-1, 2, -3))
        self.assertEqual(M.apply_matrix(ID, (1, 2, 3)), (1, 2, 3))


class ToDsu(unittest.TestCase):
    """Azahar's DSU client turns (accel, gyro) into its own frame (x left, y out of the screen, z up); flat and face up it wants accel (0,-1,0)."""

    def test_flat_face_up_is_minus_one_on_y(self):
        a, g = M.to_dsu((0, 0, G), (0, 0, 0), ID, 0)
        self.assertTrue(near(a, (0, -1, 0)), a)
        self.assertTrue(near(g, (0, 0, 0)))

    def test_upright_reads_on_z(self):   # top edge up: the sensor feels +1 g along y; DSU z is "down"
        a, _ = M.to_dsu((0, G, 0), (0, 0, 0), ID, 0)
        self.assertTrue(near(a, (0, 0, 1)), a)

    def test_tilted_right_edge_down(self):   # right edge down: the sensor feels -1 g... gravity along +x (right)
        a, _ = M.to_dsu((-G, 0, 0), (0, 0, 0), ID, 0)
        self.assertTrue(near(a, (1, 0, 0)), a)

    def test_gyro_axes_in_degrees_per_second(self):
        r = 1.0   # rad/s
        d = 180 / 3.141592653589793
        _, g = M.to_dsu((0, 0, G), (r, 0, 0), ID, 0)
        self.assertTrue(near(g, (d, 0, 0), 1e-4), g)       # pitch
        _, g = M.to_dsu((0, 0, G), (0, r, 0), ID, 0)
        self.assertTrue(near(g, (0, 0, d), 1e-4), g)       # roll
        _, g = M.to_dsu((0, 0, G), (0, 0, r), ID, 0)
        self.assertTrue(near(g, (0, -d, 0), 1e-4), g)      # yaw

    def test_rg_ds_mount_matrix_flat_is_still_flat(self):
        a, _ = M.to_dsu((0, 0, -G), (0, 0, 0), RG_DS, 0)   # chip is mounted upside down: it feels -z, the matrix turns it into +z
        self.assertTrue(near(a, (0, -1, 0)), a)

    def test_orientation_turns_the_picture_frame(self):
        # right edge down while the picture is rotated 90 clockwise: the picture is upside down in the world, so "up" is its bottom
        a, _ = M.to_dsu((-G, 0, 0), (0, 0, 0), ID, 90)
        self.assertTrue(near(a, (0, 0, -1)), a)
        a, _ = M.to_dsu((0, G, 0), (0, 0, 0), ID, 270)
        self.assertTrue(near(a, (-1, 0, 0)), a)
        a, _ = M.to_dsu((0, G, 0), (0, 0, 0), ID, 180)
        self.assertTrue(near(a, (0, 0, -1)), a)


class Packets(unittest.TestCase):
    def check_crc(self, pkt):
        z = pkt[:8] + b"\0\0\0\0" + pkt[12:]
        self.assertEqual(struct.unpack_from("<I", pkt, 8)[0], zlib.crc32(z) & 0xFFFFFFFF)

    def test_version_response(self):
        p = M.version_packet(7)
        self.assertEqual(p[:4], b"DSUS")
        self.assertEqual(struct.unpack_from("<HH", p, 4), (1001, 6))   # protocol, payload = type(4) + version(2)
        self.assertEqual(struct.unpack_from("<I", p, 12)[0], 7)
        self.assertEqual(struct.unpack_from("<I", p, 16)[0], 0x100000)
        self.assertEqual(struct.unpack_from("<H", p, 20)[0], 1001)
        self.assertEqual(len(p), 22)
        self.check_crc(p)

    def test_port_info_response(self):
        p = M.port_info_packet(7, connected=True)
        self.assertEqual(struct.unpack_from("<I", p, 16)[0], 0x100001)
        self.assertEqual(len(p), 20 + 12)
        self.assertEqual(p[20:24], bytes([0, 2, 2, 1]))   # slot 0, connected, full gyro, usb
        self.assertEqual(M.port_info_packet(7, connected=False)[21], 0)
        self.check_crc(p)

    def test_pad_data_layout(self):
        p = M.pad_packet(7, counter=42, ts_us=123456, accel=(0.25, -1.0, 0.5), gyro=(10.0, -20.0, 30.0), connected=True)
        self.assertEqual(len(p), 100)   # Azahar's MAX_PACKET_SIZE: exactly Message<PadData>
        self.assertEqual(struct.unpack_from("<HH", p, 4), (1001, 84))
        self.assertEqual(struct.unpack_from("<I", p, 16)[0], 0x100002)
        self.assertEqual(p[20:24], bytes([0, 2, 2, 1]))
        self.assertEqual(struct.unpack_from("<I", p, 32)[0], 42)               # packet counter
        self.assertEqual(struct.unpack_from("<Q", p, 68)[0], 123456)           # motion timestamp (us)
        self.assertEqual(struct.unpack_from("<3f", p, 76), (0.25, -1.0, 0.5))
        self.check_crc(p)

    def test_pad_data_gyro_offset(self):
        p = M.pad_packet(1, 1, 0, (0, 0, 0), (1.5, 2.5, 3.5), True)
        self.assertEqual(struct.unpack_from("<3f", p, 88), (1.5, 2.5, 3.5))

    def test_request_parse_and_validate(self):
        def req(typ, body=b"", cid=5):
            h = b"DSUC" + struct.pack("<HHII", 1001, len(body) + 4, 0, cid) + struct.pack("<I", typ) + body
            return h[:8] + struct.pack("<I", zlib.crc32(h) & 0xFFFFFFFF) + h[12:]
        self.assertEqual(M.parse_request(req(0x100002, bytes([1, 0]) + bytes(6)))[0], 0x100002)
        self.assertEqual(M.parse_request(req(0x100000))[0], 0x100000)
        bad = bytearray(req(0x100000)); bad[9] ^= 1
        self.assertIsNone(M.parse_request(bytes(bad)))
        self.assertIsNone(M.parse_request(b"DSUS" + req(0x100000)[4:]))
        self.assertIsNone(M.parse_request(b"junk"))
        self.assertIsNone(M.parse_request(b""))
        self.assertIsNone(M.parse_request(req(0x100000)[:-1]))   # length does not match


class Rate(unittest.TestCase):
    def test_stream_rate_is_the_3ds_hid_rate_not_100_hz(self):
        """A 3DS title sees new accel/gyro about every 16.7 ms; 100 Hz sent 40% more reads (each is six I2C transactions on the RG DS) than any game can use."""
        self.assertAlmostEqual(M.TICK_S, 1 / 60, places=4)


class TickCost(unittest.TestCase):
    """E2E 2026-12-17 (RG DS, 3DS game running): the 60 Hz motion thread was ~10% of a core; the six sysfs reads are ~420 us of a ~1190 us tick, the rest is Python
    on the A55. Steady state does only the six reads: no directory stats, no per-sample matrix loops."""

    def test_to_dsu_converter_matches_to_dsu(self):
        import random
        rnd = random.Random(5)
        for matrix in (ID, RG_DS, ((0, 1, 0), (-1, 0, 0), (0, 0, 1))):
            for deg in (0, 90, 180, 270, 45):
                conv = M.dsu_converter(matrix, deg)
                for _ in range(20):
                    a = tuple(rnd.uniform(-20, 20) for _ in range(3))
                    w = tuple(rnd.uniform(-9, 9) for _ in range(3))
                    want = M.to_dsu(a, w, matrix, deg)
                    got = conv(a, w)
                    self.assertTrue(near(got[0], want[0], 1e-9) and near(got[1], want[1], 1e-9), (matrix, deg, got, want))

    def test_steady_state_read_does_not_stat_the_device_directories(self):
        d, dev = Imu.make(Imu(), )
        clock = [10.0]
        imu = M.IioImu(root=d, name="icm42607p", now=lambda: clock[0])
        imu.read()
        n = []
        real = os.path.isdir
        os.path.isdir = lambda p: (n.append(p), real(p))[1]
        try:
            for _ in range(200):
                self.assertIsNotNone(imu.read())
        finally:
            os.path.isdir = real
        self.assertEqual(n, [])   # a sensor that goes away makes the pread fail; the directory is looked at once a DIR_CHECK_S, not at every tick

    def test_directories_are_looked_at_again_after_dir_check_s(self):
        d, dev = Imu.make(Imu(), )
        clock = [10.0]
        imu = M.IioImu(root=d, name="icm42607p", now=lambda: clock[0])
        imu.read()
        import shutil
        shutil.rmtree(dev)
        clock[0] += M.IioImu.DIR_CHECK_S + 0.1
        self.assertIsNone(imu.read())

    def test_pad_packet_bytes_are_unchanged_by_the_cached_info_block(self):
        a = M.pad_packet(7, 3, 1234567.0, (0.1, 0.2, 0.3), (1.0, 2.0, 3.0), True)
        b = M.pad_packet(7, 3, 1234567.0, (0.1, 0.2, 0.3), (1.0, 2.0, 3.0), True)
        self.assertEqual(a, b)
        self.assertEqual(M.pad_packet(7, 3, 1.0, (0, 0, 0), (0, 0, 0), False)[20:24], bytes([0, 0, 2, 1]))   # not connected: state 0


class Imu(unittest.TestCase):
    def make(self, name="icm42607p", with_matrix=True):
        d = tempfile.mkdtemp()
        dev = os.path.join(d, "iio:device3")
        os.makedirs(dev)
        files = {"name": name + "\n", "in_accel_x_raw": "100\n", "in_accel_y_raw": "-200\n", "in_accel_z_raw": "4096\n", "in_accel_scale": "0.0024\n",
                 "in_anglvel_x_raw": "10\n", "in_anglvel_y_raw": "20\n", "in_anglvel_z_raw": "-30\n", "in_anglvel_scale": "0.001\n"}
        if with_matrix:
            files["in_accel_mount_matrix"] = "-1, 0, 0; 0, 1, 0; 0, 0, -1\n"
        for k, v in files.items():
            with open(os.path.join(dev, k), "w") as f:
                f.write(v)
        return d, dev

    def test_find_by_name_and_read_scaled(self):
        d, _ = self.make()
        imu = M.IioImu(root=d, name="icm42607p")
        r = imu.read()
        self.assertTrue(near(r["accel"], (0.24, -0.48, 9.8304), 1e-6), r)
        self.assertTrue(near(r["gyro"], (0.01, 0.02, -0.03), 1e-9), r)
        self.assertEqual(r["matrix"], RG_DS)

    def test_no_such_device_reads_none(self):
        d, _ = self.make(name="other")
        self.assertIsNone(M.IioImu(root=d, name="icm42607p").read())
        self.assertIsNone(M.IioImu(root=d + "/nope", name="icm42607p").read())

    def test_unreadable_attribute_reads_none_not_a_crash(self):
        d, dev = self.make()
        os.remove(os.path.join(dev, "in_accel_scale"))
        self.assertIsNone(M.IioImu(root=d, name="icm42607p").read())

    def test_steady_state_read_touches_only_the_six_raw_files(self):
        """E2E 2026-12-16: at 100 Hz the DSU tick opened ~14 sysfs files per read (raw, scale, offset probes): sysbridge ran 24% of a core at HOME idle."""
        d, dev = self.make()
        imu = M.IioImu(root=d, name="icm42607p")
        imu.read()
        calls = []
        orig = M._read
        M._read = lambda path: (calls.append(path), orig(path))[1]
        opens = []
        real_open = os.open
        os.open = lambda path, *a, **k: (opens.append(path), real_open(path, *a, **k))[1]
        try:
            for _ in range(50):
                r = imu.read()
        finally:
            M._read, os.open = orig, real_open
        self.assertEqual(calls, [])   # scale, offsets and the mount matrix are read once per device
        self.assertEqual(opens, [])   # the raw attributes stay open between reads
        self.assertTrue(near(r["accel"], (0.24, -0.48, 9.8304), 1e-6), r)

    def test_new_raw_values_are_seen_by_a_kept_open_descriptor(self):
        d, dev = self.make()
        imu = M.IioImu(root=d, name="icm42607p")
        imu.read()
        with open(os.path.join(dev, "in_accel_x_raw"), "w") as f:
            f.write("500\n")
        self.assertTrue(near(imu.read()["accel"], (1.2, -0.48, 9.8304), 1e-6))

    def test_device_that_goes_away_reads_none_then_comes_back(self):
        d, dev = self.make()
        clock = [10.0]
        imu = M.IioImu(root=d, name="icm42607p", now=lambda: clock[0])
        imu.read()
        os.remove(os.path.join(dev, "in_accel_y_raw"))
        import shutil
        shutil.rmtree(dev)
        clock[0] += M.IioImu.DIR_CHECK_S + 0.1   # a vanished directory is noticed at the next DIR_CHECK_S look (on sysfs the open preads fail at once)
        self.assertIsNone(imu.read())
        d2, dev2 = self.make()
        os.rename(dev2, os.path.join(d, "iio:device4"))   # re-probed under another number
        clock[0] += M.IioImu.RESCAN_S + 1
        self.assertIsNotNone(imu.read())

    def make_split(self):
        """The RG DS: two IIO devices, icm42607p-accel and icm42607p-gyro (read on the device 2026-12-16)."""
        d = tempfile.mkdtemp()
        for n, kind, files in (("iio:device2", "icm42607p-accel", {"in_accel_x_raw": "100\n", "in_accel_y_raw": "-200\n", "in_accel_z_raw": "4096\n",
                                                               "in_accel_scale": "0.0024\n", "in_accel_mount_matrix": "-1, 0, 0; 0, 1, 0; 0, 0, -1\n"}),
                               ("iio:device3", "icm42607p-gyro", {"in_anglvel_x_raw": "10\n", "in_anglvel_y_raw": "20\n", "in_anglvel_z_raw": "-30\n",
                                                                  "in_anglvel_scale": "0.001\n"}),
                               ("iio:device0", "fe720000.saradc", {})):
            dev = os.path.join(d, n)
            os.makedirs(dev)
            for k, v in dict(files, name=kind + "\n").items():
                with open(os.path.join(dev, k), "w") as f:
                    f.write(v)
        return d

    def test_accel_and_gyro_as_two_devices(self):
        d = self.make_split()
        r = M.IioImu(root=d, name="icm42607p").read()
        self.assertTrue(near(r["accel"], (0.24, -0.48, 9.8304), 1e-6), r)
        self.assertTrue(near(r["gyro"], (0.01, 0.02, -0.03), 1e-9), r)
        self.assertEqual(r["matrix"], RG_DS)

    def test_one_half_alone_reads_none(self):
        d = self.make_split()
        import shutil
        shutil.rmtree(os.path.join(d, "iio:device3"))
        self.assertIsNone(M.IioImu(root=d, name="icm42607p").read())

    def test_a_missing_imu_is_not_rescanned_every_tick(self):
        """At 100 Hz a sensor that is not there must not glob and read every iio name each tick (it cost ~20% of a core)."""
        d = tempfile.mkdtemp()
        t = [100.0]
        imu = M.IioImu(root=d, name="icm42607p", now=lambda: t[0])
        scans = []
        orig = M.glob.glob
        M.glob.glob = lambda *a, **k: (scans.append(a), orig(*a, **k))[1]
        try:
            for i in range(200):
                t[0] += 0.01
                imu.read()
            self.assertLessEqual(len(scans), 1)
            t[0] += M.IioImu.RESCAN_S + 1
            imu.read()
            self.assertEqual(len(scans), 2)   # but it looks again after a while (the driver may probe late)
        finally:
            M.glob.glob = orig

    def test_missing_matrix_falls_back_to_profile_then_identity(self):
        d, _ = self.make(with_matrix=False)
        self.assertEqual(M.IioImu(root=d, name="icm42607p").read()["matrix"], ID)
        self.assertEqual(M.IioImu(root=d, name="icm42607p", matrix=RG_DS).read()["matrix"], RG_DS)


class FakeImu:
    def __init__(self, r=None):
        self.r = r if r is not None else {"accel": (0, 0, G), "gyro": (0, 0, 0), "matrix": ID}

    def read(self):
        return self.r


class Server(unittest.TestCase):
    def req(self, typ, body=b""):
        h = b"DSUC" + struct.pack("<HHII", 1001, len(body) + 4, 0, 9) + struct.pack("<I", typ) + body
        return h[:8] + struct.pack("<I", zlib.crc32(h) & 0xFFFFFFFF) + h[12:]

    def srv(self, imu=None, enabled=True, rotate=0):
        return M.DsuServer(imu if imu is not None else FakeImu(), enabled=lambda: enabled, rotate=rotate, server_id=1, clock=lambda: 100.0)

    def test_answers_version_and_port_info(self):
        s = self.srv()
        out = s.handle(self.req(0x100000), ("127.0.0.1", 4000), 1.0)
        self.assertEqual([struct.unpack_from("<I", p, 16)[0] for _, p in out], [0x100000])
        out = s.handle(self.req(0x100001, struct.pack("<I", 1) + bytes([0, 0, 0, 0])), ("127.0.0.1", 4000), 1.0)
        self.assertEqual([struct.unpack_from("<I", p, 16)[0] for _, p in out], [0x100001])
        self.assertEqual(out[0][1][21], 2)   # connected: an IMU is there

    def test_port_info_says_disconnected_without_an_imu_or_when_off(self):
        self.assertEqual(self.srv(imu=M.IioImu(root="/nonexistent")).handle(
            self.req(0x100001, struct.pack("<I", 1) + bytes(4)), ("h", 1), 0)[0][1][21], 0)
        self.assertEqual(self.srv(enabled=False).handle(self.req(0x100001, struct.pack("<I", 1) + bytes(4)), ("h", 1), 0)[0][1][21], 0)

    def test_pad_request_subscribes_and_data_flows_to_that_client_only(self):
        s = self.srv()
        self.assertEqual(s.handle(self.req(0x100002, bytes(8)), ("127.0.0.1", 4000), 1.0), [])   # subscribing sends nothing yet
        self.assertEqual(s.subscribers(1.0), [("127.0.0.1", 4000)])
        out = s.tick(1.01)
        self.assertEqual([a for a, _ in out], [("127.0.0.1", 4000)])
        p = out[0][1]
        self.assertEqual(len(p), 100)
        self.assertTrue(near)

    def test_counter_rises_every_packet(self):
        s = self.srv()
        s.handle(self.req(0x100002, bytes(8)), ("h", 1), 1.0)
        c = [struct.unpack_from("<I", s.tick(1.0 + i / 100)[0][1], 32)[0] for i in range(3)]
        self.assertTrue(c[0] < c[1] < c[2], c)

    def test_subscription_times_out_after_five_seconds_and_stops_reading_the_imu(self):
        class Counting(FakeImu):
            n = 0
            def read(self):
                Counting.n += 1
                return super().read()
        s = self.srv(imu=Counting())
        s.handle(self.req(0x100002, bytes(8)), ("h", 1), 1.0)
        self.assertTrue(s.tick(5.9))
        n = Counting.n
        self.assertEqual(s.tick(6.1), [])
        self.assertEqual(s.subscribers(6.1), [])
        self.assertEqual(Counting.n, n)   # nobody listens: the sensor is not touched

    def test_a_client_that_keeps_asking_stays_subscribed(self):
        s = self.srv()
        for t in (1.0, 5.0, 9.0, 13.0):
            s.handle(self.req(0x100002, bytes(8)), ("h", 1), t)
        self.assertTrue(s.tick(13.5))

    def test_off_setting_sends_a_disconnected_pad_with_zero_motion(self):
        s = self.srv(enabled=False)
        s.handle(self.req(0x100002, bytes(8)), ("h", 1), 1.0)
        p = s.tick(1.01)[0][1]
        self.assertEqual(p[21], 0)
        self.assertEqual(struct.unpack_from("<6f", p, 76), (0, 0, 0, 0, 0, 0))

    def test_unreadable_imu_sends_nothing(self):
        s = self.srv(imu=M.IioImu(root="/nonexistent"))
        s.handle(self.req(0x100002, bytes(8)), ("h", 1), 1.0)
        self.assertEqual(s.tick(1.01), [])

    def test_garbage_is_ignored(self):
        s = self.srv()
        self.assertEqual(s.handle(b"\xff" * 50, ("h", 1), 1.0), [])
        self.assertEqual(s.subscribers(1.0), [])

    def test_subscriber_table_is_bounded(self):
        s = self.srv()
        for i in range(200):
            s.handle(self.req(0x100002, bytes(8)), ("h", i), 1.0)
        self.assertLessEqual(len(s.subscribers(1.0)), 8)

    def test_orientation_is_applied(self):
        s = self.srv(imu=FakeImu({"accel": (0, G, 0), "gyro": (0, 0, 0), "matrix": ID}), rotate=270)
        s.handle(self.req(0x100002, bytes(8)), ("h", 1), 1.0)
        a = struct.unpack_from("<3f", s.tick(1.01)[0][1], 76)
        self.assertTrue(near(a, (-1, 0, 0), 1e-5), a)


class LoopbackUdp(unittest.TestCase):
    def test_real_socket_round_trip(self):
        svc = M.MotionService(imu=FakeImu(), enabled=lambda: True, rotate=0, port=0, host="127.0.0.1")
        svc.start()
        try:
            c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            c.settimeout(2)
            h = b"DSUC" + struct.pack("<HHII", 1001, 12, 0, 9) + struct.pack("<I", 0x100002) + bytes(8)
            c.sendto(h[:8] + struct.pack("<I", zlib.crc32(h) & 0xFFFFFFFF) + h[12:], ("127.0.0.1", svc.port))
            data, _ = c.recvfrom(200)
            self.assertEqual((len(data), data[:4]), (100, b"DSUS"))
            c.close()
        finally:
            svc.stop()


class Settings(unittest.TestCase):
    def test_profile_block(self):
        self.assertEqual(M.from_profile({"motion": {"iio": "icm42607p", "rotate": 90, "mount_matrix": [[-1, 0, 0], [0, 1, 0], [0, 0, -1]]}}),
                         {"name": "icm42607p", "rotate": 90, "matrix": RG_DS})
        self.assertIsNone(M.from_profile({}))
        self.assertIsNone(M.from_profile({"motion": None}))
        self.assertIsNone(M.from_profile({"motion": {"iio": None}}))   # explicit "no IMU"
        self.assertEqual(M.from_profile({"motion": {"iio": "x"}}), {"name": "x", "rotate": 0, "matrix": None})


if __name__ == "__main__":
    unittest.main()
